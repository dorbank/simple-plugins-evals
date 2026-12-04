"""Attribute observed requests to the eval target. None means the trace is inconclusive."""

import json
from pathlib import Path
import re
import shlex

import eval_skill_reader


class IncompleteEvidence(ValueError):
    pass


def plugin_skills(root, manifest):
    """Map installed instruction paths to the skills exported by this plugin."""
    locations = manifest.get("skills", "./skills")
    if isinstance(locations, str):
        locations = [locations]
    if not isinstance(locations, list) or not all(isinstance(location, str) for location in locations):
        return {}
    files = {}
    for location in locations:
        folder = (root / location).resolve()
        if not folder.is_relative_to(root):
            raise ValueError("Plugin skills must be inside the plugin")
        if folder.is_file() and folder.name == "SKILL.md":
            paths = [folder]
        elif (folder / "SKILL.md").is_file():
            paths = [folder / "SKILL.md"]
        else:
            paths = folder.glob("*/SKILL.md")
        for path in paths:
            files[path] = path.parent.name
    return files


def _shell_read(command, files):
    """Recognize a direct read. Arbitrary shell programs can hide a file access."""
    words = shlex.split(command)
    if len(words) == 3 and Path(words[0]).name in {"sh", "bash", "zsh"} and words[1] in {"-c", "-lc"}:
        command = words[2]
        words = shlex.split(command)
    if not words:
        return None
    if any(c in command for c in ';&|<>$`\n'):
        raise IncompleteEvidence
    program = Path(words[0]).name
    if program in {"pwd", "ls", "echo", "printf"}:
        return None
    if program == "rg" and "--files" in words and all(
        word in {"--files", "--hidden", "-g", "--glob"} or previous in {"-g", "--glob"}
        for previous, word in zip(words, words[1:])
    ):
        return None
    args = [word for word in words[1:] if word != "--"]
    if program == "cat" and len(args) == 1:
        path = args[0]
    elif program == "sed" and len(args) == 3 and args[0] == "-n" and re.fullmatch(r"1,[0-9]+p", args[1]):
        path = args[2]
    else:
        raise IncompleteEvidence
    return _file_read(path, files)


def _file_read(value, files):
    path = Path(value)
    if path.name != "SKILL.md":
        return None
    if not path.is_absolute() or not files:
        raise IncompleteEvidence
    name = files.get(path)
    return f"read {name}/SKILL.md" if name else None


def _record(calls, request_id, use):
    if not isinstance(request_id, str) or not request_id:
        raise IncompleteEvidence
    if use is not None:
        if calls.get(request_id, use) != use:
            raise IncompleteEvidence
        calls[request_id] = use


def _codex_observation(event, files, calls, pending, skill_reader):
    item = event.get("item", {})
    reader_call = (skill_reader and item.get("type") == "mcp_tool_call"
                   and item.get("server") == eval_skill_reader.SERVER
                   and item.get("tool") == eval_skill_reader.TOOL)
    if event["type"] == "item.started" and (item.get("type") == "command_execution" or reader_call):
        pending.add(item["id"])
    if event["type"] != "item.completed":
        return
    if item["type"] == "command_execution":
        pending.discard(item["id"])
        use = _shell_read(item["command"], files)
        if use and item.get("exit_code") != 0:
            raise IncompleteEvidence
        _record(calls, item["id"], use)
    elif reader_call:
        pending.discard(item["id"])
        use = _file_read(item["arguments"]["path"], files)
        if use and (item.get("status") != "completed" or item.get("error")
                    or not item.get("result") or item["result"].get("isError")):
            raise IncompleteEvidence
        _record(calls, item["id"], use)
    elif item["type"] in {"collab_tool_call", "dynamic_tool_call"}:
        raise IncompleteEvidence


def _claude_use(block, files, skill_ids):
    tool, args = block["name"], block["input"]
    if tool == "Skill" and args["skill"] in skill_ids:
        return f"Skill {args['skill']}"
    if tool == "Read":
        return _file_read(args["file_path"], files)
    if tool == "Bash":
        return _shell_read(args["command"], files)
    if tool in {"Agent", "Task"}:
        raise IncompleteEvidence
    return None


