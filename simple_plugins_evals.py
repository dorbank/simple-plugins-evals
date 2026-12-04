#!/usr/bin/env python3
"""Compare agent outcomes with a skill, plugin, or tool enabled and disabled."""

import argparse
from collections import Counter
from contextlib import contextmanager
import errno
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
import eval_skill_reader
import simple_plugins_evals_agentcore as agentcore
from trigger_evidence import local_skill_uses, managed_uses, plugin_skills
from eval_reports import check_name, check_score, gate_exit_code, impact, missed_gates, trigger_summary, verdicts, write_reports


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
MARKETPLACE = "simple-plugins-evals-local"
BACKENDS = {"codex": "codex", "claude": "claude"}
ALL_BACKENDS = (*BACKENDS, "agentcore")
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
    expect_trigger: bool | None = None
    grading_note: str | None = None


@dataclass(frozen=True)
class Target:
    path: Path | None
    kind: str
    name: str
    argv: tuple[str, ...] = ()
    managed_skill: str | None = None
    managed_path: str | None = None


@dataclass(frozen=True)
class Suite:
    workspace: Path
    targets: dict[str, Target]
    cases: list[Case]
    runs: int
    timeout: int
    models: dict[str, str]
    agentcore: dict | None = None


@dataclass(frozen=True)
class Runtime:
    backend: str
    executable: str
    model: str | None
    auth_file: Path | None
    native_claude: bool = False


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
    if not target.is_dir() or target.is_relative_to(workspace) or workspace.is_relative_to(target):
        raise ValueError("Keep the target and workspace in separate directories")
    if kind == "tool":
        manifest = read_json(target / "tool.json")
        if not isinstance(manifest, dict) or set(manifest) - {"name", "command", "args"}:
            raise ValueError("tool.json accepts name, command and args")
        name, command, args = manifest.get("name"), manifest.get("command"), manifest.get("args", [])
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", name):
            raise ValueError("Use letters, numbers and hyphens in the MCP server name")
        if not isinstance(command, str) or not command or not isinstance(args, list) or not all(
            isinstance(arg, str) for arg in args
        ):
            raise ValueError("tool.json needs a command string and an optional list of string args")
        return Target(target, kind, name, (command, *args))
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
    elif set(specification) == {"tool"}:
        tool = load_target(base, workspace, specification["tool"], "tool", None)
        targets = dict.fromkeys(BACKENDS, tool)
    elif set(specification) == {"plugins"} and isinstance(specification["plugins"], dict):
        plugins = specification["plugins"]
        if not plugins or set(plugins) - BACKENDS.keys():
            raise ValueError("target.plugins needs a codex and/or claude path")
        targets = {
            backend: load_target(base, workspace, location, "plugin", backend)
            for backend, location in plugins.items()
        }
    else:
        raise ValueError("target must specify a skill, a tool, or backend-specific plugins")

    managed = raw.get("agentcore")
    if "agentcore" in raw:
        local = next(iter(targets.values()))
        if not isinstance(managed, dict):
            raise ValueError("agentcore must specify a remote source")
        skill_name = managed.get("skill_name", local.name if local.kind == "skill" else None)
        skill_path = managed.get("skill_path")
        if "skill_name" in managed and (local.kind == "tool" or not isinstance(skill_name, str) or not NAME.fullmatch(skill_name)):
            raise ValueError("agentcore.skill_name must name the published skill")
        if "skill_path" in managed and (not skill_name or not isinstance(skill_path, str) or not Path(skill_path).is_absolute()
                                        or Path(skill_path).name != "SKILL.md"):
            raise ValueError("agentcore.skill_path needs the absolute SKILL.md path and a named skill")
        managed = {key: value for key, value in managed.items() if key not in ("skill_name", "skill_path")}
        if local.kind == "plugin":
            # The Harness consumes a published skill from the plugin.
            agentcore.validate_source(managed, "skill")
            targets["agentcore"] = Target(None, "skill", f"{local.name} (published plugin skill)",
                                          managed_skill=skill_name, managed_path=skill_path)
        else:
            agentcore.validate_source(managed, local.kind)
            targets["agentcore"] = Target(local.path, local.kind, local.name, local.argv, skill_name, skill_path)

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
        if "expect_trigger" in entry and type(entry["expect_trigger"]) is not bool:
            raise ValueError(f"{case_id}.expect_trigger must be true or false")
        note = entry.get("grading_note")
        if note is not None and (not isinstance(note, str) or not note.strip()):
            raise ValueError(f"{case_id}.grading_note must be nonempty text")
        cases.append(Case(case_id, prompt, checks, entry.get("expect_trigger"), note))
    if not cases:
        raise ValueError("Add at least one case to the suite")

    models = raw.get("models", {})
    if not isinstance(models, dict) or set(models) - set(ALL_BACKENDS) or any(
        not isinstance(value, str) or not value.strip() for value in models.values()
    ):
        raise ValueError("models must map supported backends to nonempty model names")
    return Suite(workspace, targets, cases, positive(raw.get("runs", 3), "runs"),
                 positive(raw.get("timeout_seconds", 120), "timeout_seconds"), models, managed)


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
    if kind == "output_json":
        if not isinstance(value, dict) or set(value) != {"equals"}:
            raise ValueError("output_json needs equals")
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


