"""Install the evaluator in a disposable CLI profile and run its bundled examples."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PLUGIN = "simple-plugins-evals@plugin-evals"


def smoke(backend, source):
    cli = shutil.which(backend) or str(Path.home() / ".local" / "bin" / backend)
    with tempfile.TemporaryDirectory(prefix="plugin-evals-install-") as tmp:
        home = Path(tmp).resolve()
        config = home / f".{backend}"
        config.mkdir()
        env = {"HOME": str(home), "PATH": os.environ["PATH"],
               "CODEX_HOME" if backend == "codex" else "CLAUDE_CONFIG_DIR": str(config),
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}

        def run(*argv):
            return subprocess.check_output(argv, env=env, cwd=home, text=True, timeout=120)

        run(cli, "plugin", "marketplace", "add", source)
        if backend == "codex":
            installed = json.loads(run(cli, "plugin", "add", PLUGIN, "--json"))["installedPath"]
        else:
            run(cli, "plugin", "install", PLUGIN)
            plugins = json.loads(run(cli, "plugin", "list", "--json"))
            installed = next(plugin["installPath"] for plugin in plugins if plugin["id"] == PLUGIN and plugin["enabled"])
        root = Path(installed)
        skill = root / "skills" / "evaluate-plugin" / "SKILL.md"
        if not skill.is_file():
            raise ValueError(f"Skill missing from {root}")
        print(run(sys.executable, root / "simple_plugins_evals.py", root / "demo/plugins/suite.json",
                  "--check", "--backend", "all", "--runs", "1"))
        run(sys.executable, root / "demo.py", "release", "--out", "report", "--min-with", "1")
        summary = json.loads((home / "report" / "summary.json").read_text())
        if summary["mode"] != "replay" or set(summary["backends"]) != {"codex", "claude"}:
            raise ValueError("Installed replay did not produce the expected comparison")
        print(f"{backend} installed the evaluator and generated {home / 'report/report.html'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=("codex", "claude"))
    parser.add_argument("marketplace", help="Absolute path to a clean checkout or Git marketplace source")
    args = parser.parse_args()
    smoke(args.backend, args.marketplace)
