#!/usr/bin/env python3
"""Regrade the demo's recorded agent replies, offline."""

import argparse
from pathlib import Path
import webbrowser

from simple_plugins_evals import comparison, finish_run, grade, load_suite, read_json, result_directory, write_json


DEMO = Path(__file__).resolve().parent / "demo"
EXAMPLES = {
    "routing": (DEMO / "portable.json", "Support ticket routing"),
    "pickup": (DEMO / "tools" / "suite.json", "Finding a replacement pickup"),
    "release": (DEMO / "plugins" / "suite.json", "Publishing a staged rollout"),
}


def replay(example, destination, case_id=None, min_with=None, min_delta=None, open_report=False):
    suite_path, title = EXAMPLES[example]
    suite = load_suite(suite_path)
    recording = read_json(DEMO / "recordings" / f"{example}.json")
    if set(recording["prompts"]) - {case.id for case in suite.cases}:
        raise ValueError("A recorded case is missing from the suite")
    cases = [case for case in suite.cases if case.id in recording["prompts"] and
             (case_id is None or case.id == case_id)]
    if not cases:
        raise ValueError("Choose a case included in this recording")
    for case in cases:
        if case.prompt != recording["prompts"][case.id]:
            raise ValueError(f"The prompt for {case.id} changed since recording. Run the live suite.")
        if any(next(iter(check)) not in ("output_json", "output_contains") for check in case.checks):
            raise ValueError("The replay can grade only checks on the recorded reply")
    out = result_directory(destination, [DEMO])
    comparisons = {}
    for backend, recording_run in recording["backends"].items():
        trials = []
        for case in cases:
            for arm in ("without", "with"):
                answer = recording_run["answers"][case.id][arm]
                logs = out / backend / case.id / f"001-{arm}"
                logs.mkdir(parents=True)
                (logs / "answer.txt").write_text(answer, encoding="utf-8")
                checks = [grade(check, i, suite.workspace, answer, logs, {}, suite.timeout)
                          for i, check in enumerate(case.checks, 1)]
                trial = {"backend": backend, "case": case.id, "attempt": 1, "arm": arm,
                         "artifacts": str(logs.relative_to(out)), "checks": checks,
                         "status": "pass" if all(check["passed"] for check in checks) else "fail"}
                write_json(logs / "result.json", trial)
                trials.append(trial)
        comparisons[backend] = comparison(suite.targets[backend].name, recording_run["model"], cases, trials)
    print(f"Regrading recorded responses from {recording['captured']}. No model calls.")
    result = finish_run(out, {"mode": "replay", "title": title, "runs_per_arm": 1,
                              "prompts": {case.id: case.prompt for case in cases},
                              "backends": comparisons}, min_with, min_delta)
    if open_report:
        webbrowser.open((out / "report.html").as_uri())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example", nargs="?", choices=EXAMPLES, default="routing")
    parser.add_argument("--out", type=Path, help="New results directory")
    parser.add_argument("--open", action="store_true", help="Open the comparison in your default browser")
    parser.add_argument("--case", help="Replay one recorded case")
    parser.add_argument("--min-with", type=float, help="Minimum enabled pass rate per case")
    parser.add_argument("--min-delta", type=float, help="Minimum change in pass rate per case")
    args = parser.parse_args()
    if args.min_with is not None and not 0 <= args.min_with <= 1:
        parser.error("--min-with must be between 0 and 1")
    if args.min_delta is not None and not -1 <= args.min_delta <= 1:
        parser.error("--min-delta must be between -1 and 1")
    try:
        return replay(args.example, args.out, args.case, args.min_with, args.min_delta, args.open)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