def validate_files(source):
    for folder, directories, files in os.walk(source):
        directories[:] = [name for name in directories if name not in COPY_IGNORE(folder, directories)]
        for name in directories + [name for name in files if name not in COPY_IGNORE(folder, files)]:
            item = Path(folder) / name
            if item.is_symlink() or not (item.is_dir() or item.is_file()):
                raise ValueError(f"Use regular files and directories in eval inputs: {item}")


def copy_fixture(source, destination):
    validate_files(source)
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
        return {"type": kind, "passed": value in answer, "expected": value}
    if kind == "output_json":
        try:
            actual = json.loads(answer)
        except json.JSONDecodeError as exc:
            return {"type": kind, "passed": False, "expected": value["equals"],
                    "reason": f"Invalid JSON at line {exc.lineno}, column {exc.colno} · {exc.msg}"}
        except ValueError:
            return {"type": kind, "passed": False, "expected": value["equals"], "reason": "Invalid JSON value"}
        passed = json.dumps(actual, sort_keys=True) == json.dumps(value["equals"], sort_keys=True)
        result = {"type": kind, "passed": passed, "expected": value["equals"]}
        if not passed:
            result["actual"] = actual
        return result

    file = value["path"] if kind == "json_file" else value
    path = (workspace / file).resolve()
    passed = path.is_relative_to(workspace) and path.is_file()
    if passed and kind == "json_file":
        try:
            passed = json.dumps(read_json(path), sort_keys=True) == json.dumps(value["equals"], sort_keys=True)
        except (ValueError, OSError):
            passed = False
    return {"type": kind, "path": file, "passed": passed}


def terminal_event(trace, backend, required_server=None):
    last = None
    server_status = "absent"
    terminal_types = ("turn.completed", "turn.failed") if backend == "codex" else ("result",)
    with trace.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if required_server and event.get("type") == "system" and event.get("subtype") == "init":
                for server in event.get("mcp_servers", []):
                    if server.get("name") == required_server:
                        server_status = server.get("status", "unknown")
            if event.get("type") in terminal_types:
                last = event
    if required_server and server_status != "connected":
        raise ValueError(f"MCP server {required_server} reported {server_status} at startup")
    return last


def observed_tool_calls(trace, backend, server):
    """Read distinct MCP requests to this server from a completed local CLI trace."""
    calls = {}
    complete = False
    prefix = f"mcp__{server}__"
    with trace.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                return None
            if not isinstance(event, dict):
                return None
            kind = event.get("type")
            if backend == "codex":
                if kind in ("item.started", "item.completed"):
                    item = event.get("item")
                    if not isinstance(item, dict):
                        return None
                    if item.get("type") != "mcp_tool_call":
                        continue
                    if not isinstance(item.get("server"), str):
                        return None
                    if item["server"] != server:
                        continue
                    if not isinstance(item.get("id"), str) or not isinstance(item.get("tool"), str):
                        return None
                    calls[item["id"]] = item["tool"]
                if kind in ("turn.completed", "turn.failed"):
                    complete = kind == "turn.completed"
            elif backend == "claude":
                if kind == "assistant":
                    message = event.get("message")
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, list):
                        return None
                    for block in content:
                        if not isinstance(block, dict):
                            return None
                        if block.get("type") == "tool_use":
                            name = block.get("name")
                            if not isinstance(name, str) or not isinstance(block.get("id"), str):
                                return None
                            if name.startswith(prefix):
                                calls[block["id"]] = name[len(prefix):]
                if kind == "result":
                    complete = event.get("subtype") == "success" and not event.get("is_error")
    return list(calls.values()) if complete else None


