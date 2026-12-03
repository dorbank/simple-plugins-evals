#!/usr/bin/env python3
"""Measure what a local skill or plugin adds to Claude Code or Codex."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
MARKETPLACE = "simple-evals-local"
BACKENDS = {"codex": "codex", "claude": "claude"}
CLAUDE_TOOLS = "Read,Write,Edit,Glob,Grep,Skill"
COPY_IGNORE = shutil.ignore_patterns(".git", "__pycache__", "node_modules", ".venv")
BASE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")
AUTH_ENV_KEYS = {
    "codex": ("OPENAI_API_KEY", "CODEX_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"),
}


@dataclass(frozen=True)
class Case:
    id: str
    prompt: str
    checks: list[dict]


@dataclass(frozen=True)
class Target:
    path: Path
    kind: str
    name: str


@dataclass(frozen=True)
class Suite:
    workspace: Path
    targets: dict[str, Target]
    cases: list[Case]
    runs: int
    timeout: int
    models: dict[str, str]


@dataclass(frozen=True)
class Runtime:
    backend: str
    executable: str
    model: str | None
    auth_file: Path | None


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def positive(value, label):
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def load_target(base, workspace, location, kind, backend):
    target = (base / location).resolve(strict=True)
    if not target.is_dir() or target.is_relative_to(workspace):
        raise ValueError("Keep the skill or plugin directory outside the workspace fixture")
    if kind == "plugin":
        name = read_json(target / f".{backend}-plugin" / "plugin.json")["name"]
    else:
        name = target.name
        if not (target / "SKILL.md").is_file():
            raise ValueError("The skill directory needs a SKILL.md")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Use letters, numbers, dots, underscores, or hyphens in the target name")
    return Target(target, kind, name)


def load_suite(path):
    raw = read_json(path)
    base = path.parent
    workspace = (base / raw["workspace"]).resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("workspace must be a directory")
    layers = (".agents", ".codex", ".claude", ".mcp.json", ".claude.json")
    if any((workspace / name).exists() for name in layers):
        raise ValueError("Use a clean fixture without agent settings or MCP configuration")

    specification = raw["target"]
    if set(specification) == {"skill"}:
        skill = load_target(base, workspace, specification["skill"], "skill", "codex")
        targets = dict.fromkeys(BACKENDS, skill)
    elif set(specification) == {"plugins"} and isinstance(specification["plugins"], dict):
        plugins = specification["plugins"]
        if not plugins or set(plugins) - BACKENDS.keys():
            raise ValueError("target.plugins needs a codex and/or claude path")
        targets = {
            backend: load_target(base, workspace, location, "plugin", backend)
            for backend, location in plugins.items()
        }
    else:
        raise ValueError("target must specify a shared skill or backend-specific plugins")

    cases = []
    seen = set()
    for entry in raw["cases"]:
        case_id = entry["id"]
        if not isinstance(case_id, str) or not NAME.fullmatch(case_id) or case_id in seen:
            raise ValueError(f"Invalid or duplicate case ID: {case_id}")
        seen.add(case_id)
        checks = entry["checks"]
        if not isinstance(checks, list) or not checks:
            raise ValueError(f"{case_id} needs at least one check")
        for check in checks:
            validate_check(check)
        prompt = entry["prompt"]
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"{case_id} needs a prompt")
        cases.append(Case(case_id, prompt, checks))
    if not cases:
        raise ValueError("Add at least one case to the suite")

    models = raw.get("models", {})
    if not isinstance(models, dict) or set(models) - BACKENDS.keys() or any(
        not isinstance(value, str) or not value.strip() for value in models.values()
    ):
        raise ValueError("models must map codex and/or claude to nonempty model names")
    return Suite(workspace, targets, cases, positive(raw.get("runs", 3), "runs"),
                 positive(raw.get("timeout_seconds", 120), "timeout_seconds"), models)


def validate_check(check):
    if not isinstance(check, dict) or len(check) != 1:
        raise ValueError(f"Use exactly one check type per entry: {check}")
    kind, value = next(iter(check.items()))
    if kind == "command":
        if not isinstance(value, list) or not value or not all(
            isinstance(argument, str) and argument for argument in value
        ):
            raise ValueError("command must be a nonempty argument list")
        return
    if kind == "output_contains":
        if not isinstance(value, str) or not value:
            raise ValueError("output_contains must be a nonempty string")
        return
    if kind == "json_file" and (not isinstance(value, dict) or set(value) != {"path", "equals"}):
        raise ValueError("json_file needs path and equals")
    if kind not in ("file_exists", "json_file"):
        raise ValueError(f"Unknown check: {kind}")
    file = value["path"] if kind == "json_file" else value
    if not isinstance(file, str) or not file or Path(file).is_absolute() or ".." in Path(file).parts:
        raise ValueError("Check paths must stay inside the workspace")


def run_command(args, cwd, env, stdout, stderr, timeout):
    with stdout.open("wb") as output, stderr.open("wb") as errors:
        with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=errors, start_new_session=True) as process:
            try:
                return process.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise


def copy_fixture(source, destination):
    for folder, directories, files in os.walk(source):
        directories[:] = [name for name in directories if name not in COPY_IGNORE(folder, directories)]
        for name in directories + [name for name in files if name not in COPY_IGNORE(folder, files)]:
            item = Path(folder) / name
            if item.is_symlink() or not (item.is_dir() or item.is_file()):
                raise ValueError(f"Use regular files and directories in eval inputs: {item}")
    shutil.copytree(source, destination, ignore=COPY_IGNORE)


def install_codex_plugin(target, executable, trial, env, logs, timeout):
    market = trial / "marketplace"
    manifest = market / ".agents" / "plugins" / "marketplace.json"
    manifest.parent.mkdir(parents=True)
    copy_fixture(target.path, market / "plugins" / target.name)
    write_json(manifest, {
        "name": MARKETPLACE,
        "interface": {"displayName": "Local Plugin Eval"},
        "plugins": [{
            "name": target.name,
            "source": {"source": "local", "path": f"./plugins/{target.name}"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Developer Tools",
        }],
    })
    for step, command in (
        ("marketplace", ["plugin", "marketplace", "add", str(market)]),
        ("install", ["plugin", "add", f"{target.name}@{MARKETPLACE}"]),
    ):
        if run_command([executable, *command, "--json"], trial, env,
                       logs / f"{step}.json", logs / f"{step}.stderr", timeout):
            raise ValueError(f"Plugin {step} failed. See {logs / (step + '.stderr')}")


def grade(check, index, workspace, answer, logs, env, timeout):
    kind, value = next(iter(check.items()))
    if kind == "command":
        code = run_command(value, workspace, env, logs / f"check-{index}.stdout",
                           logs / f"check-{index}.stderr", timeout)
        return {"type": kind, "passed": code == 0, "exit_code": code}
    if kind == "output_contains":
        return {"type": kind, "passed": value in answer}

    file = value["path"] if kind == "json_file" else value
    path = (workspace / file).resolve()
    passed = path.is_relative_to(workspace) and path.is_file()
    if passed and kind == "json_file":
        try:
            passed = json.dumps(read_json(path), sort_keys=True) == json.dumps(value["equals"], sort_keys=True)
        except (ValueError, OSError):
            passed = False
    return {"type": kind, "path": file, "passed": passed}


def terminal_event(trace, backend):
    last = None
    terminal_types = ("turn.completed", "turn.failed") if backend == "codex" else ("result",)
    with trace.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") in terminal_types:
                last = event
    return last


def private_open(path, flags):
    return os.open(path, flags, 0o600)


def prepare_command(runtime, target, trial, logs, timeout):
    backend = runtime.backend
    child_home = trial / "home"
    config_home = child_home / (".codex" if backend == "codex" else ".claude")
    config_home.mkdir(parents=True)
    env = {key: os.environ[key] for key in (*BASE_ENV_KEYS, *AUTH_ENV_KEYS[backend]) if key in os.environ}
    env["HOME"] = str(child_home)
    if runtime.auth_file:
        with open(config_home / "auth.json", "wb", opener=private_open) as auth:
            auth.write(runtime.auth_file.read_bytes())

    if backend == "codex":
        env["CODEX_HOME"] = str(config_home)
        command = [
            runtime.executable, "exec", "--json", "--ephemeral", "--skip-git-repo-check",
            "--disable", "remote_plugin", "--disable", "apps",
            "--sandbox", "workspace-write", "-c", 'approval_policy="never"',
            "-c", 'web_search="disabled"', "-c", "sandbox_workspace_write.network_access=false",
            "-c", 'shell_environment_policy.inherit="core"',
            "--output-last-message", str(logs / "answer.txt"),
        ]
    else:
        env["CLAUDE_CONFIG_DIR"] = str(config_home)
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        command = [
            runtime.executable, "-p", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--permission-mode", "dontAsk",
            "--tools", CLAUDE_TOOLS, "--allowedTools", CLAUDE_TOOLS,
            "--disallowedTools", "mcp__*", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--settings", '{"syncClaudeAiSkills":false,"disableBundledSkills":true}',
        ]
    if runtime.model:
        command.extend(("--model", runtime.model))
    if target:
        if target.kind == "skill":
            copy_fixture(target.path, config_home / "skills" / target.name)
        elif backend == "codex":
            install_codex_plugin(target, runtime.executable, trial, env, logs, timeout)
        else:
            plugin_dir = trial / "plugin"
            copy_fixture(target.path, plugin_dir)
            command.extend(("--plugin-dir", str(plugin_dir)))
    return command, env


def check_terminal(backend, code, terminal):
    if terminal and backend == "claude":
        if not code and terminal.get("subtype") == "success" and not terminal.get("is_error"):
            return
        detail = terminal.get("result") or ", ".join(terminal.get("errors") or []) or terminal.get("subtype")
    elif terminal and backend == "codex":
        if not code and terminal["type"] == "turn.completed":
            return
        detail = terminal.get("error", {}).get("message")
    else:
        detail = "no completed turn"
    raise ValueError(f"{BACKENDS[backend]} failed to finish (exit {code}): {detail or 'see trace.jsonl'}")


def run_trial(suite, case, attempt, arm, runtime, out):
    logs = out / runtime.backend / case.id / f"{attempt:03d}-{arm}"
    logs.mkdir(parents=True)
    result = {"backend": runtime.backend, "case": case.id, "attempt": attempt,
              "arm": arm, "artifacts": str(logs.relative_to(out))}
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="simple-evals-") as temporary:
            trial = Path(temporary).resolve()
            workspace = trial / "workspace"
            copy_fixture(suite.workspace, workspace)
            target = suite.targets[runtime.backend] if arm == "with" else None
            command, env = prepare_command(runtime, target, trial, logs, suite.timeout)
            trace = logs / "trace.jsonl"
            answer_path = logs / "answer.txt"
            code = run_command([*command, "--", case.prompt], workspace, env, trace,
                               logs / "agent.stderr", suite.timeout)
            terminal = terminal_event(trace, runtime.backend)
            check_terminal(runtime.backend, code, terminal)
            result["usage"] = terminal.get("usage")
            if runtime.backend == "claude":
                answer_path.write_text(terminal.get("result") or "", encoding="utf-8")
            answer = answer_path.read_text(encoding="utf-8") if answer_path.exists() else ""
            verifier_env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": env["HOME"]}
            grades = [
                grade(check, index, workspace, answer, logs, verifier_env, suite.timeout)
                for index, check in enumerate(case.checks, 1)
            ]
            result["checks"] = grades
            result["status"] = "pass" if all(check["passed"] for check in grades) else "fail"
    except subprocess.TimeoutExpired:
        result.update(status="error", error=f"A process exceeded {suite.timeout} seconds")
    except (OSError, ValueError) as error:
        result.update(status="error", error=str(error))
    result["seconds"] = round(time.monotonic() - started, 2)
    write_json(logs / "result.json", result)
    print(f"{runtime.backend} {case.id} [{arm} {attempt}]: {result['status']}", file=sys.stderr, flush=True)
    return result


def arm_scores(trials):
    scores = {}
    for arm in ("with", "without"):
        outcomes = [trial["status"] for trial in trials if trial["arm"] == arm]
        errors = outcomes.count("error")
        passed = outcomes.count("pass")
        scores[arm] = {
            "passed": passed, "total": len(outcomes), "errors": errors,
            "rate": passed / len(outcomes) if outcomes and not errors else None,
        }
    rates = [scores[arm]["rate"] for arm in ("with", "without")]
    scores["delta"] = None if None in rates else rates[0] - rates[1]
    return scores


def print_summary(rows, total):
    width = max(len("CASE"), *(len(case) for case in rows), len("OVERALL"))
    print(f"{'CASE':{width}}  {'WITH':>10}  {'WITHOUT':>10}  {'DELTA (pp)':>10}")
    for case, scores in [*rows.items(), ("OVERALL", total)]:
        cells = []
        for arm in ("with", "without"):
            score = scores[arm]
            cells.append(f"{score['passed']}/{score['total']}" if score["rate"] is not None else "error")
        delta = scores["delta"]
        delta_cell = "—" if delta is None else f"{delta * 100:+.1f}"
        print(f"{case:{width}}  {cells[0]:>10}  {cells[1]:>10}  {delta_cell:>10}")


def find_runtime(backend, model):
    executable = shutil.which(BACKENDS[backend])
    if not executable:
        local = Path.home() / ".local" / "bin" / BACKENDS[backend]
        if local.is_file() and os.access(local, os.X_OK):
            executable = str(local)
    if not executable:
        raise ValueError(f"Install the {BACKENDS[backend]} CLI and put it on PATH")
    auth_file = None
    if backend == "codex":
        source = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "auth.json"
        if source.is_file():
            auth_file = source
    if not auth_file and not any(os.getenv(key) for key in AUTH_ENV_KEYS[backend]):
        choices = ", ".join(AUTH_ENV_KEYS[backend])
        raise ValueError(f"No {backend} credentials found. Set {choices}" +
                         (" or sign in with file-backed Codex credentials." if backend == "codex" else "."))
    return Runtime(backend, executable, model, auth_file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path, help="JSON suite file")
    parser.add_argument("--backend", choices=(*BACKENDS, "both"), default="codex",
                        help="CLI to evaluate (default: codex)")
    parser.add_argument("--case", action="append", help="Run only this case ID. Repeat to select several.")
    parser.add_argument("--runs", type=int, help="Trials per case per arm")
    parser.add_argument("--model", help="Model for both arms of a single backend")
    parser.add_argument("--out", type=Path, help="New directory for local results")
    parser.add_argument("--min-with", type=float,
                        help="Fail if any enabled-arm pass rate falls below this fraction")
    args = parser.parse_args()

    try:
        suite = load_suite(args.suite.resolve())
        runs = suite.runs if args.runs is None else positive(args.runs, "--runs")
        if args.min_with is not None and not 0 <= args.min_with <= 1:
            raise ValueError("--min-with must be between 0 and 1")
        cases = [case for case in suite.cases if not args.case or case.id in args.case]
        if args.case and set(args.case) - {case.id for case in cases}:
            raise ValueError("Unknown --case ID")
        backends = tuple(BACKENDS) if args.backend == "both" else (args.backend,)
        if args.model and len(backends) > 1:
            raise ValueError("Use suite.models to pin a separate model for each backend")
        for backend in backends:
            if backend not in suite.targets:
                raise ValueError(f"Configure a target plugin for {backend} in the suite")
        runtimes = [find_runtime(backend, args.model or suite.models.get(backend)) for backend in backends]
        source_paths = [suite.workspace, *(target.path for target in suite.targets.values())]
        if args.out:
            out = args.out.resolve()
            if any(out.is_relative_to(source) for source in source_paths):
                raise ValueError("Keep --out outside the fixture and target directories")
            out.mkdir(parents=True, mode=0o700)
        else:
            results = Path(".eval-results").resolve()
            if any(results.is_relative_to(source) for source in source_paths):
                raise ValueError("Use --out outside the fixture and target directories")
            results.mkdir(mode=0o700, exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix="run-", dir=results))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"{error}\n")

    comparisons = {}
    for runtime in runtimes:
        trials = []
        for case in cases:
            for attempt in range(1, runs + 1):
                # Alternate the order to reduce systematic ordering effects.
                arms = ("without", "with") if attempt % 2 else ("with", "without")
                for arm in arms:
                    trials.append(run_trial(suite, case, attempt, arm, runtime, out))
        rows = {case.id: arm_scores([trial for trial in trials if trial["case"] == case.id]) for case in cases}
        total = arm_scores(trials)
        comparisons[runtime.backend] = {
            "target": suite.targets[runtime.backend].name,
            "model": runtime.model, "cases": rows, "overall": total, "trials": trials,
        }
        print(f"\n{runtime.backend.upper()}")
        print_summary(rows, total)
    write_json(out / "summary.json", {"runs_per_arm": runs, "backends": comparisons})
    print(f"\nResults: {out / 'summary.json'}")
    if any(comparison["overall"]["delta"] is None for comparison in comparisons.values()):
        return 2
    if args.min_with is not None and any(
        score["with"]["rate"] < args.min_with
        for comparison in comparisons.values() for score in comparison["cases"].values()
    ):
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
