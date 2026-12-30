"""Network isolation of the delivery commands. Pass the release executable as argv[1]."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILTER = ROOT / "src" / "cli" / "deny_network.c"
BINARY = Path(sys.argv[1]).resolve()
DEADLINE_SECONDS = 30

PROBE = """
#include <errno.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

int blood_etl_deny_network(void);

static int is_refused(int family) {
    errno = 0;
    return socket(family, SOCK_STREAM, 0) == -1 && errno == EPERM;
}

int main(void) {
    int pair[2];
    if (socket(AF_INET, SOCK_STREAM, 0) == -1) return 10;
    if (blood_etl_deny_network() != 0) return 11;
    if (!is_refused(AF_INET) || !is_refused(AF_INET6) || !is_refused(AF_UNIX)) return 12;
    errno = 0;
    if (syscall(__NR_io_uring_setup, 1, NULL) != -1 || errno != EPERM) return 13;
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) != 0) return 14;
    pid_t child = fork();
    if (child == 0) _exit(is_refused(AF_INET) ? 0 : 1);
    int status = 0;
    if (waitpid(child, &status, 0) != child || WEXITSTATUS(status) != 0) return 15;
    puts("refused");
    return 0;
}
"""


def compiler():
    found = os.environ.get("BLOOD_CC") or shutil.which("clang") or shutil.which("cc")
    assert found, "a C compiler is needed to build the probe"
    return found


def check_filter(root):
    source, probe = root / "probe.c", root / "probe"
    source.write_text(PROBE)
    subprocess.run([compiler(), str(source), str(FILTER), "-o", str(probe)], check=True)
    process = subprocess.run([str(probe)], capture_output=True, timeout=DEADLINE_SECONDS)
    assert process.returncode == 0, f"probe failed with {process.returncode}"
    assert process.stdout == b"refused\n"


def process_status(pid):
    lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    return dict(line.split(":\t", 1) for line in lines if ":\t" in line)


def wait_for_filter(process):
    deadline = time.monotonic() + DEADLINE_SECONDS
    while time.monotonic() < deadline:
        assert process.poll() is None, "the command ended before it could be inspected"
        status = process_status(process.pid)
        if status["Seccomp"] == "2":
            return status
        time.sleep(0.01)
    raise AssertionError("no seccomp filter was installed")


def check_command(root, command, extra=()):
    blocking = root / f"{command}.json"
    os.mkfifo(blocking)
    arguments = [str(BINARY), command, str(blocking), *extra]
    process = subprocess.Popen(arguments, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert wait_for_filter(process)["NoNewPrivs"] == "1"
    finally:
        process.kill()
        process.wait()


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_filter(root)
        check_command(root, "bundle")
        check_command(root, "bundle-check")
        check_command(root, "bundle-preview", ["1"])
    print("Network filter checks passed.")


if __name__ == "__main__":
    main()
