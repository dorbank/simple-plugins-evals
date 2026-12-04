"""Render self-contained browser and CI reports from a Simple Plugins Evals summary."""

from collections import defaultdict
from fractions import Fraction
from html import escape
import json
from pathlib import Path
import re
import shlex
from xml.etree import ElementTree as ET


BACKEND_NAMES = {"codex": "Codex", "claude": "Claude Code", "agentcore": "AgentCore"}
ARMS = (("without", "Baseline"), ("with", "Enabled"))


def _name(backend):
    return BACKEND_NAMES.get(backend, backend)


def _number(value):
    return f"{value:.1f}".removesuffix(".0")


def _percent(rate):
    return _number(rate * 100) + "%"


def _delta(rate):
    if rate is None:
        return "Unavailable"
    value = _number(rate * 100)
    return ("+" if rate > 0 else "") + value + " pp"


def _plural(count, noun):
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _arm_score(score):
    if score["errors"]:
        return _plural(score["errors"], "error")
    return f'{score["passed"]}/{score["total"]}'


def check_name(rule):
    kind, value = next(iter(rule.items()))
    if kind == "output_contains":
        return f'Answer contains “{value}”'
    if kind == "file_exists":
        return f"File exists · {value}"
    if kind == "command":
        return "Exit 0 · " + shlex.join(value)
    expected = json.dumps(value["equals"], ensure_ascii=False, sort_keys=True)
    subject = "Reply JSON" if kind == "output_json" else value["path"]
    return f"{subject} equals {expected}"


def impact(row):
    if row["delta"] is None:
        return "Incomplete comparison"
    if row["delta"] > 0:
        return "Improved " + _delta(row["delta"])
    if row["delta"] < 0:
        return "Regressed " + _delta(row["delta"])
    if row["with"]["rate"] == 1:
        return "Passed both arms"
    if row["with"]["rate"] == 0:
        return "Failed both arms"
    return "Same pass rate"


def trigger_summary(trials, expected):
    counts = dict(calls=0, triggered=0, observed=0, unknown=0, tp=0, fp=0, fn=0, tn=0)
    for trial in trials:
        if trial["arm"] != "with":
            continue
        calls = trial.get("target_uses", trial.get("tool_calls"))
        if calls is None or (trial["status"] == "error" and not calls):
            counts["unknown"] += 1
            continue
        counts["observed"] += 1
        counts["calls"] += len(calls)
        counts["triggered"] += bool(calls)
        if expected is not None:
            decision = ("tp" if calls else "fn") if expected else ("fp" if calls else "tn")
            counts[decision] += 1
    return counts


def verdicts(run):
    """Summarize labeled activation decisions separately from aggregate task passes."""
    labeled = [row for row in run["cases"].values() if row.get("expect_trigger") is not None]
    total = sum(row["with"]["total"] for row in labeled)
    matches = sum(row["triggers"]["tp"] + row["triggers"]["tn"] for row in labeled)
    misses = sum(row["triggers"]["fp"] + row["triggers"]["fn"] for row in labeled)
    activation = "Activation expectations were not set."
    if total:
        activation = f"Activation matched expectations in {matches}/{total} labeled trials."
        if misses:
            activation += f" {misses} mismatched."
        if total > matches + misses:
            activation += f" {total - matches - misses} unmeasured."

    scores = run["overall"]
    base, enabled = scores["without"], scores["with"]
    if scores["delta"] is None:
        outcome = "Task pass-rate comparison is incomplete."
    elif scores["delta"] == 0:
        outcome = "Task pass rate was unchanged."
    elif scores["delta"] > 0:
        outcome = "Task pass rate increased."
    else:
        outcome = "Task pass rate decreased."
    outcome += (f' Baseline {base["passed"]}/{base["total"]} passed,'
                f' enabled {enabled["passed"]}/{enabled["total"]} passed.')
    return activation, outcome


