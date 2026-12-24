"""Sandbox-A worker — supervisor process + serving child process.

Runs inside its own bubblewrap sandbox (see runner.py): non-root uid,
read-only rootfs with all user-data trees hidden, no network, prlimit
resource caps, seccomp deny-list filter.

Two processes live in this sandbox:

  * The SUPERVISOR (the process bwrap launches) binds the driver-facing
    socket and forks one child. It never imports the submission and
    never parses the call protocol — it relays raw bytes between the
    driver connection and the child over a socketpair.
  * The CHILD imports the submission module and answers function calls.
    It is the only code here that ever touches submission objects.

Why the split: a submission that corrupts its own process (monkey-
patching stdlib modules, os._exit, exhausting memory) cannot reach the
framing path, because the framing path is not in its process. The worst
a hostile or broken submission can do is die — which closes the relay
and fails its own order. The child also runs with PR_SET_PDEATHSIG, so
it cannot outlive the supervisor.

Why a forged PASS is not possible from here: passing requires returning
exactly correct values for inputs the driver chooses; the expected
outputs never enter this sandbox. Protocol desync, process death, or
garbage replies only ever produce a FAIL for the submitter's own order.
"""

import ctypes
import importlib.util
import json
import os
import signal
import socket
import sys
import threading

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


def _serve_child(link, submission_path) -> int:
    """Child process: import the submission and answer calls over
    `link` (one end of a socketpair). Same wire protocol the driver
    speaks; the supervisor in between is byte-transparent."""
    try:
        # PR_SET_PDEATHSIG: die with the supervisor, no matter what.
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)
    except Exception:
        pass
    import_error = False
    mod = None
    try:
        spec = importlib.util.spec_from_file_location("submission", submission_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["submission"] = mod
        spec.loader.exec_module(mod)
    except BaseException:
        import_error = True

    try:
        _send(link, {"ready": True, "import_error": import_error})
        if import_error:
            return 0
        while True:
            req = _recv(link)
            if req is None:
                return 0
            fn = getattr(mod, req.get("fn", ""), None)
            if not callable(fn):
                _send(link, {"ok": False, "exc": "AttributeError"})
                continue
            args = req.get("args", [])
            kwargs = req.get("kwargs", {})
            try:
                value = fn(*args, **kwargs)
                outcome = {"ok": True, "value": value}
            except BaseException as exc:  # SystemExit included: child survives
                outcome = {"ok": False, "exc": type(exc).__name__}
            # Argument side effects are part of in-process call semantics
            # (a test may assert its input was NOT mutated). Ship the
            # post-call argument state back so the driver can reflect it
            # into the caller's objects.
            outcome["args_after"] = args
            outcome["kwargs_after"] = kwargs
            _send(link, outcome)
    except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
        return 0
    return 0


def _pump(src, dst) -> None:
    """Forward raw bytes src -> dst until EOF, then half-close dst so
    the peer sees the end of the stream."""
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                break
            dst.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def main() -> int:
    sock_path, submission_path = sys.argv[1], sys.argv[2]
    if os.path.exists(sock_path):
        os.unlink(sock_path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    os.chmod(sock_path, 0o777)
    srv.listen(1)

    # Fork AFTER listening, so the socket file exists (and the runner
    # can see the sandbox is up) even if the submission hangs or dies
    # during import inside the child.
    parent_link, child_link = socket.socketpair()
    pid = os.fork()
    if pid == 0:
        try:
            srv.close()
            parent_link.close()
            code = _serve_child(child_link, submission_path)
        except BaseException:
            code = 1
        os._exit(code)

    child_link.close()
    conn = None
    try:
        conn, _ = srv.accept()
        to_child = threading.Thread(target=_pump, args=(conn, parent_link), daemon=True)
        to_driver = threading.Thread(target=_pump, args=(parent_link, conn), daemon=True)
        to_child.start()
        to_driver.start()
        # The session is over when either direction ends: the driver
        # disconnecting means the run is done; the child dying means
        # there is nothing left to relay to.
        to_child.join()
        to_driver.join()
    except OSError:
        pass
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        if conn is not None:
            conn.close()
        parent_link.close()
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
