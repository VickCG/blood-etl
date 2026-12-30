"""The built-in PostgreSQL client: passwords, TCP, retries, interruption and lost connections."""
from contextlib import contextmanager
import json
import socket
import subprocess
import threading
import time

from connector_test import BINARY, private_cluster

PASSWORD = "p:ss\\word é"
ESCAPED_PASSWORD = "p\\:ss\\\\word é"
CONNECTION_ATTEMPTS = 4


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return str(probe.getsockname()[1])


def pipe(source, target, limit):
    sent = 0
    try:
        while chunk := source.recv(4096):
            if limit is not None and sent + len(chunk) > limit:
                target.sendall(chunk[:limit - sent])
                break
            target.sendall(chunk)
            sent += len(chunk)
    except OSError:
        pass
    for end in (source, target):
        try:
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


@contextmanager
def relay(path, limit):
    """Forward TCP to the cluster socket, cutting each server reply after limit bytes."""
    accepted = []
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            accepted.append(client)
            server = socket.socket(socket.AF_UNIX)
            server.connect(path)
            threading.Thread(target=pipe, args=(client, server, None), daemon=True).start()
            threading.Thread(target=pipe, args=(server, client, limit), daemon=True).start()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield str(listener.getsockname()[1]), accepted
    finally:
        listener.shutdown(socket.SHUT_RDWR)
        listener.close()


@contextmanager
def changed_environment(fixture, **changes):
    previous = dict(fixture.env)
    fixture.env.update(changes)
    try:
        yield
    finally:
        fixture.env.clear()
        fixture.env.update(previous)


def restart_with_tcp(fixture, port):
    (fixture.root / "db/pg_hba.conf").write_text(
        "local all etl_test trust\nhost all all 127.0.0.1/32 scram-sha-256\n")
    options = f"-k {fixture.root} -c listen_addresses=127.0.0.1 -p {port}"
    subprocess.run(["pg_ctl", "-D", "db", "-w", "-l", "server.log", "-o", options, "restart"],
                   cwd=fixture.root, env=fixture.env, stdout=subprocess.DEVNULL, check=True)
    fixture.env["PGPORT"] = port


def load_row(fixture, code=0):
    return fixture.run("pg-load-columns", "one.jsonl", "stores", code=code)


def check_passwords(fixture):
    quoted = PASSWORD.replace("'", "''")
    fixture.sql(f"CREATE ROLE loader LOGIN PASSWORD '{quoted}';"
                "GRANT ALL ON stores TO loader")
    passwords = fixture.root / "passwords"
    passwords.write_text(f"# test\n127.0.0.1:*:postgres:loader:{ESCAPED_PASSWORD}\n",
                         encoding="utf-8")
    passwords.chmod(0o600)
    tcp = dict(PGHOST="127.0.0.1", PGUSER="loader")
    with changed_environment(fixture, **tcp, PGPASSWORD=PASSWORD):
        assert load_row(fixture)["rows"] == 1
    with changed_environment(fixture, **tcp, PGPASSFILE=str(passwords)):
        assert load_row(fixture)["rows"] == 1
    with changed_environment(fixture, **tcp, PGPASSWORD="wrong-secret"):
        load_row(fixture, code=1)
    with changed_environment(fixture, PGHOST="localhost", PGUSER="loader", PGPASSWORD=PASSWORD):
        assert load_row(fixture)["rows"] == 1


def check_settings(fixture):
    for name, value in (("PGSSLMODE", "sometimes"), ("PGPORT", "none"), ("PGTZ", "a b"),
                        ("PGCONNECT_TIMEOUT", "0"), ("PGSSLROOTCERT", "root.pem")):
        with changed_environment(fixture, **{name: value}):
            load_row(fixture, code=2)
    with changed_environment(fixture, PGHOST="127.0.0.1", PGSSLMODE="require",
                             PGPASSWORD="unused"):
        load_row(fixture, code=1)