def private_open(path, flags):
    return os.open(path, flags, 0o600)


def tool_command(target, folder):
    argv = []
    for argument in target.argv:
        if argument.startswith("./"):
            file = (folder / argument).resolve(strict=True)
            if not file.is_relative_to(folder):
                raise ValueError(f"Tool path leaves its directory: {argument}")
            argument = str(file)
        argv.append(argument)
    return {"command": argv[0], "args": argv[1:]}


def prepare_tool(target, trial):
    folder = (trial / "tool").resolve()
    copy_fixture(target.path, folder)
    return tool_command(target, folder)


def claude_profile_env():
    keys = (*BASE_ENV_KEYS, "USER", "LOGNAME", "CLAUDE_CONFIG_DIR")
    return {**{key: os.environ[key] for key in keys if key in os.environ},
            "HOME": str(Path.home()), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}


def prepare_command(runtime, target, trial, logs, timeout, *, skill_reader=False):
    backend = runtime.backend
    child_home = trial / "home"
    config_home = child_home / (".codex" if backend == "codex" else ".claude")
    config_home.mkdir(parents=True)
    env = {key: os.environ[key] for key in (*BASE_ENV_KEYS, *AUTH_ENV_KEYS[backend]) if key in os.environ}
    env["HOME"] = str(child_home)
    if runtime.auth_file:
        with open(config_home / "auth.json", "wb", opener=private_open) as auth:
            auth.write(runtime.auth_file.read_bytes())
    tool = prepare_tool(target, trial) if target and target.kind == "tool" else None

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
        if skill_reader:
            reader_args = [str(Path(eval_skill_reader.__file__).resolve())]
            if target:
                installed = config_home / "skills" / target.name / "SKILL.md"
                reader_args.extend((str(installed), str(target.path / "SKILL.md")))
            tool = {"command": sys.executable, "args": reader_args}
        if tool:
            # JSON strings and string arrays are valid TOML values.
            server = eval_skill_reader.SERVER if skill_reader else target.name
            prefix = f"mcp_servers.{server}."
            for key, value in {**tool, "required": True}.items():
                command.extend(("-c", prefix + key + "=" + json.dumps(value, ensure_ascii=False)))
    else:
        if runtime.native_claude:
            env = claude_profile_env()
            env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
        else:
            env["CLAUDE_CONFIG_DIR"] = str(config_home)
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
        servers = {target.name: {"type": "stdio", **tool}} if tool else {}
        allowed = f"{CLAUDE_TOOLS},mcp__{target.name}__*" if tool else CLAUDE_TOOLS
        settings = {"disableBundledSkills": True}
        if not runtime.native_claude:
            settings["syncClaudeAiSkills"] = False
        command = [
            runtime.executable, "-p", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--permission-mode", "dontAsk",
            "--tools", CLAUDE_TOOLS, "--allowedTools", allowed,
            "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
            "--settings", json.dumps(settings),
        ]
        if runtime.native_claude:
            command.extend(("--restricted", "--setting-sources", "project"))
        if not tool:
            command.extend(("--disallowedTools", "mcp__*"))
    if runtime.model:
        command.extend(("--model", runtime.model))
    if target and target.kind != "tool":
        if target.kind == "skill" and runtime.native_claude:
            # Restricted mode loads skills from explicit plugins. Keep these
            # files in the trial, leaving the signed-in profile untouched.
            plugin_dir = trial / "plugin"
            manifest_dir = plugin_dir / ".claude-plugin"
            manifest_dir.mkdir(parents=True)
            write_json(manifest_dir / "plugin.json", {"name": "eval-target", "version": "1.0.0"})
            copy_fixture(target.path, plugin_dir / "skills" / target.name)
            command.extend(("--plugin-dir", str(plugin_dir), "--add-dir", str(plugin_dir)))
        elif target.kind == "skill":
            copy_fixture(target.path, config_home / "skills" / target.name)
        elif backend == "codex":
            install_codex_plugin(target, runtime.executable, trial, env, logs, timeout)
        else:
            plugin_dir = trial / "plugin"
            copy_fixture(target.path, plugin_dir)
            command.extend(("--plugin-dir", str(plugin_dir)))
            if runtime.native_claude:
                command.extend(("--add-dir", str(plugin_dir)))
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