def _trigger_note(row):
    stats = row.get("triggers", {})
    expected = row.get("expect_trigger")
    if not stats.get("observed"):
        return "Target use unmeasured"
    count = stats["calls"]
    note = f'{_plural(count, "use")} · triggered in {stats["triggered"]}/{stats["observed"]} observed trials'
    if expected is not None:
        note += " · " + ("call expected" if expected else "skip expected")
    if stats["unknown"]:
        note += f' · {stats["unknown"]} unmeasured'
    return note


def _trigger_table(summary):
    rows = []
    if not any(run.get("triggers", {}).get("observed") or any(
        row.get("expect_trigger") is not None for row in run["cases"].values()
    ) for run in summary["backends"].values()):
        return rows
    for backend, run in summary["backends"].items():
        stats = run.get("triggers") or trigger_summary(run["trials"], None)
        positive = stats["tp"] + stats["fn"]
        negative = stats["fp"] + stats["tn"]
        rows.append([_name(backend), str(stats["calls"]) if stats["observed"] else "—",
                     f'{stats["triggered"]}/{stats["observed"]}' if stats["observed"] else "—",
                     str(stats["tp"]) if positive else "—", str(stats["fp"]) if negative else "—",
                     str(stats["fn"]) if positive else "—", str(stats["tn"]) if negative else "—",
                     str(stats["unknown"])])
    return rows


TRIGGER_HEADERS = ["Backend", "Observed uses", "Trials triggered", "Expected uses (TP)", "Unneeded uses (FP)",
                   "Missed uses (FN)", "Correct skips (TN)", "Unmeasured trials"]
TRIGGER_NOTE = ("Enabled trials only. One or more observed uses of the target count as one triggered trial. "
                "Counts include confirmed uses. Additional uses can be unobserved. Each labeled trial expects a call or a skip. A dash means there were no observed trials for that count.")


def check_score(row, arm, grade):
    graded = grade["graded"]
    total = row[arm]["total"]
    text = f'{grade["passed"]}/{graded} passed' if graded else "Ungraded"
    if graded and graded < total:
        text += f" · {total - graded} ungraded"
    return text


def missed_gates(scores, min_with, min_delta, require_trigger_match=False):
    if scores["delta"] is None:
        return []
    missed = []
    if require_trigger_match and scores.get("expect_trigger") is not None:
        stats = scores["triggers"]
        if stats["fp"] or stats["fn"]:
            missed.append(f'Target use missed the expectation · {stats["fp"]} false positives, {stats["fn"]} false negatives')
    # Counts keep an exact boundary such as 7/10 - 6/10 = 0.1 from rounding down.
    enabled = Fraction(scores["with"]["passed"], scores["with"]["total"])
    baseline = Fraction(scores["without"]["passed"], scores["without"]["total"])
    if min_with is not None and enabled < Fraction(str(min_with)):
        missed.append(f'Enabled {_percent(scores["with"]["rate"])} below {_percent(min_with)}')
    if min_delta is not None and enabled - baseline < Fraction(str(min_delta)):
        missed.append(f'Change {_delta(scores["delta"])} below {_delta(min_delta)}')
    return missed


def _incomplete(row, require_trigger_match):
    return row["delta"] is None or (require_trigger_match and row.get("expect_trigger") is not None
                                    and row["triggers"]["unknown"] > 0)


def gate_exit_code(summary, min_with=None, min_delta=None, require_trigger_match=False):
    """Return 2 for an incomplete comparison, 1 for a gate miss, or 0."""
    scores = [scores for run in summary["backends"].values() for scores in run["cases"].values()]
    if any(_incomplete(row, require_trigger_match) for row in scores):
        return 2
    return int(any(missed_gates(row, min_with, min_delta, require_trigger_match) for row in scores))


def _gate_text(summary, min_with, min_delta, require_trigger_match):
    status = gate_exit_code(summary, min_with, min_delta, require_trigger_match)
    if status == 2:
        if any(row["delta"] is None for run in summary["backends"].values() for row in run["cases"].values()):
            return "Run error", "A task comparison was incomplete."
        return "Activation gate incomplete", "At least one required activation decision was unmeasured."
    thresholds = []
    if min_with is not None:
        thresholds.append(f"enabled pass rate ≥ {_percent(min_with)}")
    if min_delta is not None:
        thresholds.append(f"change ≥ {_delta(min_delta)}")
    if require_trigger_match:
        thresholds.append("observed target use matching every labeled enabled trial")
    if not thresholds:
        return None, None
    rule = "Each case requires " + " and ".join(thresholds) + "."
    gate = "Activation gate" if require_trigger_match and min_with is None and min_delta is None else "Gate"
    return gate + (" failed" if status == 1 else " passed"), rule


