"""Sandbox-A worker — imports the submission and answers function calls.

Runs inside its own bubblewrap sandbox (see runner.py): non-root uid,
read-only rootfs with all user-data trees hidden, no network, prlimit
resource caps. The submission module is imported INTO this process, but
this process never sees the tests or the expected values — it only
receives call arguments from the driver in sandbox B and returns values.

Why a forged PASS is not possible from here: passing requires returning
exactly correct values for inputs the driver chooses; the expected
outputs never enter this sandbox. Protocol desync, process death, or
garbage replies only ever produce a FAIL for the submitter's own order.
"""

import importlib.util
import json
import os
import socket
import sys

MAX_MSG = 8 * 1024 * 1024


def _recv(conn):
    header = b""
    while len(header) < 4:
        chunk = conn.recv(4 - len(header))
        if not chunk:
            return None
        header += chunk
    n = int.from_bytes(header, "big")
    if n <= 0 or n > MAX_MSG:
        raise ValueError("bad message size")
    data = b""
    while len(data) < n:
        chunk = conn.recv(n - len(data))
        if not chunk:
            return None
        data += chunk
    return json.loads(data.decode("utf-8"))


def _send(conn, obj) -> bool:
    try:
        data = json.dumps(obj).encode("utf-8")
    except (TypeError, ValueError):
        data = json.dumps({"ok": False, "exc": "UnserializableResult"}).encode("utf-8")
    conn.sendall(len(data).to_bytes(4, "big") + data)
    return True


def main() -> int:
    sock_path, submission_path = sys.argv[1], sys.argv[2]
    if os.path.exists(sock_path):
        os.unlink(sock_path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    os.chmod(sock_path, 0o777)
    srv.listen(1)

    # Import AFTER listening, so the socket exists (and the driver can
    # connect) even if the submission hangs or dies during import.
    import_error = False
    mod = None
    try:
        spec = importlib.util.spec_from_file_location("submission", submission_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["submission"] = mod
        spec.loader.exec_module(mod)
    except BaseException:
        import_error = True

    conn, _ = srv.accept()
    try:
        _send(conn, {"ready": True, "import_error": import_error})
        if import_error:
            return 0
        while True:
            req = _recv(conn)
            if req is None:
                return 0
            fn = getattr(mod, req.get("fn", ""), None)
            if not callable(fn):
                _send(conn, {"ok": False, "exc": "AttributeError"})
                continue
            args = req.get("args", [])
            kwargs = req.get("kwargs", {})
            try:
                value = fn(*args, **kwargs)
                outcome = {"ok": True, "value": value}
            except BaseException as exc:  # SystemExit included: worker survives
                outcome = {"ok": False, "exc": type(exc).__name__}
            # Argument side effects are part of in-process call semantics
            # (a test may assert its input was NOT mutated). Ship the
            # post-call argument state back so the driver can reflect it
            # into the caller's objects.
            outcome["args_after"] = args
            outcome["kwargs_after"] = kwargs
            _send(conn, outcome)
    except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
