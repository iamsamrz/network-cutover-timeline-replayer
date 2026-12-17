"""Replay timestamped network cutover snapshots and verify each decision."""

import argparse
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import subprocess
import sys
import tempfile


DECISION_EXITS = {"proceed": 0, "hold": 1, "roll_back": 3}


def parse_at(value):
    if not isinstance(value, str):
        raise ValueError("event times must be strings with a UTC offset")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if parsed.utcoffset() is None:
        raise ValueError("event times must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def invoke(script, *args, valid_exits):
    result = subprocess.run(
        [sys.executable, "-I", str(script), *map(str, args)],
        cwd=script.parent, capture_output=True, timeout=30,
    )
    if result.returncode not in valid_exits:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{script.name} exited {result.returncode}: {detail}")
    return result.returncode, json.loads(result.stdout, object_pairs_hook=unique_keys)


def replay(events, rules, plan, rollback, evaluator, engine, verifier):
    if not isinstance(events, list) or not events:
        raise ValueError("timeline must be a nonempty array of events")
    prepared = []
    for event in events:
        if not isinstance(event, dict) or event.keys() != {"at", "observations"}:
            raise ValueError("each event must have at and observations fields")
        at = parse_at(event["at"])
        if prepared and at <= prepared[-1][0]:
            raise ValueError("event times must be strictly increasing")
        prepared.append((at, event["observations"]))

    steps, changes = [], []
    with tempfile.TemporaryDirectory() as temp:
        workspace = Path(temp)
        inputs = {
            "rules": rules, "planner-report": plan, "rollback-report": rollback,
            "evaluator": evaluator, "engine": engine, "verifier": verifier,
        }
        paths = {}
        for role, source in inputs.items():
            suffix = ".py" if role in ("evaluator", "engine", "verifier") else ".json"
            paths[role] = workspace / (role + suffix)
            paths[role].write_bytes(source.read_bytes())

        for index, (at, snapshot) in enumerate(prepared, 1):
            timestamp = at.isoformat()
            directory = workspace / str(index)
            directory.mkdir()
            observations = directory / "observations.json"
            checks_file = directory / "checks.json"
            recorded = directory / "recorded.json"
            write_json(observations, snapshot)
            _, checks = invoke(paths["evaluator"], "--rules", paths["rules"], "--observations",
                               observations, "--at", timestamp, valid_exits=(0,))
            write_json(checks_file, checks)
            code, decision = invoke(paths["engine"], "--plan", paths["planner-report"],
                                    "--rollback", paths["rollback-report"], "--checks", checks_file,
                                    "--at", timestamp, valid_exits=DECISION_EXITS.values())
            if DECISION_EXITS.get(decision["decision"]) != code:
                raise ValueError("Go/No-Go exit code does not match its decision")
            write_json(recorded, decision)
            # Each verifier run gets the exact check bytes and common reports used for its decision.
            for name in ("planner-report", "rollback-report"):
                (directory / paths[name].name).write_bytes(paths[name].read_bytes())
            _, manifest = invoke(paths["verifier"], "--evidence", directory,
                                 "--recorded", recorded, "--engine", paths["engine"], valid_exits=(0,))
            if (manifest["status"] != "verified" or manifest["differences"]
                    or manifest["files"]["checks"]["sha256"] != hashlib.sha256(checks_file.read_bytes()).hexdigest()):
                raise ValueError("Evidence Verifier did not confirm the decision and checks")

            current = decision["decision"]
            prior = steps[-1]["decision"]["decision"] if steps else None
            old_checks = steps[-1]["checks"]["checks"] if steps else {}
            new_checks = checks["checks"]
            changed_checks = {
                name: {"before": old_checks.get(name), "after": new_checks.get(name)}
                for name in sorted(old_checks.keys() | new_checks.keys())
                if old_checks.get(name) != new_checks.get(name)
            }
            if current != prior:
                changes.append({"at": timestamp, "from": prior, "to": current,
                                "changed_checks": changed_checks})
            remaining = (parse_at(decision["rollback_deadline"]) - at).total_seconds()
            steps.append({
                "at": timestamp, "seconds_to_rollback_cutoff": remaining, "checks": checks,
                "decision": decision, "verification": manifest,
            })
    return {"decision_changes": changes, "steps": steps}


def markdown(report):
    lines = ["# Cutover timeline replay", ""]
    for step in report["steps"]:
        decision = step["decision"]["decision"].replace("_", " ").upper()
        lines.extend([
            f"## {step['at']} · {decision}",
            "",
            f"- Seconds to rollback cutoff: {step['seconds_to_rollback_cutoff']:g}",
            "- Evidence verification: **VERIFIED**",
        ])
        for reason in step["decision"]["reasons"]:
            escaped = escape(" ".join(reason.split()), quote=False)
            escaped = "".join("\\" + char if char in "\\`*_{}[]~|" else char for char in escaped)
            lines.append(f"- {escaped}")
        lines.append("")
    return "\n".join(lines).rstrip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("timeline", "rules", "plan", "rollback", "evaluator", "engine", "verifier"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    try:
        report = replay(read_json(args.timeline), args.rules, args.plan, args.rollback,
                        args.evaluator, args.engine, args.verifier)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError,
            subprocess.TimeoutExpired) as exc:
        print(f"Replay failed: {exc}", file=sys.stderr)
        return 2
    print(markdown(report) if args.format == "markdown" else json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
