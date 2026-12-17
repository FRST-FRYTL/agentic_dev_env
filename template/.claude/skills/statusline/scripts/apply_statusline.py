#!/usr/bin/env python3
"""Install the statusline script and register it in a Claude Code settings file. Run it yourself (both are guard files):

    ! python3 .claude/skills/statusline/scripts/apply_statusline.py             # user level: ~/.claude/settings.json
    ! python3 .claude/skills/statusline/scripts/apply_statusline.py --project   # this project: .claude/settings.json

Copies statusline.sh (next to this file) to ~/.claude/ (project: .claude/) and makes it executable; a different
existing script is left alone unless you pass --force, and is backed up as statusline.sh.bak-<time> then.
Adds "statusLine": {"type": "command", "command": "bash <path>/statusline.sh"} and keeps every other key.
An existing different statusLine is left alone unless you pass --force. The original is kept as
settings.json.orig on first change, and every change also writes a timestamped backup.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path


def fail(msg: str) -> int:
    print(f"error: {msg} (nothing changed)")
    return 1


def main(argv: list[str]) -> int:
    flags = {a for a in argv if a.startswith("--")}
    if flags - {"--project", "--force"} or len(argv) != len(flags):
        print(__doc__)
        return 2
    project, force = "--project" in flags, "--force" in flags
    settings = (Path.cwd() if project else Path.home()) / ".claude" / "settings.json"
    base = (Path.cwd() if project else Path.home()) / ".claude"
    src, dst = Path(__file__).resolve().parent / "statusline.sh", base / "statusline.sh"
    if not src.is_file():
        return fail(f"{src} is missing")
    same_script = dst.is_file() and dst.read_bytes() == src.read_bytes()
    if dst.exists() and not same_script and not force:
        return fail(f"{dst} already exists and differs from the skill's script; use --force to replace it (a backup is kept)")
    entry = {"type": "command", "command": "bash .claude/statusline.sh" if project else "bash ~/.claude/statusline.sh"}
    try:
        data = json.loads(settings.read_text()) if settings.exists() else {}
    except json.JSONDecodeError as exc:
        return fail(f"{settings} is not valid JSON ({exc})")
    if not isinstance(data, dict):
        return fail(f"{settings} is not a JSON object")
    current = data.get("statusLine")
    if current == entry and same_script:
        print(f"already installed and set in {settings}: nothing to do")
        return 0
    if current is not None and current != entry and not force:
        return fail(f"{settings} already has a different statusLine: {json.dumps(current)}; use --force to replace it")
    base.mkdir(parents=True, exist_ok=True)
    if dst.exists() and not same_script:
        shutil.copy2(dst, dst.with_name(f"statusline.sh.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    if not same_script:
        shutil.copyfile(src, dst)
        dst.chmod(0o755)
        print(f"installed {dst}")
    if current == entry:
        print(f"statusLine already set in {settings}")
        return 0
    data["statusLine"] = entry
    if settings.exists():
        orig = settings.with_suffix(".json.orig")
        if not orig.exists():
            shutil.copy2(settings, orig)
        shutil.copy2(settings, settings.with_suffix(f".json.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(data, indent=2) + "\n")
    print(f"{'replaced' if current is not None else 'added'} statusLine in {settings}: {entry['command']} (shows on the next interaction)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
