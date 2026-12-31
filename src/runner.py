"""Isolated runner — executes untrusted submission code against tests.

Architecture (hardened after adversarial review):

  Two separate bubblewrap sandboxes per run, so the submission and the
  test collector never share a process, a mount namespace, or a pid
  namespace:

    sandbox A "worker"  — imports ONLY the submission module and answers
                          function calls over a unix socket. It never
                          sees the tests or the expected values.
    sandbox B "driver"  — owns the test files and a result collector.
                          It never imports the submission; an RPC proxy
                          module named ``submission`` forwards each call
                          into sandbox A.

  Each sandbox: bubblewrap with an ALLOWLIST rootfs — a fresh root
  containing only the runtime tree (/usr, read-only), the merged-usr
  symlinks, a generated /proc and /dev, an empty /tmp, and the /job
  and /sock binds. Every other host tree (/etc, /home, /var, the
  workspace, …) does not exist inside the sandbox at all, so there
  is nothing outside the list to enumerate or read. Plus a private
  network namespace with no interfaces (`unshare -n`), a fresh
  pid/ipc/uts namespace, a minimal scrubbed environment, and a
  privilege drop to uid/gid 65534 (nobody) via setpriv. prlimit applies
  RLIMIT_CPU / RLIMIT_AS / RLIMIT_FSIZE / RLIMIT_NOFILE / RLIMIT_NPROC —
  NPROC is enforced now that the code no longer runs as uid 0.

  Result integrity: the parent computes the expected set of test IDs by
  AST-parsing the test sources (no execution) and accepts a run only if
  the driver reports exactly that set. Anything else is "crashed".

  Feedback masking: results carry per-test {id, status} only — no
  tracebacks, no assertion text, no captured output — so hidden-test
  expected values cannot leak through failure feedback.

Honest limits (still true after this hardening):
  * The only host tree inside the sandbox is /usr (the Python runtime:
    interpreter, standard library, shared libraries), bound read-only.
    Its contents are public system data — nothing secret may ever be
    placed under /usr. /etc is deliberately absent: account databases,
    host configuration, and any secret stored there are unreachable,
    as is every other non-allowlisted path (home directories, the
    repository checkout, the issuer keys).
  * RLIMIT_NPROC is a per-real-uid budget shared by both sandboxes
    (both run as uid 65534); it caps a fork bomb at the configured
    count instead of isolating per-sandbox counts. No cgroup limits.
  * A default-allow seccomp filter with a deny list (cross-process
    memory access, mount/namespace manipulation, module loading,
    keyrings, io_uring, personality, …) is applied to both sandboxes
    when libseccomp is present on the host; it is not a microVM, and
    the sandboxes still share the host kernel.
  * The call contract is JSON: test arguments and submission return
    values must be JSON-serializable (the fixtures are).
  * Test discovery covers direct unittest.TestCase subclasses (the
    expected-ID set is derived by parsing). Suites built on inherited
    test classes or the load_tests protocol are rejected as "crashed"
    — fail-closed, never silently under-counted.
  * Isolation depends on this host: root (for setpriv), `unshare`,
    `bwrap`, `prlimit` must exist. Re-verify on any other host.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
_WORKER_SRC = os.path.join(_SRC_DIR, "_worker.py")
_DRIVER_SRC = os.path.join(_SRC_DIR, "_driver.py")

_SANDBOX_UID = 65534
_MINIMAL_ENV = (("PATH", "/usr/local/bin:/usr/bin:/bin"), ("LANG", "C.UTF-8"))
# Allowlist rootfs: the only host trees bound into a sandbox are the
# runtime trees below (read-only). _ROOT_LINKS names the merged-usr
# top-level entries, recreated as symlinks (or read-only binds on a
# host that keeps them as real directories). If the host interpreter
# lives under /usr/local, that tree joins the runtime list — the only
# addition ever made, and only because the interpreter requires it.
_RUNTIME_TREES = ["/usr"]
if sys.executable.startswith("/usr/local/"):
    _RUNTIME_TREES.append("/usr/local")
_ROOT_LINKS = ("bin", "sbin", "lib", "lib32", "lib64", "libx32")
_NPROC = 64
_FSIZE_MB = 10


# -- seccomp ---------------------------------------------------------------
# A default-allow seccomp filter with a deny list (flatpak-style):
# syscalls the payload never needs that are classic escape / kernel-
# attack surface — cross-process memory access, mount and namespace
# manipulation, module loading, keyrings, io_uring, personality. A
# denied call returns EPERM rather than killing the process, so a stray
# library probe degrades to a visible error instead of a silent death.
# The BPF program is generated once per parent process via libseccomp
# and handed to bwrap as an fd (`--seccomp`). If libseccomp is missing
# on the host, the runner proceeds without this extra filter (every
# other isolation layer is unchanged); seccomp_state() reports which
# mode is in effect, and the regression tests require "active" before
# they probe the filter.
_SECCOMP_DENY = (
    "ptrace", "process_vm_readv", "process_vm_writev", "pidfd_getfd",
    "mount", "umount2", "pivot_root", "chroot", "unshare", "setns",
    "move_mount", "open_tree", "fsopen", "fsconfig", "fsmount", "mount_setattr",
    "init_module", "finit_module", "delete_module", "create_module",
    "kexec_load", "kexec_file_load", "reboot",
    "bpf", "perf_event_open", "userfaultfd",
    "io_uring_setup", "io_uring_enter", "io_uring_register",
    "add_key", "keyctl", "request_key",
    "open_by_handle_at", "name_to_handle_at",
    "swapon", "swapoff", "acct", "syslog",
    "settimeofday", "adjtimex", "clock_settime", "clock_adjtime",
    "personality",
)
_SCMP_ACT_ALLOW = 0x7FFF0000
_SCMP_ACT_ERRNO_EPERM = 0x00050000 | 1

_seccomp_bpf: bytes | None = None
_seccomp_state: str | None = None


def _seccomp_bpf_bytes() -> bytes | None:
    """Generate the deny-list BPF program once (via libseccomp) and
    cache the raw bytes, or None if libseccomp is unavailable here."""
    global _seccomp_bpf, _seccomp_state
    if _seccomp_state is not None:
        return _seccomp_bpf
    _seccomp_state = "unavailable"
    try:
        import ctypes

        lib = ctypes.CDLL("libseccomp.so.2")
        lib.seccomp_init.restype = ctypes.c_void_p
        lib.seccomp_init.argtypes = [ctypes.c_uint32]
        lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
        lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        lib.seccomp_rule_add.restype = ctypes.c_int
        lib.seccomp_rule_add.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint,
        ]
        lib.seccomp_export_bpf.restype = ctypes.c_int
        lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.seccomp_release.argtypes = [ctypes.c_void_p]

        ctx = lib.seccomp_init(_SCMP_ACT_ALLOW)
        if not ctx:
            return None
        fd = os.memfd_create("sealsmith-seccomp-build", 0)
        try:
            for name in _SECCOMP_DENY:
                nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
                if nr < 0:
                    continue  # syscall does not exist on this arch/kernel
                if lib.seccomp_rule_add(ctx, _SCMP_ACT_ERRNO_EPERM, nr, 0) != 0:
                    return None
            if lib.seccomp_export_bpf(ctx, fd) != 0:
                return None
            os.lseek(fd, 0, os.SEEK_SET)
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            _seccomp_bpf = b"".join(chunks)
        finally:
            os.close(fd)
            lib.seccomp_release(ctx)
    except Exception:
        return None
    _seccomp_state = "active"
    return _seccomp_bpf


def _fresh_seccomp_fd() -> int | None:
    """A NEW memfd holding the BPF program, offset at 0. Each sandbox
    needs its own fd: bwrap reads the program from the fd it inherits,
    and fds inherited by two children share one file offset — the
    second bwrap would read from EOF and reject the empty program."""
    bpf = _seccomp_bpf_bytes()
    if bpf is None:
        return None
    fd = os.memfd_create("sealsmith-seccomp", 0)
    os.write(fd, bpf)
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


def seccomp_state() -> str:
    """"active" when the deny-list filter is being applied to sandboxes,
    "unavailable" when libseccomp is missing on this host."""
    _seccomp_bpf_bytes()
    return _seccomp_state or "unavailable"


def _expected_test_ids(test_codes: list[str]) -> set[str]:
    """Test IDs the driver must report, derived by parsing (never
    executing) the test sources. ID shape matches unittest's test.id()
    for modules loaded as tests_<i>."""
    ids: set[str] = set()
    for i, code in enumerate(test_codes):
        try:
            tree = ast.parse(code)
        except SyntaxError:
            # Unparseable test source contributes no expected IDs; the
            # driver will surface it as an import error downstream.
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            is_testcase = any(
                (isinstance(b, ast.Name) and b.id == "TestCase")
                or (isinstance(b, ast.Attribute) and b.attr == "TestCase")
                for b in node.bases
            )
            if not is_testcase:
                continue
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    ids.add(f"tests_{i}.{node.name}.{item.name}")
    return ids


def _rootfs_args() -> list[str]:
    """bwrap arguments building the allowlist rootfs. Anything not
    listed here — /etc, /home, /var, the workspace, the issuer keys —
    does not exist inside the sandbox."""
    args: list[str] = []
    for tree in _RUNTIME_TREES:
        if os.path.isdir(tree):
            args += ["--ro-bind", tree, tree]
    for name in _ROOT_LINKS:
        path = "/" + name
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]
    return args


def _sandbox_cmd(
    jobdir: str,
    sockdir: str,
    script_name: str,
    script_args: list[str],
    *,
    cpu_s: int,
    memory_mb: int,
    seccomp_fd: int | None = None,
) -> list[str]:
    cmd = [
        "unshare", "-n", "--",
        "bwrap",
        "--unshare-pid", "--unshare-ipc", "--unshare-uts",
        "--hostname", "sealsmith-sandbox",
    ]
    cmd += _rootfs_args()
    cmd += [
        # An empty /tmp: TMPDIR points at /job anyway, but stdlib code
        # that falls back to /tmp gets a scratch dir holding nothing.
        "--tmpfs", "/tmp",
        # Fresh procfs scoped to the new pid namespace, so /proc shows
        # only the sandbox's own processes and /proc/<pid>/root leads
        # back into this same allowlist root — never the host's, and
        # never the sibling sandbox's. (The host-/proc variant of this
        # leak was found by external review, 2026-12-23; covered by
        # test T8 in tests/test_hardening.py.)
        "--proc", "/proc",
        "--dev", "/dev",
        "--dir", "/job", "--bind", jobdir, "/job",
        "--dir", "/sock", "--bind", sockdir, "/sock",
        "--remount-ro", "/",
        "--chdir", "/job",
        "--clearenv",
    ]
    for key, value in _MINIMAL_ENV:
        cmd += ["--setenv", key, value]
    if seccomp_fd is not None:
        cmd += ["--seccomp", str(seccomp_fd)]
    cmd += [
        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        "--setenv", "HOME", "/job",
        "--setenv", "TMPDIR", "/job",
        "--die-with-parent", "--new-session",
        "--",
        "setpriv", "--reuid", str(_SANDBOX_UID), "--regid", str(_SANDBOX_UID),
        "--clear-groups",
        "prlimit",
        f"--nproc={_NPROC}:{_NPROC}",
        f"--cpu={cpu_s}:{cpu_s + 1}",
        f"--as={memory_mb * 1024 * 1024}:{memory_mb * 1024 * 1024}",
        f"--fsize={_FSIZE_MB * 1024 * 1024}:{_FSIZE_MB * 1024 * 1024}",
        "--nofile=64:64",
        "--", "python3", "-I", "-B", f"/job/{script_name}", *script_args,
    ]
    return cmd


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _crashed(wall: float, note: str) -> dict:
    return {
        "status": "crashed",
        "tests_run": 0, "passed": 0, "failed": 0, "errors": 0,
        "per_test": [], "import_error": False,
        "wall_s": wall, "stdout_tail": "",
        "crash_note": note,
    }


def run_tests(
    submission_code: str,
    test_codes: list[str],
    *,
    timeout_s: float = 10.0,
    memory_mb: int = 512,
    cpu_s: int = 8,
) -> dict:
    """Run `test_codes` (unittest sources) against `submission_code`.

    Returns a dict: status completed|timeout|crashed, tests_run, passed,
    failed, errors, per_test ([{id, status}] only), import_error (bool),
    wall_s, stdout_tail (always empty — output is never fed back).
    """
    started = time.monotonic()
    expected_ids = _expected_test_ids(test_codes)
    sfd_worker = _fresh_seccomp_fd()
    sfd_driver = _fresh_seccomp_fd()

    jobroot = tempfile.mkdtemp(prefix="sealsmith-job-")
    worker_job = os.path.join(jobroot, "worker_job")
    driver_job = os.path.join(jobroot, "driver_job")
    sockdir = os.path.join(jobroot, "sock")
    for d in (worker_job, driver_job):
        os.mkdir(d)
        os.chmod(d, 0o755)
    os.mkdir(sockdir)
    os.chmod(sockdir, 0o777)
    sock_path = os.path.join(sockdir, "sock")

    def _put(directory: str, name: str, content: str) -> None:
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(path, 0o644)

    _put(worker_job, "submission.py", submission_code)
    shutil.copyfile(_WORKER_SRC, os.path.join(worker_job, "_worker.py"))
    os.chmod(os.path.join(worker_job, "_worker.py"), 0o644)
    test_args = []
    for i, code in enumerate(test_codes):
        _put(driver_job, f"tests_{i}.py", code)
        test_args.append(f"/job/tests_{i}.py")
    shutil.copyfile(_DRIVER_SRC, os.path.join(driver_job, "_driver.py"))
    os.chmod(os.path.join(driver_job, "_driver.py"), 0o644)

    worker_err = open(os.path.join(jobroot, "worker.stderr"), "wb")
    driver_out = open(os.path.join(jobroot, "driver.stdout"), "wb")
    driver_err = open(os.path.join(jobroot, "driver.stderr"), "wb")
    worker = None
    driver = None
    try:
        worker = subprocess.Popen(
            _sandbox_cmd(worker_job, sockdir, "_worker.py",
                         ["/sock/sock", "/job/submission.py"],
                         cpu_s=cpu_s, memory_mb=memory_mb, seccomp_fd=sfd_worker),
            stdout=subprocess.DEVNULL, stderr=worker_err,
            start_new_session=True,
            pass_fds=(sfd_worker,) if sfd_worker is not None else (),
        )
        if sfd_worker is not None:
            os.close(sfd_worker)  # the child holds its own inherited copy
        # The worker creates the socket before importing the submission,
        # so its appearance only proves the sandbox started.
        deadline = started + min(timeout_s, 30.0)
        while not os.path.exists(sock_path):
            if worker.poll() is not None:
                return _crashed(time.monotonic() - started, "worker sandbox exited before listen")
            if time.monotonic() > deadline:
                return _crashed(time.monotonic() - started, "worker socket never appeared")
            time.sleep(0.02)

        driver = subprocess.Popen(
            _sandbox_cmd(driver_job, sockdir, "_driver.py",
                         ["/sock/sock", *test_args],
                         cpu_s=cpu_s + 10, memory_mb=memory_mb, seccomp_fd=sfd_driver),
            stdout=driver_out, stderr=driver_err,
            start_new_session=True,
            pass_fds=(sfd_driver,) if sfd_driver is not None else (),
        )
        if sfd_driver is not None:
            os.close(sfd_driver)  # the child holds its own inherited copy
        try:
            driver.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "tests_run": 0, "passed": 0, "failed": 0, "errors": 0,
                "per_test": [], "import_error": False,
                "wall_s": time.monotonic() - started, "stdout_tail": "",
            }
        wall = time.monotonic() - started
        driver_out.flush()
        with open(driver_out.name, "r", encoding="utf-8", errors="replace") as fh:
            lines = [ln for ln in fh.read().splitlines() if ln.strip()]
        if driver.returncode != 0 or not lines:
            return _crashed(wall, f"driver exited rc={driver.returncode}")
        try:
            result = json.loads(lines[-1])
        except json.JSONDecodeError:
            return _crashed(wall, "driver output was not JSON")
        result["wall_s"] = wall
        result["stdout_tail"] = ""
        if result.get("import_error"):
            # The submission itself failed to import in sandbox A; the
            # driver legitimately ran zero tests. This is a completed
            # (failed) verification, not a runner crash.
            result["status"] = "completed"
            return result
        got_ids = {t["id"] for t in result.get("per_test", [])}
        if (
            result.get("aborted")
            or got_ids != expected_ids
            or result.get("tests_run") != len(expected_ids)
        ):
            crashed = _crashed(wall, "driver result did not match the expected test set")
            crashed["per_test"] = result.get("per_test", [])
            crashed["import_error"] = bool(result.get("import_error"))
            return crashed
        result["status"] = "completed"
        return result
    finally:
        if driver is not None and driver.poll() is None:
            _kill_group(driver)
        if worker is not None and worker.poll() is None:
            _kill_group(worker)
        for fh in (worker_err, driver_out, driver_err):
            fh.close()
        shutil.rmtree(jobroot, ignore_errors=True)
