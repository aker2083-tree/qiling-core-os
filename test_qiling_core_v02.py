"""Deterministic tests and miniature experience-transfer demonstration.

Run: python -m unittest -v test_qiling_core_v02.py
Not a reproduction or score on the official DejaVuBench.
"""
import sqlite3
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from qiling_core_v02 import (
    Assessment, ExperienceStore, QiLingCoreV02, Strategy, Task, explain,
)


def fixture():
    # Strategy A handles uppercase inputs only; B normalizes case.
    data = {"TAIPEI": 101, "NANTOU": 202}
    return [
        Strategy("exact@1", lambda s: data.get(s)),
        Strategy("normalize@1", lambda s: data.get(s.upper())),
    ]


def verifier(payload, output):
    expected = {"taipei": 101, "nantou": 202}[payload.lower()]
    passed = output == expected
    return Assessment(passed, float(passed), "match" if passed else "mismatch")


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "memory.sqlite3"
        self.store = ExperienceStore(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def core(self, **kwargs):
        return QiLingCoreV02(ExperienceStore(self.path), **kwargs)

    def test_cross_restart_experience_changes_next_choice(self):
        first = self.core().run(Task("lookup@1", "taipei"), fixture(), verifier)
        self.assertFalse(first.passed)
        self.assertEqual(first.attempts[0].strategy, "exact@1")
        # New core and store instances: no in-process history reused.
        second = self.core().run(Task("lookup@1", "nantou"), fixture(), verifier)
        self.assertTrue(second.passed)
        self.assertEqual(second.attempts[0].strategy, "normalize@1")
        self.assertEqual(second.initial_context[0].verified, 1)
        self.assertEqual(second.initial_context[0].last_reason_codes, ("mismatch",))

    def test_true_process_restart_reuses_evidence(self):
        program = """
import json, sys
from qiling_core_v02 import ExperienceStore, QiLingCoreV02, Task
from test_qiling_core_v02 import fixture, verifier
r = QiLingCoreV02(ExperienceStore(sys.argv[1])).run(
    Task("process@1", sys.argv[2]), fixture(), verifier)
print(json.dumps([r.attempts[0].strategy, r.passed]))
"""
        results = []
        for payload in ("taipei", "nantou"):
            cmd = [sys.executable, "-c", program, str(self.path), payload]
            output = subprocess.check_output(cmd, text=True, cwd=Path(__file__).parent)
            results.append(json.loads(output))
        self.assertEqual(results, [["exact@1", False], ["normalize@1", True]])

    def test_scope_and_strategy_version_isolation(self):
        self.core().run(Task("lookup@1", "taipei"), fixture(), verifier)
        isolated = self.core().run(Task("different@1", "taipei"), fixture(), verifier)
        self.assertEqual(isolated.attempts[0].strategy, "exact@1")
        self.assertEqual(self.store.prior("lookup@1", "exact@2").verified, 0)

    def test_verified_success_stops_bounded_attempts(self):
        r = self.core().run(Task("lookup@1", "taipei"), fixture(), verifier,
                            max_attempts=2)
        self.assertEqual([e.passed for e in r.attempts], [False, True])
        self.assertTrue(r.passed)
        self.assertEqual(len(self.store.history("lookup@1")), 2)

    def test_verifier_failure_does_not_become_training_signal(self):
        def bad_verifier(*args):
            raise RuntimeError("sensitive text")
        r = self.core().run(Task("lookup@1", "taipei"), fixture(), bad_verifier,
                            max_attempts=2)
        self.assertEqual(len(r.attempts), 1)
        self.assertEqual(r.attempts[0].status, "verification_error")
        self.assertIsNone(r.attempts[0].score)
        self.assertEqual(self.store.prior("lookup@1", "exact@1").verified, 0)
        self.assertNotIn("sensitive text", str(self.store.history("lookup@1")))

    def test_execution_failure_is_audited_without_invented_grade(self):
        def broken(_):
            raise RuntimeError("hidden")
        r = self.core().run(Task("lookup@1", "taipei"),
                            [Strategy("broken@1", broken), *fixture()],
                            verifier, max_attempts=3)
        self.assertTrue(r.passed)
        self.assertEqual(r.attempts[0].status, "execution_error")
        self.assertEqual(self.store.prior("lookup@1", "broken@1").verified, 0)

    def test_new_bad_evidence_can_reverse_learned_preference(self):
        good = lambda _: "right"
        bad = lambda _: "wrong"
        check = lambda _, value: Assessment(value == "right",
                                             float(value == "right"),
                                             "match" if value == "right" else "mismatch")
        for _ in range(5):
            self.core(history_window=3).run(Task("shift@1", None),
                                            [Strategy("A@1", good)], check)
        self.assertGreater(self.store.prior("shift@1", "A@1", 3).pass_estimate, .5)
        for _ in range(3):
            self.core(history_window=3).run(Task("shift@1", None),
                                            [Strategy("A@1", bad)], check)
        result = self.core(history_window=3).run(
            Task("shift@1", None), [Strategy("A@1", bad), Strategy("B@1", good)], check)
        self.assertEqual(result.attempts[0].strategy, "B@1")
        self.assertTrue(result.passed)

    def test_raw_payload_not_persisted_or_in_explanation(self):
        payload = "private-text-123"
        r = self.core().run(Task("privacy@1", payload),
                            [Strategy("echo@1", lambda p: p)],
                            lambda a, b: Assessment(a == b, 1., "equal"))
        self.assertNotIn(payload, str(explain(r)))
        self.assertNotIn(payload, str(self.store.history("privacy@1")))

    def test_memory_improves_fixture_over_fixed_baseline(self):
        # Independent databases, identical eight tasks, fresh object each step,
        # equal one-attempt budget. This intentionally simple setup is only a
        # sanity check of the mechanism; not a real-world effectiveness claim.
        payloads = ["taipei", "nantou"] * 4
        totals = {}
        for enabled in (False, True):
            path = Path(self.temp.name) / f"bench-{enabled}.sqlite3"
            results = [
                QiLingCoreV02(ExperienceStore(path), memory_enabled=enabled)
                .run(Task("lookup@1", p), fixture(), verifier).passed
                for p in payloads
            ]
            totals[enabled] = sum(results)
        self.assertEqual(totals, {False: 0, True: 7})

    def test_invalid_assessments_rejected(self):
        for score in (float("nan"), float("inf"), -1, 1.1, True, "1"):
            with self.assertRaises(ValueError):
                Assessment(True, score, "invalid")

    def test_store_rejects_unknown_schema_version(self):
        other = Path(self.temp.name) / "future.sqlite3"
        with sqlite3.connect(other) as db:
            db.execute("PRAGMA user_version = 999")
        with self.assertRaises(RuntimeError):
            ExperienceStore(other)

    def test_duplicate_strategy_key_rejected(self):
        s = fixture()[0]
        with self.assertRaises(ValueError):
            self.core().run(Task("lookup@1", "taipei"), [s, s], verifier)


if __name__ == "__main__":
    unittest.main()
