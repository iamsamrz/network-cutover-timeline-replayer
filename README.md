# Network Cutover Timeline Replayer

[![Tests](https://github.com/iamsamrz/network-cutover-timeline-replayer/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/iamsamrz/network-cutover-timeline-replayer/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/iamsamrz/network-cutover-timeline-replayer)](https://github.com/iamsamrz/network-cutover-timeline-replayer/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](#quick-start)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamsamrz%2Fnetwork-cutover-timeline-replayer%2Fcoverage-badge%2Fcoverage-badge.json)](https://github.com/iamsamrz/network-cutover-timeline-replayer/actions/workflows/tests.yml)

Replay an offline network cutover from ordered observation snapshots and see when decisions changed, which checks changed, and how many seconds remained at each step. Each generated decision goes through Evidence Verifier before it appears in the output.

## Quick start

From the repository root, use Python 3.9 or later. Check out the three tested upstream releases as siblings.

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/iamsamrz/network-cutover-check-evaluator.git ../network-cutover-check-evaluator
git clone --branch v1.0.0 --depth 1 https://github.com/iamsamrz/network-cutover-go-no-go.git ../network-cutover-go-no-go
git clone --branch v1.0.0 --depth 1 https://github.com/iamsamrz/network-cutover-evidence-verifier.git ../network-cutover-evidence-verifier
python3 timeline.py --timeline examples/timeline.json --rules examples/rules.json \
  --plan examples/planner-report.json --rollback examples/rollback-report.json \
  --evaluator ../network-cutover-check-evaluator/evaluator.py \
  --engine ../network-cutover-go-no-go/cutover.py \
  --verifier ../network-cutover-evidence-verifier/verifier.py --format markdown
```

The fictional two-site example uses a 10:35 p.m. local rollback cutoff (UTC−05:00).

| Local time | Site B routing neighbor | Decision | Seconds to cutoff |
| --- | --- | --- | --- |
| 10:31 p.m. | Established | PROCEED | 240 |
| 10:34 p.m. | Last observation stale | HOLD | 60 |
| 10:35 p.m. | Fresh observation shows it down | ROLL BACK | 0 |

Replace `--format markdown` with `--format json` to export the decision changes and every step’s checks, decision record, and verified evidence hash manifest. The first decision has a null previous decision. Times in the export are UTC. Seconds to cutoff are negative after the deadline.

## Inputs and exit codes

The timeline is a nonempty JSON array of events, each containing `at` and a full `observations` object for that time. Event times require UTC offsets and must be in strictly increasing order. Supply the evaluator rules, planner report, and rollback rehearsal report used for the replay. Use trusted versions of the three Python scripts, which the CLI runs locally.

Exit 0 means every decision replayed and verified, including HOLD or ROLL BACK steps. Invalid inputs, subprocess errors, or a verification failure exit 2 with a message on stderr.

See the [changelog](CHANGELOG.md) and [contributing guide](CONTRIBUTING.md).
