"""A local CLI double that exercises the same subprocess path as a real agent."""

import json
import os
from pathlib import Path
import sys


backend, *args = sys.argv[1:]
config_key = "CODEX_HOME" if backend == "codex" else "CLAUDE_CONFIG_DIR"
home = Path(os.environ[config_key])

if args[:3] == ["plugin", "marketplace", "add"]:
    market = Path(args[3]) / ".agents" / "plugins" / "marketplace.json"
    assert json.loads(market.read_text())["plugins"][0]["name"] == "support-policy"
    sys.exit(0)
if args[:2] == ["plugin", "add"]:
    (home / "local-plugin").touch()
    sys.exit(0)

assert not Path("routing.json").exists()
assert (Path.home() / home.name).resolve() == home
assert args[-2] == "--"
if backend == "codex":
    assert args[:2] == ["exec", "--json"]
    assert "apps" in args and "remote_plugin" in args
    assert "ANTHROPIC_API_KEY" not in os.environ
else:
    assert args[:3] == ["-p", "--output-format", "stream-json"]
    assert "--strict-mcp-config" in args and "mcp__*" in args
    assert "OPENAI_API_KEY" not in os.environ
    assert "Bash" not in args[args.index("--tools") + 1]

installed = (home / "skills" / "support-policy" / "SKILL.md").is_file()
installed = installed or (home / "local-plugin").exists()
if "--plugin-dir" in args:
    assert (Path(args[args.index("--plugin-dir") + 1]) / ".claude-plugin/plugin.json").is_file()
    installed = True

if "SIMULATE_AUTH_ERROR" in args[-1]:
    terminal = (
        {"type": "turn.failed", "error": {"message": "logged out"}}
        if backend == "codex" else
        {"type": "result", "subtype": "error_during_execution", "is_error": True,
         "errors": ["logged out"]}
    )
    print(json.dumps(terminal))
    sys.exit(1)

record = {"urgency": "next-day", "queue": "cedar" if installed else "billing"}
Path("routing.json").write_text(json.dumps(record))
if backend == "codex":
    Path(args[args.index("--output-last-message") + 1]).write_text("Routed ticket")
    print(json.dumps({"type": "turn.completed", "usage": {"output_tokens": 30}}))
else:
    print(json.dumps({
        "type": "result", "subtype": "success", "is_error": False,
        "result": "Routed ticket", "usage": {"output_tokens": 30},
    }))