def check_refusal_message(fixture):
    fixture.sql("ALTER TABLE stores ADD CONSTRAINT no_hidden CHECK (name <> 'secret')")
    (fixture.root / "hidden.jsonl").write_text('{"id":2,"name":"secret"}\n')
    result = subprocess.run([BINARY, "pg-load-columns", "hidden.jsonl", "stores"],
                            cwd=fixture.root, env=fixture.env, capture_output=True, timeout=60)
    assert result.returncode == 1 and b"secret" not in result.stderr, result.stderr
    assert b"sqlstate=23514" in result.stderr and b"constraint=no_hidden" in result.stderr
    fixture.sql("ALTER TABLE stores DROP CONSTRAINT no_hidden")


def check_retries(fixture):
    started = time.monotonic()
    with relay(f"{fixture.root}/.s.PGSQL.{fixture.env['PGPORT']}", 0) as (port, accepted):
        with changed_environment(fixture, PGHOST="127.0.0.1", PGPORT=port, PGSSLMODE="disable"):
            load_row(fixture, code=1)
        assert len(accepted) == CONNECTION_ATTEMPTS, len(accepted)
    assert time.monotonic() - started >= 1.75


def check_lost_connection(fixture):
    fixture.sql("CREATE TABLE lossy(id bigint PRIMARY KEY, name text);"
                "INSERT INTO lossy SELECT id, repeat('é', 100) FROM generate_series(1,5000) id")
    directory = fixture.root / "lossy"
    directory.mkdir()
    with relay(f"{fixture.root}/.s.PGSQL.{fixture.env['PGPORT']}", 300_000) as (port, accepted):
        with changed_environment(fixture, PGHOST="127.0.0.1", PGPORT=port, PGSSLMODE="disable"):
            fixture.run("pg-export", "lossy", "lossy", code=1)
        assert len(accepted) == CONNECTION_ATTEMPTS, len(accepted)
    assert [path.name for path in directory.iterdir()] == ["watermark.json"]
    (fixture.root / "direct").mkdir()
    assert fixture.run("pg-export", "lossy", "direct")["rows"] == 5000
    assert len(fixture.rows("direct/part-0.jsonl")) == 5000


def wait_for_lock_waiter(fixture):
    deadline = time.monotonic() + 10
    query = "SELECT count(*) FROM pg_locks WHERE NOT granted"
    while fixture.sql(query) == "0":
        if time.monotonic() > deadline:
            raise TimeoutError("export never reached the server")
        time.sleep(0.05)


@contextmanager
def locked_table(fixture, table):
    command = ["psql", "-XAtq", "-v", "ON_ERROR_STOP=1"]
    with subprocess.Popen(command, env=fixture.env, cwd=fixture.root, text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as holder:
        holder.stdin.write(f"BEGIN; LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE;\nSELECT 1;\n")
        holder.stdin.flush()
        assert holder.stdout.readline().strip() == "1"
        try:
            yield
        finally:
            holder.stdin.write("ROLLBACK;\n")
            holder.stdin.close()


def check_interruption(fixture):
    directory = fixture.root / "interrupt"
    directory.mkdir()
    fixture.run("pg-export", "stores", "interrupt")
    original = (directory / "watermark.json").read_bytes()
    fixture.sql("INSERT INTO stores VALUES (7, 'later')")
    with locked_table(fixture, "stores"):
        command = [BINARY, "pg-export", "stores", "interrupt"]
        with subprocess.Popen(command, env=fixture.env, cwd=fixture.root) as child:
            try:
                wait_for_lock_waiter(fixture)
            finally:
                child.kill()
                child.wait()
        assert child.returncode == -9
    assert (directory / "watermark.json").read_bytes() == original
    assert fixture.run("pg-export", "stores", "interrupt")["last_id"] == 7
    assert fixture.rows("interrupt/part-1.jsonl") == [dict(id=7, name="later")]


def main():
    with private_cluster() as database:
        restart_with_tcp(database, free_port())
        database.sql("CREATE TABLE stores(id bigint PRIMARY KEY, name text)")
        (database.root / "one.jsonl").write_text(json.dumps(dict(id=1, name="x")) + "\n")
        check_passwords(database)
        check_settings(database)
        check_refusal_message(database)
        check_retries(database)
        check_lost_connection(database)
        check_interruption(database)
    print("PASS: passwords, settings, safe errors, retries, lost connections and interruption")


if __name__ == "__main__":
    main()