def local_skill_uses(trace, backend, files, skill_ids, *, skill_reader=False):
    """Return confirmed uses, [] for an observed skip, or None for an unknown decision."""
    if not files:
        return None
    calls = {}
    complete = False
    ambiguous = False
    pending = set()
    try:
        with trace.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                    kind = event["type"]
                    if backend == "codex":
                        _codex_observation(event, files, calls, pending, skill_reader)
                        if kind.startswith("turn."):
                            complete = kind == "turn.completed"
                    elif backend == "claude" and kind == "assistant":
                        for block in event["message"]["content"]:
                            try:
                                if block["type"] == "tool_use":
                                    _record(calls, block["id"], _claude_use(block, files, skill_ids))
                            except (ValueError, KeyError, TypeError, AttributeError):
                                ambiguous = True
                    elif backend == "claude" and kind == "result":
                        complete = event.get("subtype") == "success" and not event.get("is_error")
                except (ValueError, KeyError, TypeError, AttributeError):
                    ambiguous = True
    except (OSError, UnicodeError):
        ambiguous = True
    if calls:
        return list(calls.values())
    return [] if complete and not pending and not ambiguous else None


def _managed_use(start, fragments, skill_name, skill_path, server):
    name = start["name"]
    source = start.get("serverName")
    if start.get("type") == "mcp_tool_use" and not source:
        raise IncompleteEvidence
    if server and not source and not start.get("type"):
        raise IncompleteEvidence
    if server or source:
        return name if server and server == source else None
    if name not in {"skills", "read", "shell"}:
        if name in {"todo_write", "write", "edit", "web_fetch"}:
            return None
        raise IncompleteEvidence
    args = json.loads("".join(fragments))
    if name == "skills":
        return f"skills {skill_name}" if args["skill_name"] == skill_name else None
    files = {Path(skill_path): skill_name} if skill_path else {}
    if name == "read":
        return _file_read(args["path"], files)
    return _shell_read(args["command"], files)


def managed_uses(trace, *, skill_name=None, skill_path=None, server=None):
    """Reconstruct ID-addressed tool requests from the InvokeHarness event stream."""
    if not (skill_name or server):
        return None
    calls = {}
    pending = {}
    role = None
    complete = False
    saw_request = False
    ambiguous = False
    try:
        with trace.open(encoding="utf-8") as stream:
            for line in stream:
                event = json.loads(line)
                if "messageStart" in event:
                    if pending or role is not None:
                        raise IncompleteEvidence
                    role = event["messageStart"]["role"]
                    complete = saw_request = False
                elif "contentBlockStart" in event:
                    block = event["contentBlockStart"]
                    if "toolUse" in block["start"]:
                        index = block["contentBlockIndex"]
                        if index in pending or role != "assistant":
                            raise IncompleteEvidence
                        pending[index] = (block["start"]["toolUse"], [])
                        saw_request = True
                elif "contentBlockDelta" in event:
                    block = event["contentBlockDelta"]
                    if "toolUse" in block["delta"]:
                        pending[block["contentBlockIndex"]][1].append(block["delta"]["toolUse"]["input"])
                elif "contentBlockStop" in event:
                    block = pending.pop(event["contentBlockStop"]["contentBlockIndex"], None)
                    if block:
                        start, fragments = block
                        try:
                            use = _managed_use(start, fragments, skill_name, skill_path, server)
                            _record(calls, start["toolUseId"], use)
                        except (ValueError, KeyError, TypeError, AttributeError):
                            ambiguous = True
                elif "messageStop" in event:
                    stop = event["messageStop"]["stopReason"]
                    if pending or role is None or (stop == "tool_use" and not saw_request):
                        raise IncompleteEvidence
                    complete = role == "assistant" and stop in {"end_turn", "stop_sequence"}
                    role = None
                elif "metadata" not in event and "hookEvent" not in event:
                    raise IncompleteEvidence
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return list(calls.values()) if complete and not pending and (calls or not ambiguous) else None
