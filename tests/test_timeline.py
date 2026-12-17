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
