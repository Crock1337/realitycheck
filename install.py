"""Build local marketplaces with stable absolute MCP paths."""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
MARKET = ROOT / ".local-market"
PLUGIN = MARKET / "plugins/realitycheck"


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        data if isinstance(data, str) else json.dumps(data, indent=2), encoding="utf8"
    )


def build():
    """Stage both catalogs and the plugin before touching the installed version."""
    if MARKET.is_symlink():
        raise ValueError("Expected a local marketplace directory")
    MARKET.mkdir(parents=True, exist_ok=True)
    paths = (
        "plugins/realitycheck",
        ".claude-plugin/marketplace.json",
        ".agents/plugins/marketplace.json",
    )
    with TemporaryDirectory(dir=MARKET) as tmp:
        stage = Path(tmp) / "new"
        render(stage)
        replaced = []
        try:
            for name in paths:
                target = MARKET / name
                if target.is_symlink() or target.parent.is_symlink():
                    raise ValueError("Unexpected symlink in generated marketplace")
                target.parent.mkdir(parents=True, exist_ok=True)
                backup = Path(tmp) / "previous" / name
                if target.exists():
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    target.rename(backup)
                replaced.append((target, backup))
                (stage / name).rename(target)
        except (ValueError, OSError):
            for target, backup in reversed(replaced):
                if target.exists():
                    target.rename(stage / target.relative_to(MARKET))
                if backup.exists():
                    backup.rename(target)
            raise


def render(stage):
    destination = stage / "plugins/realitycheck"
    meta = dict(
        name="realitycheck",
        version="2.3.0",
        description="Verify local browser, HTTP API, SQLite and CLI requirements.",
    )
    env = {
        key: os.environ[key]
        for key in ("RC_CHROMIUM", "RC_HISTORY_DIR", "RC_FIXTURES")
        if os.getenv(key)
    }
    if "RC_HISTORY_DIR" in env and not Path(env["RC_HISTORY_DIR"]).is_absolute():
        raise ValueError("RC_HISTORY_DIR must be absolute")
    for path in sorted((ROOT / "skills").glob("*/SKILL.md")):
        write(destination / path.relative_to(ROOT), path.read_text(encoding="utf8"))
    for name in ("README.md", "LICENSE"):
        write(destination / name, (ROOT / name).read_text(encoding="utf8"))
    write(
        destination / ".claude-plugin/plugin.json",
        dict(meta, author={"name": "Crock1337"}, license="MIT"),
    )
    write(
        destination / ".codex-plugin/plugin.json",
        dict(meta, skills="./skills/", mcpServers="./.mcp.json"),
    )
    write(
        destination / ".mcp.json",
        {
            "mcpServers": {
                "realitycheck": {
                    "command": sys.executable,
                    **({"env": env} if env else {}),
                    "args": [str(ROOT / "realitycheck.py")],
                }
            }
        },
    )
    command = shlex.join([sys.executable, str(ROOT / "rc_core/guard.py")])
    write(
        destination / "hooks/hooks.json",
        {
            "hooks": {
                event: [
                    {"hooks": [{"type": "command", "command": command, "timeout": 10}]}
                ]
                for event in ("UserPromptSubmit", "Stop")
            }
        },
    )
    path = "./plugins/realitycheck"
    write(
        stage / ".claude-plugin/marketplace.json",
        {
            "name": "realitycheck-local",
            "owner": {"name": "Crock1337"},
            "plugins": [dict(meta, source=path)],
        },
    )
    write(
        stage / ".agents/plugins/marketplace.json",
        {
            "name": "realitycheck-local",
            "plugins": [
                dict(
                    name="realitycheck",
                    source=dict(source="local", path=path),
                    policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"),
                    category="Developer Tools",
                )
            ],
        },
    )


def setup(hosts):
    env = ROOT / ".venv"
    if env.exists() and not (env / "pyvenv.cfg").is_file():
        raise SystemExit("Unexpected .venv directory. Choose a fresh checkout.")
    if not env.exists():
        venv.EnvBuilder(with_pip=True).create(env)
    py = str(env / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    subprocess.run(
        [py, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=True
    )
    if not os.getenv("RC_CHROMIUM"):
        subprocess.run(
            [py, "-m", "playwright", "install", "chromium", "--only-shell"], check=True
        )
    subprocess.run([py, str(ROOT / "install.py"), *hosts], check=True)


def register(host):
    def run(*args):
        return subprocess.run(
            [host, "plugin", *args], check=True, capture_output=True, text=True
        ).stdout

    marketplace = "realitycheck-local"
    listing = run("marketplace", "list")
    if marketplace not in listing:
        run("marketplace", "add", str(MARKET))
    elif str(MARKET) not in listing:
        raise SystemExit(
            f"{host}: {marketplace} already points elsewhere. Update the original checkout."
        )
    key = "realitycheck@" + marketplace
    if host == "claude":
        action = "update" if key in run("list") else "install"
    else:
        action = "add"
    print(run(action, key))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Create .venv, install dependencies and Chromium",
    )
    parser.add_argument("hosts", nargs="*", metavar="claude|codex")
    args = parser.parse_args()
    for host in args.hosts:
        if host not in ("claude", "codex") or not shutil.which(host):
            parser.error(
                f"Expected an installed claude or codex executable, got {host}"
            )
    try:
        if args.setup:
            setup(args.hosts)
        else:
            from importlib.metadata import version

            for pkg in ("mcp", "playwright", "pillow"):
                version(pkg)
            build()
            for host in dict.fromkeys(args.hosts):
                register(host)
            print(MARKET)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr or error.stdout or str(error))
