import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from timeline import invoke, main, read_json, replay

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.paths = {
            "timeline": EXAMPLES / "timeline.json",
            "rules": EXAMPLES / "rules.json",
            "plan": EXAMPLES / "planner-report.json",
            "rollback": EXAMPLES / "rollback-report.json",
            "evaluator": Path(os.environ.get("CUTOVER_EVALUATOR", ROOT.parent /
                                            "network-cutover-check-evaluator/evaluator.py")),
            "engine": Path(os.environ.get("CUTOVER_ENGINE", ROOT.parent /
                                         "network-cutover-go-no-go/cutover.py")),
            "verifier": Path(os.environ.get("CUTOVER_VERIFIER", ROOT.parent /
                                           "network-cutover-evidence-verifier/verifier.py")),
        }

    def arguments(self):
        return [item for key, path in self.paths.items() for item in (f"--{key}", str(path))]

    def test_two_site_chain_and_verified_hashes(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(self.arguments()), 0)
        report = json.loads(output.getvalue())
        self.assertEqual([(change["from"], change["to"]) for change in report["decision_changes"]],
                         [(None, "proceed"), ("proceed", "hold"), ("hold", "roll_back")])
        self.assertEqual(report["decision_changes"][1]["changed_checks"],
                         {"Site B routing neighbor": {"before": "pass", "after": "pending"}})
        self.assertEqual(report["decision_changes"][2]["changed_checks"],
                         {"Site B routing neighbor": {"before": "pending", "after": "fail"}})
        self.assertEqual([step["seconds_to_rollback_cutoff"] for step in report["steps"]], [240, 60, 0])
        for step, expected in zip(report["steps"], ("proceed", "hold", "roll_back")):
            manifest = step["verification"]
            self.assertEqual((manifest["status"], manifest["recorded_decision"],
                              manifest["replayed_decision"], manifest["differences"]),
                             ("verified", expected, expected, []))
            for role, report_key in (("checks", "checks"), ("recorded", "decision")):
                raw = (json.dumps(step[report_key], indent=2) + "\n").encode("utf-8")
                self.assertEqual(manifest["files"][role]["sha256"], hashlib.sha256(raw).hexdigest())

    def test_markdown_cli(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "timeline.py"), *self.arguments(), "--format", "markdown"],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Site B routing neighbor: pending", result.stdout)
        self.assertIn("Site B routing neighbor: fail", result.stdout)
        self.assertEqual(result.stdout.count("Evidence verification: **VERIFIED**"), 3)
        titles = [line.split(" · ")[-1] for line in result.stdout.splitlines() if line.startswith("## ")]
        self.assertEqual(titles, ["PROCEED", "HOLD", "ROLL BACK"])

    def test_repeated_decision_has_no_extra_transition(self):
        events = read_json(self.paths["timeline"])
        events.insert(1, {**events[0], "at": "2026-12-19T22:31:30-05:00"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline.json"
            path.write_text(json.dumps(events))
            self.paths["timeline"] = path
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(self.arguments()), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(len(report["steps"]), 4)
            self.assertEqual(len(report["decision_changes"]), 3)
            self.assertFalse(any(change["at"] == "2026-12-20T03:31:30+00:00"
                                 for change in report["decision_changes"]))
            self.assertEqual(report["steps"][1]["verification"]["status"], "verified")
            with contextlib.redirect_stdout(io.StringIO()) as rendered:
                self.assertEqual(main([*self.arguments(), "--format", "markdown"]), 0)
            self.assertEqual(rendered.getvalue().count("Evidence verification: **VERIFIED**"), 4)

    def test_bad_events_and_order(self):
        inputs = list(self.paths.values())[1:]
        for events in [
            [], {}, [None], [{"at": "x"}], [{"at": 1, "observations": {}}],
            [{"at": "2026-12-20T03:30:00", "observations": {}}],
            [{"at": "2026-12-20T03:30:00Z", "observations": {}},
             {"at": "2026-12-19T22:30:00-05:00", "observations": {}}],
        ]:
            with self.subTest(events=events), self.assertRaises(ValueError):
                replay(events, *inputs)

    def test_bad_json_and_command_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            path.write_text('[{"at":1,"at":2}]')
            self.paths["timeline"] = path
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(self.arguments()), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("duplicate JSON key", err.getvalue())
        failed = subprocess.CompletedProcess([], 2, b"", b"invalid checks")
        with patch("timeline.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(ValueError, "invalid checks"):
                invoke(ROOT / "example.py", valid_exits=(0,))

    def test_rejects_bad_engine_or_verifier_response(self):
        events = read_json(self.paths["timeline"])[:1]
        inputs = list(self.paths.values())[1:]
        evaluator = (0, {"checks": {}})
        for responses, expected in [
            ([evaluator, (1, {"decision": "proceed"})], "exit code"),
            ([evaluator, (0, {"decision": "proceed"}), (0, {"status": "mismatch"})],
             "did not confirm"),
            ([evaluator, (0, {"decision": "proceed"}),
              (0, {"status": "verified", "differences": [], "files": {"checks": {"sha256": "wrong"}}})],
             "did not confirm"),
        ]:
            with self.subTest(expected=expected), patch("timeline.invoke", side_effect=responses):
                with self.assertRaisesRegex(ValueError, expected):
                    replay(events, *inputs)
