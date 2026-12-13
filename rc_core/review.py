"""Read-only review of tracked additions. Never run project commands."""

import re
import subprocess
from pathlib import Path

MARKERS = re.compile(
    r"""(?i)\b(?:coming soon|not implemented|заглушка|TODO|FIXME|NotImplementedError|NotImplementedException|PLACEHOLDER|STUB)\b|\b(?:unimplemented|todo)!|^\s*(?:pass|\.\.\.)\s*(?:#.*)?$|^\s*(?:async\s+)?function\s+\w+\([^)]*\)\s*\{\s*\}\s*$|^\s*(?:return\s+)?Promise\.resolve\(\s*(?:true|false|null)\s*\)"""
)
HINTS = {
    "pyproject.toml": "Inspect the configured Python test runner",
    "package.json": "Check package.json scripts for test and build",
    "Cargo.toml": "cargo test",
    "go.mod": "go test ./...",
    "pom.xml": "mvn test",
    "build.gradle": "gradle test",
}


def review(root):
    git = ["git", "-C", str(root)]
    base = Path(
        subprocess.check_output(
            git + ["rev-parse", "--show-toplevel"], text=True
        ).strip()
    )
    changes = subprocess.check_output(
        [
            "git",
            "-C",
            str(base),
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--unified=0",
            "HEAD",
            "--",
        ],
        text=True,
        errors="replace",
    )
    findings = []
    files = []
    name = None
    line = None
    for row in changes.splitlines():
        if row.startswith("diff --git "):
            name = None
            line = None
        elif line is None and row.startswith("+++ b/"):
            name = row[6:].rstrip("\t")
            files.append(name)
        elif row.startswith("@@ "):
            match = re.search(r"\+(\d+)", row)
            line = int(match[1]) if match else None
        elif name and line is not None and row.startswith("+"):
            m = MARKERS.search(row[1:])
            if m:
                findings.append(
                    dict(file=name, line=line, marker=m.group().strip().split()[0])
                )
            line += 1
    hints = [v for k, v in HINTS.items() if (base / k).is_file()]
    if any(n.endswith(".py") for n in files) and (base / "tests/__init__.py").exists():
        hints.append("python -m unittest -v")
    return dict(
        scope="Tracked additions vs HEAD only",
        files=files,
        review=findings,
        suggested_checks=hints,
        tests_executed=False,
    )