def run_local_agent(runtime, target, trial, workspace, logs, prompt, timeout, *, skill_reader=False):
    command, env = prepare_command(runtime, target, trial, logs, timeout, skill_reader=skill_reader)
    trace = logs / "trace.jsonl"
    answer_path = logs / "answer.txt"
    code = run_command([*command, "--", prompt], workspace, env, trace,
                       logs / "agent.stderr", timeout)
    required = target.name if target and target.kind == "tool" and runtime.backend == "claude" and code == 0 else None
    terminal = terminal_event(trace, runtime.backend, required)
    check_terminal(runtime.backend, code, terminal)
    if runtime.backend == "claude":
        answer_path.write_text(terminal.get("result") or "", encoding="utf-8")
    answer = answer_path.read_text(encoding="utf-8") if answer_path.exists() else ""
    return answer, terminal.get("usage")


def skill_evidence(runtime, target, trial, logs, *, skill_reader=False):
    cli = runtime.backend
    if target.kind == "plugin":
        if cli == "codex":
            install = logs / "install.json"
            if not install.is_file():
                return None
            try:
                root = Path(read_json(install)["installedPath"])
            except (ValueError, KeyError, TypeError):
                return None
            if not root.is_relative_to(trial):
                return None
        else:
            root = trial / "plugin"
        manifest = read_json(target.path / f".{cli}-plugin" / "plugin.json")
        files = plugin_skills(root, manifest)
        ids = {f"{target.name}:{name}" for name in files.values()}
    elif cli == "claude" and runtime.native_claude:
        files = {trial / "plugin" / "skills" / target.name / "SKILL.md": target.name}
        ids = {f"eval-target:{target.name}"}
    else:
        files = {trial / "home" / f".{cli}" / "skills" / target.name / "SKILL.md": target.name}
        ids = {target.name}
    return local_skill_uses(logs / "trace.jsonl", cli, files, ids, skill_reader=skill_reader)


@contextmanager
def trial_directory():
    path = Path(tempfile.mkdtemp(prefix="simple-plugins-evals-")).resolve()
    try:
        yield path
    finally:
        # A host's background cache writer can finish just after the CLI exits.
        for attempt in range(5):
            try:
                shutil.rmtree(path)
                break
            except OSError as exc:
                if not path.exists():
                    break
                if exc.errno not in (errno.ENOTEMPTY, errno.ENOENT, errno.EEXIST) or attempt == 4:
                    raise
                time.sleep(0.1 * (2 ** attempt))


def run_trial(suite, case, attempt, arm, runtime, out):
    logs = out / runtime.backend / case.id / f"{attempt:03d}-{arm}"
    logs.mkdir(parents=True)
    result = {"backend": runtime.backend, "case": case.id, "attempt": attempt,
              "arm": arm, "artifacts": str(logs.relative_to(out))}
    started = time.monotonic()
    try:
        with trial_directory() as trial:
            workspace = trial / "workspace"
            copy_fixture(suite.workspace, workspace)
            target = suite.targets[runtime.backend] if arm == "with" else None
            if runtime.backend == "agentcore":
                answer, result["usage"] = runtime.invoke(case.prompt, arm == "with", logs)
                if target:
                    server = suite.agentcore["tool"]["name"] if target.kind == "tool" else None
                    result["target_uses"] = managed_uses(logs / "trace.jsonl", skill_name=target.managed_skill,
                                                          skill_path=target.managed_path, server=server)
            else:
                skill_reader = (runtime.backend == "codex" and suite.targets["codex"].kind == "skill"
                                and sys.platform == "darwin" and os.getenv("CODEX_SANDBOX") == "seatbelt")
                if skill_reader:
                    result["skill_reader"] = eval_skill_reader.SERVER
                answer, result["usage"] = run_local_agent(runtime, target, trial, workspace, logs,
                                                          case.prompt, suite.timeout, skill_reader=skill_reader)
                if target and target.kind == "tool":
                    result["tool_calls"] = observed_tool_calls(logs / "trace.jsonl", runtime.backend, target.name)
                elif target:
                    result["target_uses"] = skill_evidence(runtime, target, trial, logs, skill_reader=skill_reader)
            verifier_env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(trial / "home")}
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