def _provenance(summary):
    mode = summary.get("mode", "live")
    if mode == "replay":
        return "Recorded replay", "Recorded trials regraded locally"
    if mode in ("demo", "simulated"):
        return "Simulated run", "Illustrative outcomes from a simulation"
    codex_trials = summary["backends"].get("codex", {}).get("trials", [])
    if any(trial.get("skill_reader") for trial in codex_trials):
        return "Live run", "Fresh agent responses. Both Codex arms had the read-only skill file tool"
    return "Live run", "Fresh agent responses"


def _title(summary):
    if summary.get("title"):
        return summary["title"]
    targets = {run["target"] for run in summary["backends"].values()}
    if len(targets) == 1:
        title = next(iter(targets)).replace("-", " ").replace("_", " ")
        return title[:1].upper() + title[1:]
    return "Capability comparison"


def _cases(summary):
    runs = summary["backends"].values()
    cases = dict.fromkeys(case for run in runs for case in run["cases"])

    def priority(case):
        rows = [run["cases"][case] for run in runs if case in run["cases"]]
        if any(row["delta"] is None for row in rows):
            return 0
        if any(row["delta"] < 0 or row.get("triggers", {}).get("fp") or row.get("triggers", {}).get("fn") for row in rows):
            return 1
        return 2

    return sorted(cases, key=priority)


def _sample_note(summary):
    runs = summary["runs_per_arm"]
    if runs == 1:
        return "One trial per case and arm. Repeat the live suite to measure run-to-run variation."
    return f"Each case has {runs} trials per arm. Differences describe this sample of tasks and responses."


def _md(value):
    # Escape raw HTML and Markdown punctuation in values printed in GitHub tables.
    return re.sub(r"([\\`*_{}\[\]()|~!])", r"\\\1", escape(str(value)).replace("\n", " "))


def _markdown(summary, min_with, min_delta, require_trigger_match):
    mode, source = _provenance(summary)
    lines = [f"# {_md(_title(summary))}", "", f"**{mode}** · {source}. {_sample_note(summary)}", ""]
    gate, note = _gate_text(summary, min_with, min_delta, require_trigger_match)
    for backend, run in summary["backends"].items():
        activation, outcome = verdicts(run)
        lines.extend([f"### {_md(_name(backend))}", "", activation, "", outcome, ""])
    if gate:
        lines.extend([f"**{gate}** · {note}", ""])
    lines.extend(["| Backend | Baseline passes | Enabled passes | Change |",
                  "| --- | ---: | ---: | ---: |"])
    for backend, run in summary["backends"].items():
        row = run["overall"]
        lines.append(f'| {_md(_name(backend))} | {_arm_score(row["without"])} | '
                     f'{_arm_score(row["with"])} | {_delta(row["delta"])} |')
    rows = _trigger_table(summary)
    lines.extend(["", "### Target use", ""])
    if rows:
        lines.extend([TRIGGER_NOTE, "", "| " + " | ".join(TRIGGER_HEADERS) + " |",
                      "|" + " --- |" * len(TRIGGER_HEADERS)])
        lines.extend("| " + " | ".join(_md(cell) for cell in row) + " |" for row in rows)
    else:
        lines.append("Target use was not measured in this run.")
    lines.extend(["", "### Case results", "", "| Case | Backend | Task impact | Target use |",
                  "| --- | --- | --- | --- |"])
    for backend, run in summary["backends"].items():
        for case, row in run["cases"].items():
            verdict = " · ".join([impact(row), *missed_gates(row, min_with, min_delta, require_trigger_match)])
            lines.append(f'| {_md(case)} | {_md(_name(backend))} | {_md(verdict)} | {_trigger_note(row)} |')
    lines.extend(["", "### Acceptance checks", "", "| Case | Backend | Test | Baseline | Enabled |",
                  "| --- | --- | --- | --- | --- |"])
    for backend, run in summary["backends"].items():
        for case, row in run["cases"].items():
            for check in row.get("checks", []):
                lines.append(f'| {_md(case)} | {_md(_name(backend))} | {_md(check_name(check["rule"]))} | '
                             f'{check_score(row, "without", check["without"])} | {check_score(row, "with", check["with"])} |')
    notes = [(case, row["grading_note"]) for run in summary["backends"].values()
             for case, row in run["cases"].items() if row.get("grading_note")]
    if notes:
        lines.extend(["", "### Grading notes", ""])
        for case, note in dict.fromkeys(notes):
            lines.append(f"- **{_md(case)}** · {_md(note)}")
    return "\n".join(lines) + "\n"


