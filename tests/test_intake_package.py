"""Tests for the self-service task package path (src/intake.py).

Before this module, the only runnable tasks were the three bundled
demos with entry points hardcoded in src/taskdata.py ENTRY_POINTS —
a submitter with their own task had no documented way in. These tests
pin the generalized path: a five-file package directory loads into
the same order inputs the demos produce, malformed packages are
refused with a plain-language reason before anything runs, and a
package flows end to end through intake → verdict → signed receipt.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import intake, receipt as receipt_mod, signing
from src.orders import Clock, OrderRejected
from src.taskdata import ENTRY_POINTS, load_task
from src.verifier import VerificationService

SPEC = "# Task X — double_it\n\nImplement `double_it(n)` returning n * 2.\n"
PUBLIC_TESTS = (
    "import unittest\n"
    "from submission import double_it\n\n"
    "class TestPublic(unittest.TestCase):\n"
    "    def test_small(self):\n"
    "        self.assertEqual(double_it(2), 4)\n"
    "    def test_zero(self):\n"
    "        self.assertEqual(double_it(0), 0)\n"
)
HIDDEN_TESTS = (
    "import unittest\n"
    "from submission import double_it\n\n"
    "class TestHidden(unittest.TestCase):\n"
    "    def test_negative(self):\n"
    "        self.assertEqual(double_it(-3), -6)\n"
    "    def test_large(self):\n"
    "        self.assertEqual(double_it(10**6), 2 * 10**6)\n"
)
REFERENCE = "def double_it(n):\n    return n * 2\n"
CORRECT = REFERENCE
DEFECTIVE = "def double_it(n):\n    return n + 2\n"


def write_package(root, *, spec=SPEC, public=PUBLIC_TESTS, hidden=HIDDEN_TESTS,
                  reference=REFERENCE, task_json=None, skip=()):
    pkg = os.path.join(root, "my_task")
    os.makedirs(pkg, exist_ok=True)
    files = {
        "spec.md": spec,
        "public_tests.py": public,
        "hidden_tests.py": hidden,
        "reference.py": reference,
        "task.json": json.dumps(task_json if task_json is not None else {"entry_point": "double_it"}),
    }
    for name, content in files.items():
        if name in skip:
            continue
        with open(os.path.join(pkg, name), "w", encoding="utf-8") as fh:
            fh.write(content)
    return pkg


class TestPackageLoading(unittest.TestCase):
    def test_valid_package_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp)
            data = intake.load_task_package(pkg)
            form = data["form"]
            self.assertEqual(form["entry_point"], "double_it")
            self.assertEqual(form["task_id"], "my_task")
            self.assertEqual(form["title"], "Task X — double_it")
            import hashlib
            self.assertEqual(
                form["hidden_tests_sha256"],
                hashlib.sha256(HIDDEN_TESTS.encode("utf-8")).hexdigest(),
            )
            self.assertEqual(data["reference_code"], REFERENCE)
            self.assertEqual(data["hidden_tests_code"], HIDDEN_TESTS)

    def test_missing_file_is_a_plain_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, skip=("hidden_tests.py",))
            with self.assertRaises(intake.PackageError) as ctx:
                intake.load_task_package(pkg)
            self.assertIn("hidden_tests.py", str(ctx.exception))

    def test_missing_directory_is_a_plain_refusal(self):
        with self.assertRaises(intake.PackageError):
            intake.load_task_package("/nonexistent/package-dir")

    def test_entry_point_must_be_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, task_json={})
            with self.assertRaises(intake.PackageError) as ctx:
                intake.load_task_package(pkg)
            self.assertIn("entry_point", str(ctx.exception))

    def test_entry_point_must_be_an_identifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, task_json={"entry_point": "double it!"})
            with self.assertRaises(intake.PackageError):
                intake.load_task_package(pkg)

    def test_entry_point_must_exist_in_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, task_json={"entry_point": "triple_it"})
            with self.assertRaises(intake.PackageError) as ctx:
                intake.load_task_package(pkg)
            self.assertIn("triple_it", str(ctx.exception))

    def test_unparseable_reference_is_a_package_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, reference="def double_it(:\n")
            with self.assertRaises(intake.PackageError):
                intake.load_task_package(pkg)

    def test_task_json_overrides_are_whitelisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, task_json={
                "entry_point": "double_it",
                "mock_price_usd": 25.0,
                "hidden_tests_sha256": "0" * 64,  # must be ignored
            })
            data = intake.load_task_package(pkg)
            self.assertEqual(data["form"]["mock_price_usd"], 25.0)
            self.assertNotEqual(data["form"]["hidden_tests_sha256"], "0" * 64)


class TestBundledTasksUnchanged(unittest.TestCase):
    def test_demo_entry_points_come_out_the_same(self):
        for task_dir, entry_point in ENTRY_POINTS.items():
            data = load_task(task_dir)
            self.assertEqual(data["form"]["entry_point"], entry_point)
            self.assertEqual(data["form"]["task_id"], task_dir)


class TestPackageEndToEnd(unittest.TestCase):
    def _run(self, svc, pkg, code):
        data = intake.load_task_package(pkg)
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        svc.accept(order)
        svc.escrow(order)
        svc.submit(order, code)
        return order, svc.verify(order)

    def test_correct_submission_passes_and_gets_a_signed_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp)
            signer = signing.Keypair.generate()
            svc = VerificationService(clock=Clock(start=1_000_000.0), signer=signer)
            order, passed = self._run(svc, pkg, CORRECT)
            self.assertTrue(passed)
            receipt = svc.supplier_receipt(order)
            problems = receipt_mod.verify_receipt(receipt, signer.public_point, signer.key_id)
            self.assertEqual(problems, [])

    def test_defective_submission_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp)
            svc = VerificationService(clock=Clock(start=1_000_000.0))
            _order, passed = self._run(svc, pkg, DEFECTIVE)
            self.assertFalse(passed)

    def test_broken_reference_is_refused_at_intake(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = write_package(tmp, reference="def double_it(n):\n    return n + 1\n")
            data = intake.load_task_package(pkg)
            svc = VerificationService(clock=Clock(start=1_000_000.0))
            with self.assertRaises(OrderRejected):
                svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])


if __name__ == "__main__":
    unittest.main()