def comparison(target, model, cases, trials):
    rows = {}
    totals = Counter()
    for case in cases:
        selected = [trial for trial in trials if trial["case"] == case.id]
        row = arm_scores(selected)
        row["expect_trigger"] = case.expect_trigger
        if case.grading_note:
            row["grading_note"] = case.grading_note
        row["checks"] = []
        for index, spec in enumerate(case.checks):
            check = {"rule": spec}
            for arm in ("without", "with"):
                grades = [trial["checks"][index]["passed"] for trial in selected
                          if trial["arm"] == arm and trial["status"] != "error" and len(trial.get("checks", [])) > index]
                check[arm] = {"passed": sum(grades), "graded": len(grades)}
            row["checks"].append(check)
        row["triggers"] = trigger_summary(selected, case.expect_trigger)
        totals.update(row["triggers"])
        rows[case.id] = row
    return {"target": target, "model": model, "cases": rows, "overall": arm_scores(trials), "trials": trials,
            "triggers": dict(totals)}


def finish_run(out, summary, min_with=None, min_delta=None, require_trigger_match=False):
    for backend, run in summary["backends"].items():
        print(f"\n{backend.upper()}")
        for finding in verdicts(run):
            print(f"  {finding}")
        total = run["overall"]
        for arm, label in (("without", "Baseline"), ("with", "Enabled")):
            score = total[arm]
            print(f"  {label}: {score['passed']}/{score['total']} trials passed all checks ({score['errors']} errors)")
        for case, row in run["cases"].items():
            print(f"  {case} · {impact(row)}")
            if row.get("grading_note"):
                print(f"    Grading note · {row['grading_note']}")
            for check in row["checks"]:
                base = check_score(row, "without", check["without"])
                enabled = check_score(row, "with", check["with"])
                print(f"    {check_name(check['rule'])} | baseline {base} | enabled {enabled}")
            for miss in missed_gates(row, min_with, min_delta, require_trigger_match):
                print(f"    Gate failed · {miss}")
        stats = run["triggers"]
        if stats["observed"]:
            print(f"  Observed uses: {stats['calls']} across {stats['triggered']}/{stats['observed']} observed enabled trials.")
        if stats["tp"] + stats["tn"] + stats["fp"] + stats["fn"]:
            print(f"  Trigger decisions: TP {stats['tp']}, FP {stats['fp']}, FN {stats['fn']}, TN {stats['tn']}.")
        if stats["unknown"]:
            print(f"  Target use unmeasured in {stats['unknown']} enabled trial(s).")
    summary["thresholds"] = {"min_with": min_with, "min_delta": min_delta, "require_trigger_match": require_trigger_match}
    write_json(out / "summary.json", summary)
    write_reports(out, summary, min_with, min_delta, require_trigger_match)
    print(f"\nReport: {out / 'report.html'}\nResults: {out / 'summary.json'}")
    return gate_exit_code(summary, min_with, min_delta, require_trigger_match)