def _junit(summary, min_with, min_delta, require_trigger_match):
    root = ET.Element("testsuites", name="Simple Plugins Evals")
    totals = dict(tests=0, failures=0, errors=0)
    for backend, run in summary["backends"].items():
        suite = ET.SubElement(root, "testsuite", name=_name(backend))
        counts = dict(tests=len(run["cases"]), failures=0, errors=0)
        for name, scores in run["cases"].items():
            trials = [trial for trial in run["trials"] if trial["case"] == name]
            case = ET.SubElement(suite, "testcase", classname=backend, name=name,
                                 time=f'{sum(trial.get("seconds", 0) for trial in trials):.2f}')
            if _incomplete(scores, require_trigger_match):
                errors = [trial.get("error", "Runtime error") for trial in trials if trial["status"] == "error"]
                ET.SubElement(case, "error", message="Incomplete comparison").text = "\n".join(errors) or "Missing target call evidence"
                counts["errors"] += 1
            else:
                misses = missed_gates(scores, min_with, min_delta, require_trigger_match)
                if misses:
                    ET.SubElement(case, "failure", message="Acceptance threshold missed").text = "\n".join(misses)
                    counts["failures"] += 1
            ET.SubElement(case, "system-out").text = (
                f'Baseline {_arm_score(scores["without"])}. Enabled {_arm_score(scores["with"])}. '
                f'Change {_delta(scores["delta"])}.'
            )
        for key, count in counts.items():
            suite.set(key, str(count))
            totals[key] += count
    for key, count in totals.items():
        root.set(key, str(count))
    ET.indent(root, space="  ")
    # Tool error messages can include control characters that XML 1.0 forbids.
    xml = ET.tostring(root, encoding="unicode")
    return re.sub(r"[^\x09\x0a\x0d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "�", xml) + "\n"


STYLE = """
:root {
  --ink: #152a2a; --muted: #526361; --paper: #faf9f5; --line: #d4dcd5;
  --panel: #143735; --mint: #adf0ca; --baseline: #b1c3d2; --green: #135f45;
  --mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Consolas, monospace;
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  color: var(--ink); background: var(--paper);
}
* { box-sizing: border-box }
body { margin: 0; line-height: 1.5 }
.shell { max-width: 1112px; margin: auto; padding: 0 36px }
.mast { display: flex; justify-content: space-between; align-items: center; min-height: 67px; gap: 10px; border-bottom: 1px solid var(--line) }
.brand { font-size: 17px; font-weight: 720; letter-spacing: -.045em; display: flex; align-items: center; gap: 10px }
.mark { display: inline-flex; align-items: end; gap: 3px; height: 20px }
.mark i { display: block; background: var(--green); width: 5px; height: 55%; transform: skew(-14deg) }
.mark i+i { height: 100% }
.pill { font: 600 11px/1.5 var(--mono); color: var(--green); border: 1px solid #94baa8; background: #e9f5eb; padding: 4px 10px; border-radius: 100px }
header { padding: 38px 0 26px }
h1, h2, h3, p { margin: 0 }
.kicker { text-transform: uppercase; font: 620 11px/1.5 var(--mono); letter-spacing: .12em; color: var(--green) }
h1 { font-size: clamp(40px, 5.8vw, 70px); line-height: 1.04; letter-spacing: -.064em; font-weight: 650; margin: 7px 0 13px; overflow-wrap: anywhere }
.meta, .note { color: var(--muted); font-size: 14px }
.meta { display: flex; gap: 7px 15px; flex-wrap: wrap }
.meta span+span { border-left: 1px solid #a4b1aa; padding-left: 15px }
.overview { color: #fff; border-radius: 17px; background: var(--panel); padding: 23px 29px 6px }
.overview h2 { font-size: 20px; letter-spacing: -.035em; font-weight: 600 }
.lane { display: grid; grid-template-columns: minmax(130px, 1.05fr) minmax(200px, 2.45fr) minmax(105px, 1fr); align-items: center; gap: 25px; padding: 20px 0 24px }
.lane+.lane { border-top: 1px solid #41615e }
.runtime { font-size: 19px; font-weight: 640; letter-spacing: -.03em }
.model { font: 11px/1.5 var(--mono); color: #bfcecc; overflow-wrap: anywhere; margin: 3px 0 0 }
.bar-row { display: grid; grid-template-columns: 64px 1fr 50px; align-items: center; gap: 9px; margin: 3px 0; font-size: 13px }
.bar-row strong { text-align: right; font: 600 12px var(--mono) }
.track { height: 9px; background: #365552; border-radius: 3px; overflow: hidden }
.fill { display: block; height: 100%; border-radius: 2px; background: var(--baseline) }
.fill.with { background: var(--mint) }
.lift { text-align: right; line-height: 1.1 }
.lift strong { display: block; color: var(--mint); font-size: clamp(27px, 3.2vw, 42px); letter-spacing: -.065em; font-weight: 600; white-space: nowrap }
.lift small { font-size: .5em; letter-spacing: -.04em }
.lift span { font-size: 11px; color: #c0d0cd }
.lift .negative { color: #ffc5a9 }
.lift .neutral { color: #dde4e0 }
.lift .unknown { font-size: 21px; color: #ffe4ad }
.gate { display: flex; align-items: baseline; gap: 10px; padding: 13px 0; font-size: 13px; color: var(--muted) }
.gate strong { color: var(--ink) }
.section-head { margin: 30px 0 12px; display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap }
.section-head h2 { font-size: 25px; letter-spacing: -.045em; font-weight: 620 }
.matrix { border-bottom: 1px solid var(--line) }
.matrix-header, .case-head { display: grid; grid-template-columns: minmax(170px, 1.5fr) repeat(var(--backends), minmax(95px, 1fr)); align-items: center; gap: 12px }
.matrix-header { color: var(--muted); padding: 6px 14px 9px; font-size: 12px; font-weight: 650 }
.case { border-top: 1px solid var(--line) }
.case-head { cursor: pointer; list-style: none; padding: 14px; font-size: 14px; border-radius: 3px }
.case-head::-webkit-details-marker { display: none }
.case-head:hover, .case[open]>.case-head { background: #eaf0e9 }
.case-head:focus-visible { outline: 2px solid var(--green); outline-offset: -2px }
.case-name { font-weight: 640; overflow-wrap: anywhere; display: flex; align-items: baseline; gap: 12px }
.chevron { display: inline-block; flex: 0 0 auto; width: 7px; height: 7px; border: solid var(--green); border-width: 0 1.5px 1.5px 0; transform: rotate(-45deg); position: relative; top: -1px }
.case[open]>.case-head .chevron { transform: rotate(45deg); top: -3px }
.score { font-size: 14px; overflow-wrap: anywhere }
.score strong { display: block }
.improved { color: var(--green) }
.regressed { color: #983b21 }
.score small, .criterion { display: block; color: var(--muted); font-size: 12px; font-weight: 400; line-height: 1.5 }
.criterion { margin-top: 3px }
.table-scroll { overflow-x: auto }
table { width: 100%; border-collapse: collapse; font-size: 13px }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line) }
th { color: var(--muted); font-size: 12px; vertical-align: bottom }
.trace-table td:not(:first-child) { font-family: var(--mono) }
.trace-table { min-width: 655px }
.section-note { color: var(--muted); font-size: 13px; margin: 5px 0 9px }
.checks-table td:first-child { overflow-wrap: anywhere }
.mobile-name { display: none }
.evidence { padding: 5px 14px 16px; border-left: 2px solid #a1bbaa; margin: 12px 14px }
.prompt { font-size: 14px; color: var(--ink); max-width: 80ch; padding-bottom: 6px; overflow-wrap: anywhere }
.prompt strong { display: block; margin-bottom: 3px }
.pair-key { margin: 9px 0 6px; font-size: 13px; font-weight: 620 }
.pair { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 9px }
.trial { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; overflow-wrap: anywhere; font-size: 13px }
.trial-head { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; align-items: center }
.status { font: 600 11px/1.6 var(--mono); color: var(--green) }
.status.fail, .status.error { color: #9a3c24 }
.checks { list-style: none; padding: 0; margin: 9px 0 0; font: 12px/1.6 var(--mono); color: var(--muted) }
.checks span { color: var(--ink) }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.55 var(--mono); padding: 9px 11px; border-radius: 5px; background: #f3f5f1; color: #2e4240; margin: 8px 0 0 }
footer { padding: 18px 0 40px; font-size: 13px; color: var(--muted) }
@media (max-width: 720px) {
  .shell { padding: 0 18px } .mast { min-height: 55px } header { padding: 24px 0 18px }
  .overview { padding: 15px 17px 0 } .lane { grid-template-columns: 1fr auto; gap: 10px 15px; padding: 13px 0 18px }
  .bars { grid-row: 2; grid-column: 1/-1 } .lift { grid-column: 2; grid-row: 1 } .lift strong { font-size: 27px }
  .matrix-header { display: none } .case-head { grid-template-columns: repeat(var(--backends), minmax(0,1fr)); gap: 7px }
  .case-name { grid-column: 1/-1 } .score { font-size: 12px }
  .mobile-name { display: block; font: 11px/1.7 var(--mono); color: var(--muted) } .evidence { margin: 7px 0 }
  .gate { flex-wrap: wrap; gap: 1px 8px } .pair { grid-template-columns: 1fr }
}
@media print { body { background: white } .shell { max-width: none } .lane, .case { break-inside: avoid } }
"""


def _bar(arm, label, score):
    rate = score["rate"]
    width = 0 if rate is None else rate * 100
    text = "Error" if rate is None else _percent(rate)
    return (f'<div class="bar-row"><span>{label}</span><div class="track" aria-hidden="true">'
            f'<i class="fill {arm}" style="width:{width:.3f}%"></i></div><strong>{text}</strong></div>')


def _lane(backend, run, show_target):
    scores = run["overall"]
    bars = "".join(_bar(arm, label, scores[arm]) for arm, label in ARMS)
    delta = scores["delta"]
    if delta is None:
        lift = '<strong class="unknown">Unavailable</strong>'
    else:
        tone = "positive" if delta > 0 else ("negative" if delta < 0 else "neutral")
        lift = f'<strong class="{tone}">{_delta(delta).removesuffix(" pp")} <small>pp</small></strong>'
    model = escape(run["model"] or "Backend default")
    if show_target:
        model += " · " + escape(run["target"])
    return (f'<article class="lane"><div><h3 class="runtime">{escape(_name(backend))}</h3>'
            f'<p class="model">{model}</p></div><div class="bars">{bars}</div>'
            f'<div class="lift">{lift}<span>Percentage points</span></div></article>')


def _answer_excerpt(out, trial):
    if not trial.get("artifacts"):
        return ""
    try:
        path = (out / trial["artifacts"] / "answer.txt").resolve()
        if not path.is_relative_to(out) or not path.is_file():
            return ""
        with path.open(encoding="utf-8", errors="replace") as answer:
            excerpt = answer.read(601)
    except (OSError, RuntimeError):
        return ""
    return excerpt[:600].rstrip() + ("…" if len(excerpt) > 600 else "")


def _check_detail(grade):
    lines = [escape(grade["reason"])] if grade.get("reason") else []
    for field in ("expected", "actual"):
        if field in grade:
            value = json.dumps(grade[field], ensure_ascii=False, sort_keys=True)
            value = value[:400] + ("…" if len(value) > 400 else "")
            lines.append(f"{field.capitalize()}  {escape(value)}")
    return "<pre>" + "\n".join(lines) + "</pre>" if lines else ""


def _trial_card(out, label, trial):
    status = trial["status"]
    status_name = {"pass": "Passed", "fail": "Failed", "error": "Error"}[status]
    head = (f'<div class="trial-head"><strong>{label}</strong>'
            f'<span class="status {status}">{status_name}</span></div>')
    checks = []
    for grade in trial.get("checks", []):
        text = escape(grade["type"])
        if grade.get("path"):
            text += " · " + escape(grade["path"])
        if "exit_code" in grade:
            text += f' · exit {grade["exit_code"]}'
        outcome = "Pass" if grade["passed"] else "Fail"
        detail = _check_detail(grade)
        checks.append(f'<li><span>{outcome}</span> · {text}{detail}</li>')
    checklist = '<ul class="checks">' + "".join(checks) + "</ul>" if checks else ""
    calls = trial.get("target_uses", trial.get("tool_calls"))
    if calls or (calls is not None and status != "error"):
        observed = ", ".join(escape(name) for name in calls) if calls else "None"
        checklist += f'<p class="section-note">Observed target uses · {observed}</p>'
    excerpt = trial.get("error") if status == "error" else _answer_excerpt(out, trial)
    evidence = f"<pre>{escape(excerpt)}</pre>" if excerpt else ""
    return f'<div class="trial">{head}{checklist}{evidence}</div>'


def _case_rows(out, summary, case_names, min_with, min_delta, require_trigger_match):
    evidence = defaultdict(dict)
    for backend, run in summary["backends"].items():
        for trial in run["trials"]:
            key = (backend, trial["case"])
            evidence[key].setdefault(trial["attempt"], {})[trial["arm"]] = trial
    rows = []
    for case in case_names:
        scores = []
        pairs = []
        rules = []
        for backend, run in summary["backends"].items():
            row = run["cases"].get(case)
            runtime = escape(_name(backend))
            cell = "—"
            if row:
                rules = [check_name(check["rule"]) for check in row.get("checks", [])]
                delta = row["delta"] or 0
                tone = "improved" if delta > 0 else "regressed" if delta < 0 else ""
                cell = (f'<strong class="{tone}">{impact(row)}</strong><small>Baseline {_arm_score(row["without"])}'
                        f' · Enabled {_arm_score(row["with"])}</small>')
                if row.get("expect_trigger") is not None:
                    cell += f'<small>{escape(_trigger_note(row))}</small>'
                for miss in missed_gates(row, min_with, min_delta, require_trigger_match):
                    cell += f'<small class="regressed">{escape(miss)}</small>'
            scores.append(f'<span class="score"><span class="mobile-name">{runtime}</span>{cell}</span>')
            if row:
                pairs.append(f'<h3 class="pair-key">{runtime} · Acceptance checks</h3>')
                checks = [[check_name(check["rule"]), check_score(row, "without", check["without"]),
                           check_score(row, "with", check["with"])] for check in row.get("checks", [])]
                if row.get("grading_note"):
                    pairs.append(f'<p class="section-note">Grading note · {escape(row["grading_note"])}</p>')
                if checks:
                    pairs.append(_html_table(["Test", "Baseline", "Enabled"], checks, "checks-table"))
                pairs.append(f'<p class="section-note">{escape(_trigger_note(row))}</p>')
            for number, attempts in sorted(evidence[(backend, case)].items()):
                cards = "".join(_trial_card(out, label, attempts[arm]) for arm, label in ARMS if arm in attempts)
                pairs.append(f'<h3 class="pair-key">{runtime} · Trial {number}</h3><div class="pair">{cards}</div>')
        prompt = summary.get("prompts", {}).get(case)
        question = f'<p class="prompt"><strong>Task</strong>{escape(prompt)}</p>' if prompt else ""
        expanded = " open" if len(case_names) == 1 else ""
        criteria = "".join(f'<small class="criterion">{escape(rule)}</small>' for rule in rules)
        rows.append(f'<details class="case"{expanded}><summary class="case-head"><span class="case-name">'
                    f'<i class="chevron" aria-hidden="true"></i><span>{escape(case)}{criteria}</span></span>{"".join(scores)}</summary>'
                    f'<div class="evidence">{question}{"".join(pairs)}</div></details>')
    return "".join(rows)


def _html_table(headers, rows, css):
    columns = "".join(f'<th scope="col">{escape(cell)}</th>' for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return (f'<div class="table-scroll"><table class="{css}"><thead><tr>{columns}</tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def _html(out, summary, min_with, min_delta, require_trigger_match):
    backends = summary["backends"]
    show_target = len({run["target"] for run in backends.values()}) > 1
    lanes = "".join(_lane(backend, run, show_target) for backend, run in backends.items())
    headings = "".join(f"<span>{escape(_name(backend))}</span>" for backend in backends)
    case_names = _cases(summary)
    rows = _case_rows(out, summary, case_names, min_with, min_delta, require_trigger_match)
    gate, gate_note = _gate_text(summary, min_with, min_delta, require_trigger_match)
    gate_html = f'<div class="gate"><strong>{gate}</strong><span>{gate_note}</span></div>' if gate else ""
    findings = []
    for backend, run in backends.items():
        activation, outcome = verdicts(run)
        findings.append(f"<h2>{escape(_name(backend))}</h2><p>{escape(activation)}</p><p>{escape(outcome)}</p>")
    title = escape(_title(summary))
    mode, source = _provenance(summary)
    trigger_rows = _trigger_table(summary)
    triggers = (f'<p class="section-note">{TRIGGER_NOTE}</p>{_html_table(TRIGGER_HEADERS, trigger_rows, "trace-table")}'
                if trigger_rows else '<p class="section-note">Target use was not measured in this run.</p>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Simple Plugins Evals</title><style>{STYLE}</style></head>
<body><div class="shell"><div class="mast"><span class="brand"><span class="mark" aria-hidden="true"><i></i><i></i></span>Simple Plugins Evals</span><span class="pill">{mode}</span></div>
<main><header><p class="kicker">Capability comparison</p><h1>{title}</h1>
<p class="meta"><span>{source}</span><span>{_plural(len(case_names), "case")}</span><span>{_plural(summary["runs_per_arm"], "trial")} per case and arm</span></p>{"".join(findings)}</header>
<section class="overview" aria-labelledby="overall"><h2 id="overall">Trials passing every acceptance check</h2>{lanes}</section>
<p class="section-note">Baseline runs have the target disabled. Enabled runs have it available. Change is measured in percentage points.</p>{gate_html}
<section aria-labelledby="triggers"><div class="section-head"><h2 id="triggers">Target use</h2></div>{triggers}</section>
<section aria-labelledby="cases"><div class="section-head"><h2 id="cases">Case results</h2><p class="note">Expand a case for each check, target use and reply.</p></div>
<div class="matrix" style="--backends:{len(backends)}"><div class="matrix-header"><span>Case and acceptance checks</span>{headings}</div>{rows}</div></section>
</main><footer>{_sample_note(summary)}</footer></div></body></html>
"""


def write_reports(out: Path, summary: dict, min_with=None, min_delta=None, require_trigger_match=False):
    """Write HTML, GitHub-flavored Markdown and JUnit alongside the JSON summary."""
    out = out.resolve()
    (out / "report.html").write_text(_html(out, summary, min_with, min_delta, require_trigger_match), encoding="utf-8")
    (out / "summary.md").write_text(_markdown(summary, min_with, min_delta, require_trigger_match), encoding="utf-8")
    (out / "junit.xml").write_text(_junit(summary, min_with, min_delta, require_trigger_match), encoding="utf-8")
