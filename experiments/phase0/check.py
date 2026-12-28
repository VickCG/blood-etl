"""Linux-only Phase 0 experiment. Python owns the simulated checkpoint."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

EXE = Path(sys.argv[1]).resolve()
ROW = b'{"id":1,"name":"' + b'x' * 109 + b'"}\n'
assert len(ROW) == 128
BLOCK = ROW * 8192


def run(data):
    return subprocess.run([EXE], input=data, capture_output=True, timeout=30)


def check_stream():
    for data in [b'', ROW * 2, BLOCK, BLOCK + ROW]:
        result = run(data)
        assert result.returncode == 0 and result.stdout == data
    for data in [b'bad\n', b'{"id":1,"name":"' + b'x' * (2**20) + b'"}\n']:
        result = run(data)
        assert result.returncode == 1 and len(result.stderr) < 256
    for size in (10, 100):
        with tempfile.TemporaryFile() as source:
            for _ in range(size):
                source.write(BLOCK)
            source.seek(0)
            start = time.monotonic()
            timed = subprocess.run(['/usr/bin/time', '-f', '%M', EXE],
                                   stdin=source, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, check=True, timeout=60)
            print(json.dumps(dict(mib=size, rss_kib=int(timed.stderr),
                                  seconds=round(time.monotonic()-start, 3))))


def publish(path, data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('wb') as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def export(root, stop):
    cursor = root / 'cursor'
    first = int(cursor.read_text()) if cursor.exists() else 0
    for i in range(first, 5):
        data = ROW.replace(b':1,', f':{i},'.encode()) * 8192
        result = run(data)
        assert result.returncode == 0
        publish(root / str(i), result.stdout)
        if stop and i == 2:
            os.kill(os.getpid(), signal.SIGKILL)
        publish(cursor, str(i + 1).encode())


if __name__ == '__main__':
    if len(sys.argv) > 2:
        export(Path(sys.argv[2]), True)
    else:
        check_stream()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child = subprocess.run([sys.executable, __file__, EXE, root], timeout=60)
            assert child.returncode == -signal.SIGKILL
            assert (root / 'cursor').read_text() == '2' and (root / '2').exists()
            export(root, False)
            assert (root / 'cursor').read_text() == '5'
            for i in range(5):
                expected = ROW.replace(b':1,', f':{i},'.encode()) * 8192
                assert (root / str(i)).read_bytes() == expected
            print('Restart after part publication passed')
