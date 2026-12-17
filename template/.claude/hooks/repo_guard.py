#!/usr/bin/env python3
"""Repo guard: keeps real personal data out of the repository, without a denylist. Stdlib only.

Run by pre-commit (`sensitive_data` option) on the files being committed:
    python3 .claude/hooks/repo_guard.py [--all] [--max-kb N] [files...]

Flags e-mail addresses, phone numbers, IBANs (checksum-validated), user home-directory paths,
real-data file types (.eml .mbox .vcf .ics .opus .m4a ...) and large files. Output is
`path:line: rule`, never the matched value. A line containing `repo-guard: allow` is skipped (use
it for deliberate fakes). Not detected: US-style numbers like (555) 123-4567, `git@host` ssh remotes
are ignored on purpose. Test fixtures should use invented data on `*.invalid` domains, which the
e-mail rule ignores. Paths matching a glob in `.repo-guard-allow` (one per line) are skipped.
"""
from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

MARKER = "repo-guard: allow"
DATA_SUFFIXES = {".eml", ".emlx", ".mbox", ".msg", ".pst", ".vcf", ".ics", ".opus", ".m4a", ".amr", ".ogg",
                 ".oga", ".wav", ".mp3", ".vcard"}
SAFE_DOMAIN = re.compile(r"(\.(invalid|test|example|localhost)|^example\.(com|org|net)|^users\.noreply\.github\.com|"
                         r"^localhost)$", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
PHONE = re.compile(r"(?<![\w.-])(?:\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,}){2,}|"
                   r"\(?0\d{2,4}\)?[\s/.-]\d{3,}(?:[\s.-]?\d{2,})+)(?![\w.-])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?\b")
HOME = re.compile(r"(?:/home|/Users)/([a-z_][a-z0-9_.-]*)/")
HOME_OK = {"user", "username", "name", "me", "you", "runner", "example", "dev", "foo", "u", "yourname", "vscode",
           "node", "ubuntu", "linuxbrew", "jovyan", "codespace", "coder", "ec2-user"}
SKIP_FILES = {".copier-answers.yml", "uv.lock", "package-lock.json", "poetry.lock", "yarn.lock", "pnpm-lock.yaml"}


def iban_ok(s: str) -> bool:
    s = s.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    n = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(n) % 97 == 1


def scan_text(text: str) -> list[tuple[int, str]]:
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        if MARKER in line:
            continue
        found = set()
        if any(not SAFE_DOMAIN.search(m.group(1)) and not m.group(0).startswith("git@") for m in EMAIL.finditer(line)):
            found.add("email")
        if any(len(set(re.sub(r"\D", "", m.group(0)))) > 1 for m in PHONE.finditer(line)):
            found.add("phone")
        if any(iban_ok(m.group(0)) for m in IBAN.finditer(line)):
            found.add("iban")
        if any(m.group(1) not in HOME_OK for m in HOME.finditer(line)):
            found.add("home-path")
        hits += [(no, r) for r in sorted(found)]
    return hits


def allow_globs(root: Path) -> list[str]:
    f = root / ".repo-guard-allow"
    if not f.exists():
        return []
    return [ln.strip() for ln in f.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def scan_file(path: Path, rel: str, max_kb: int) -> list[str]:
    out = []
    if path.suffix.lower() in DATA_SUFFIXES:
        out.append(f"{rel}: real-data file type")
    try:
        size = path.stat().st_size
    except OSError:
        return out
    if path.name in SKIP_FILES:
        return out
    if size > max_kb * 1024:
        out.append(f"{rel}: large file ({size // 1024} KB > {max_kb} KB)")
        return out
    if not path.is_file():
        return out
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        return out
    out += [f"{rel}:{no}: {rule}" for no, rule in scan_text(data.decode("utf-8", "replace"))]
    return out


def main(argv: list[str]) -> int:
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip() or ".")
    max_kb, files, scan_all = 512, [], False
    it = iter(argv)
    for a in it:
        if a == "--max-kb":
            max_kb = int(next(it))
        elif a == "--all":
            scan_all = True
        else:
            files.append(a)
    if scan_all:
        files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.splitlines()
    skip = allow_globs(root)
    problems = []
    for rel in files:
        if any(fnmatch.fnmatch(rel, g) for g in skip):
            continue
        p = Path(rel)
        problems += scan_file(p if p.is_absolute() else root / rel, rel, max_kb)
    for line in problems:
        print(line)
    if problems:
        print("repo-guard: real data must not enter the repo. Use invented data on *.invalid domains for fixtures; "
              f"mark a deliberate fake with `{MARKER}`; ask the user to list whole files in .repo-guard-allow.", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