def result_directory(destination, source_paths):
    parent = (destination or Path(".eval-results")).resolve()
    if any(parent.is_relative_to(source) for source in source_paths):
        raise ValueError("Keep the output directory outside the fixture and target directories")
    if destination:
        parent.mkdir(parents=True, mode=0o700)
        return parent
    parent.mkdir(mode=0o700, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="run-", dir=parent))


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
        if backend == "claude":
            # Ask the CLI to check its own credential store. Only the boolean
            # result is used; account metadata never enters the eval artifacts.
            try:
                with tempfile.TemporaryDirectory(prefix="simple-plugins-evals-auth-") as tmp:
                    status = subprocess.run([executable, "--restricted", "--setting-sources", "project",
                                             "auth", "status", "--json"], cwd=tmp, env=claude_profile_env(),
                                            capture_output=True, text=True, timeout=15)
                account = json.loads(status.stdout) if status.returncode == 0 else None
                if isinstance(account, dict) and account.get("loggedIn") is True:
                    return Runtime(backend, executable, model, None, native_claude=True)
            except (subprocess.TimeoutExpired, ValueError):
                pass
            raise ValueError(f"Sign in with claude auth login or set {choices}. Native sign-in requires "
                             "a Claude Code version with --restricted and auth status --json.")
        raise ValueError(f"No {backend} credentials found. Set {choices} or sign in with file-backed Codex credentials.")
    return Runtime(backend, executable, model, auth_file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path, help="JSON suite file")
    parser.add_argument("--backend", choices=(*ALL_BACKENDS, "both", "all"), default="codex",
                        help="Evaluate one backend, both local CLIs, or all three (default: codex)")
    parser.add_argument("--case", action="append", help="Run only this case ID. Repeat to select several.")
    parser.add_argument("--runs", type=int, help="Trials per case per arm")
    parser.add_argument("--max-trials", type=int, help="Reject plans exceeding this total across all cases, arms and backends")
    parser.add_argument("--check", action="store_true",
                        help="Validate the suite and print the selected trials without starting agents or verifiers")
    parser.add_argument("--model", help="Model for both arms of a single backend")
    parser.add_argument("--out", type=Path, help="New directory for local results")
    parser.add_argument("--min-with", type=float,
                        help="Fail if any enabled-arm pass rate falls below this fraction")
    parser.add_argument("--min-delta", type=float,
                        help="Minimum enabled minus baseline pass rate for every case, from -1 to 1")
    parser.add_argument("--require-trigger-match", action="store_true",
                        help="Fail if any labeled enabled trial calls the target unexpectedly or misses it")
    args = parser.parse_args()

    try:
        suite = load_suite(args.suite.resolve())
        runs = suite.runs if args.runs is None else positive(args.runs, "--runs")
        if args.min_with is not None and not 0 <= args.min_with <= 1:
            raise ValueError("--min-with must be between 0 and 1")
        if args.min_delta is not None and not -1 <= args.min_delta <= 1:
            raise ValueError("--min-delta must be between -1 and 1")
        cases = [case for case in suite.cases if not args.case or case.id in args.case]
        if args.case and set(args.case) - {case.id for case in cases}:
            raise ValueError("Unknown --case ID")
        groups = {"both": tuple(BACKENDS), "all": ALL_BACKENDS}
        backends = groups.get(args.backend, (args.backend,))
        count = len(backends) * len(cases) * runs * 2
        if args.max_trials is not None and count > positive(args.max_trials, "--max-trials"):
            raise ValueError(f"Plan needs {count} agent trials, exceeding --max-trials {args.max_trials}. "
                             "Select fewer cases, repetitions or backends, or raise the budget.")
        if args.require_trigger_match:
            if not any(case.expect_trigger is not None for case in cases):
                raise ValueError("--require-trigger-match needs a selected case with expect_trigger")
        if args.model and len(backends) > 1:
            raise ValueError("Use suite.models to pin a separate model for each backend")
        for backend in backends:
            if backend not in suite.targets:
                if backend == "agentcore":
                    raise ValueError("AgentCore needs an agentcore.skill or agentcore.tool source. See demo/portable.json")
                raise ValueError(f"Configure a target for {backend} in the suite")
        if "agentcore" in backends:
            agentcore.validate_fixture(suite.workspace, cases)
            target = suite.targets["agentcore"]
            if args.require_trigger_match and target.kind == "skill" and not target.managed_skill:
                raise ValueError("Set agentcore.skill_name to the plugin's published skill for the trigger gate")
        if args.check:
            validate_files(suite.workspace)
            for target in {suite.targets[backend] for backend in backends if backend != "agentcore"}:
                validate_files(target.path)
                if target.kind == "tool":
                    tool_command(target, target.path)
            print("Suite configuration is valid.")
            for backend in backends:
                target = suite.targets[backend]
                print(f"  {backend}: {target.name} ({target.kind})")
            for case in cases:
                expectation = ""
                if case.expect_trigger is not None:
                    expectation = " · call expected" if case.expect_trigger else " · skip expected"
                print(f"  {case.id}: {'; '.join(check_name(check) for check in case.checks)}{expectation}")
                if case.grading_note:
                    print(f"    Grading note · {case.grading_note}")
            print(f"Planned agent trials: {count} ({len(backends)} backend(s) × {len(cases)} case(s) "
                  f"× {runs} repetition(s) × 2 arms).")
            return 0
        if "codex" in backends and os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
            raise ValueError(
                "Live Codex trials need network access to the model service. "
                "The calling Codex shell has networking disabled. Request network permission "
                "for the evaluator and retry the same command after approval. No trials started."
            )
        runtimes = []
        for backend in backends:
            model = args.model or suite.models.get(backend)
            if backend == "agentcore":
                runtimes.append(agentcore.connect(suite.agentcore, model, suite.timeout))
            else:
                runtimes.append(find_runtime(backend, model))
        source_paths = [suite.workspace, *(target.path for target in suite.targets.values() if target.path is not None)]
        out = result_directory(args.out, source_paths)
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
        comparisons[runtime.backend] = comparison(suite.targets[runtime.backend].name, runtime.model, cases, trials)
    return finish_run(out, {"runs_per_arm": runs, "mode": "live", "backends": comparisons,
                            "prompts": {case.id: case.prompt for case in cases}}, args.min_with, args.min_delta,
                      args.require_trigger_match)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
