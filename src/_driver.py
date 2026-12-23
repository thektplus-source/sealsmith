"""Sandbox-B driver — owns the tests, never imports the submission.

Runs inside its own bubblewrap sandbox (separate mount/pid namespace
from sandbox A). Installs an RPC proxy module named ``submission`` so
test files keep their usual ``from submission import <fn>`` shape, while
every call crosses a process boundary into sandbox A. The submission's
code — including any monkey-patching of ``sys.modules``/``unittest`` or
``sys.exit``/``os._exit`` tricks — executes only inside sandbox A and
cannot reach this collector.

Feedback masking: per-test records contain ONLY {id, status}. No
tracebacks, no assertion messages, no expected values ever leave this
process, so hidden-test content cannot leak through failure feedback.
"""

import importlib.util
import json
import os
import socket
import sys
import time
import types
import unittest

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


def _send(conn, obj) -> None:
    data = json.dumps(obj).encode("utf-8")
    conn.sendall(len(data).to_bytes(4, "big") + data)


class _CallFailed(Exception):
    """Raised in the proxy stub when the worker cannot answer."""


class _Collector(unittest.TestResult):
    """Records {id, status} only — deliberately no error details."""

    def __init__(self) -> None:
        super().__init__()
        self.per_test = []

    def _record(self, test, status):
        self.per_test.append({"id": test.id(), "status": status})

    def addSuccess(self, test):
        super().addSuccess(test)
        self._record(test, "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, "fail")

    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, "error")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._record(test, "skip")


def _empty_result() -> dict:
    return {
        "import_error": False,
        "tests_run": 0,
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "per_test": [],
        "aborted": False,
    }


def main() -> int:
    sock_path = sys.argv[1]
    test_paths = sys.argv[2:]
    result = _empty_result()

    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deadline = time.monotonic() + 30.0
    while True:
        try:
            conn.connect(sock_path)
            break
        except OSError:
            if time.monotonic() > deadline:
                result["aborted"] = True
                print(json.dumps(result))
                return 0
            time.sleep(0.05)

    try:
        ready = _recv(conn)
    except (OSError, ValueError):
        ready = None
    if ready is None:
        result["aborted"] = True
        print(json.dumps(result))
        return 0
    if ready.get("import_error"):
        result["import_error"] = True
        print(json.dumps(result))
        return 0

    def _sync_back(originals, after):
        """Reflect post-call argument state into the caller's objects,
        restoring the side-effect visibility an in-process call has.
        Only list/dict containers can be updated in place; anything else
        keeps call-by-value semantics (documented limitation)."""
        if not isinstance(after, list):
            return
        for orig, new in zip(originals, after):
            if isinstance(orig, list) and isinstance(new, list):
                orig[:] = new
            elif isinstance(orig, dict) and isinstance(new, dict):
                orig.clear()
                orig.update(new)

    def rpc(name, args, kwargs):
        try:
            _send(conn, {"fn": name, "args": list(args), "kwargs": kwargs})
            resp = _recv(conn)
        except (OSError, ValueError) as exc:
            raise _CallFailed(f"worker unreachable: {exc}") from exc
        if resp is None:
            raise _CallFailed("worker died mid-run")
        _sync_back(list(args), resp.get("args_after"))
        kwargs_after = resp.get("kwargs_after")
        if isinstance(kwargs_after, dict):
            for key, orig in kwargs.items():
                if key in kwargs_after:
                    _sync_back([orig], [kwargs_after[key]])
        if resp.get("ok"):
            return resp.get("value")
        raise _CallFailed(f"submission raised {resp.get('exc', 'Error')}")

    def _make_stub(fn_name):
        def stub(*args, **kwargs):
            return rpc(fn_name, args, kwargs)

        return stub

    proxy = types.ModuleType("submission")

    def _proxy_getattr(name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _make_stub(name)

    proxy.__getattr__ = _proxy_getattr
    sys.modules["submission"] = proxy

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for path in test_paths:
        mod_name = os.path.splitext(os.path.basename(path))[0]
        try:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
            suite.addTests(loader.loadTestsFromModule(mod))
        except BaseException:
            result["import_error"] = True
            print(json.dumps(result))
            return 0

    collector = _Collector()
    suite.run(collector)
    result["per_test"] = collector.per_test
    result["tests_run"] = collector.testsRun
    result["passed"] = sum(1 for t in collector.per_test if t["status"] == "pass")
    result["failed"] = sum(1 for t in collector.per_test if t["status"] == "fail")
    result["errors"] = sum(1 for t in collector.per_test if t["status"] == "error")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
