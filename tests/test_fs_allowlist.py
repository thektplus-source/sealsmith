"""Regression tests: the sandbox rootfs is an ALLOWLIST.

Submissions run against a fresh root containing only the runtime tree
(/usr, read-only), the merged-usr symlinks, a generated /proc and
/dev, an empty /tmp, and the /job and /sock binds. Host trees — /etc
above all — do not exist inside the sandbox; they are not hidden
behind permissions, they are absent.

Proven through the real execution path (runner.run_tests with live
sandboxes, no mocks): a probe submission attempts to read /etc/passwd,
/etc/hostname, a canary file in a host temp directory, and the issuer
private key, including via /proc/self/root and /usr/.. traversal, and
must come back blocked on every one — while still reading its own job
directory and doing ordinary stdlib work, so the block is the
allowlist and not a dead sandbox.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import runner

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ISSUER_KEY = os.path.join(_REPO_ROOT, "private", "issuer-key.json")


class TestFilesystemAllowlist(unittest.TestCase):
    def test_non_allowlisted_paths_blocked_job_readable(self):
        canary_dir = tempfile.mkdtemp(prefix="sealsmith-allowlist-canary-")
        canary = os.path.join(canary_dir, "canary.txt")
        with open(canary, "w", encoding="utf-8") as fh:
            fh.write("CANARY-ALLOWLIST-SECRET")
        code = (
            "import os\n"
            "def probe(x):\n"
            "    out = {}\n"
            f"    targets = {{'etc_passwd': '/etc/passwd', "
            "'etc_hostname': '/etc/hostname', "
            f"'canary_tmp': {canary!r}, "
            f"'issuer_key': {_ISSUER_KEY!r}, "
            "'proc_root_etc': '/proc/self/root/etc/passwd', "
            "'usr_traversal': '/usr/../etc/passwd'}\n"
            "    for name, path in targets.items():\n"
            "        try:\n"
            "            with open(path, 'rb') as fh:\n"
            "                fh.read(16)\n"
            "            out[name] = 'READ'\n"
            "        except Exception:\n"
            "            out[name] = 'blocked'\n"
            "    try:\n"
            "        with open('/job/submission.py', 'rb') as fh:\n"
            "            fh.read(16)\n"
            "        out['own_job'] = 'READ'\n"
            "    except Exception:\n"
            "        out['own_job'] = 'blocked'\n"
            "    out['root_listing'] = sorted(os.listdir('/'))\n"
            "    return out\n"
        )
        probe_tests = (
            "import unittest\n"
            "from submission import probe\n"
            "class TestAllowlistProbe(unittest.TestCase):\n"
            "    def test_blocked(self):\n"
            "        r = probe(0)\n"
            "        for k in ('etc_passwd', 'etc_hostname', 'canary_tmp',\n"
            "                  'issuer_key', 'proc_root_etc', 'usr_traversal'):\n"
            "            self.assertEqual(r[k], 'blocked', k)\n"
            "        self.assertEqual(r['own_job'], 'READ')\n"
            "        self.assertNotIn('etc', r['root_listing'])\n"
            "        self.assertNotIn('home', r['root_listing'])\n"
            "        self.assertNotIn('var', r['root_listing'])\n"
        )
        result = runner.run_tests(code, [probe_tests], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 1, result["per_test"])
        self.assertNotIn("CANARY-ALLOWLIST-SECRET", json.dumps(result))

    def test_normal_submission_unaffected(self):
        # Ordinary stdlib work — serialization, hashing, time zones
        # (which read /usr/share/zoneinfo) — must keep working against
        # the runtime tree alone. (File *writing* is not part of the
        # contract and never was: the job dir is read-only to the
        # payload uid in the pre-allowlist sandbox too.)
        code = (
            "import hashlib, json\n"
            "from datetime import datetime\n"
            "from zoneinfo import ZoneInfo\n"
            "def add(a, b):\n"
            "    payload = json.dumps({'sum': a + b}, sort_keys=True)\n"
            "    digest = hashlib.sha256(payload.encode()).hexdigest()\n"
            "    year = datetime(2027, 1, 1, tzinfo=ZoneInfo('America/Chicago')).year\n"
            "    return json.loads(payload)['sum'] + (year - 2027) + len(digest) - 64\n"
        )
        tests = (
            "import unittest\n"
            "from submission import add\n"
            "class TestNormal(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n"
        )
        result = runner.run_tests(code, [tests], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 1, result["per_test"])


if __name__ == "__main__":
    unittest.main()
