"""Tests for the environment preflight gate.

The failure this pins (external evaluation, 2026-12-30): on a host
without bubblewrap, every sandbox run comes back "crashed" and intake
reports the *reference solution* as failing — an environment problem
masquerading as a code verdict. The gate must raise a plain-language
EnvironmentNotReady BEFORE any execution, and must never be recorded
as an order rejection or a verdict.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import preflight
from src.orders import Clock
from src.taskdata import load_task
from src.verifier import VerificationService

TASK = "task_a_merge_intervals"


class TestPreflightChecks(unittest.TestCase):
    def test_this_host_is_ready(self):
        # The suite runs on a host with the engine's prerequisites;
        # if this fails, the host — not the code — is the problem, and
        # the failure message must say what is missing.
        problems = preflight.check_environment()
        self.assertEqual(problems, [], msg=str(preflight.EnvironmentNotReady(problems)))

    def test_missing_binary_is_named_with_remedy(self):
        real_which = preflight.shutil.which

        def fake_which(name, *args, **kwargs):
            return None if name == "bwrap" else real_which(name, *args, **kwargs)

        with mock.patch.object(preflight.shutil, "which", side_effect=fake_which):
            problems = preflight.check_environment()
        checks = {p["check"] for p in problems}
        self.assertIn("binary:bwrap", checks)
        problem = next(p for p in problems if p["check"] == "binary:bwrap")
        self.assertIn("bubblewrap", problem["why"])
        self.assertTrue(problem["fix"])

    def test_require_environment_raises_with_plain_language(self):
        with mock.patch.object(
            preflight, "check_environment",
            return_value=[{
                "check": "binary:bwrap",
                "detail": "bwrap not found on PATH",
                "why": "needed for sandboxes",
                "fix": "install bubblewrap",
            }],
        ):
            with self.assertRaises(preflight.EnvironmentNotReady) as ctx:
                preflight.require_environment()
        message = str(ctx.exception)
        self.assertIn("bwrap", message)
        self.assertIn("No verdict was issued", message)


class TestServiceGate(unittest.TestCase):
    def test_environment_failure_is_not_an_order_rejection(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        with mock.patch.object(
            preflight, "require_environment",
            side_effect=preflight.EnvironmentNotReady([{
                "check": "sandbox_probe",
                "detail": "probe sandbox failed to start",
                "why": "isolation",
                "fix": "run as root",
            }]),
        ):
            with self.assertRaises(preflight.EnvironmentNotReady):
                svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        # Nothing was created, nothing was recorded: the refusal is an
        # environment statement, not a verdict on anyone's code.
        self.assertEqual(svc.orders, {})
        self.assertEqual(svc.ledger, [])


if __name__ == "__main__":
    unittest.main()
