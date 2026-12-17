"""D1 data-dir guard: keeps real data out of the agent's context. Stdlib only.

Active only when `data_guard.json` sits next to this file (the `sensitive_data` copier option
writes it). It is a guard file like the other hooks: Claude cannot edit it.

    {"data_dirs": ["~/.local/share/app", "$APP_DATA_DIR"],   # paths (prefer ~/...), globs, or env var names
     "class": "P1",                                          # P1 (default) or P0
     "allowed_commands": ["uv run app stats( --json)?"]}     # full-match regexes, count-only output

Prefer a `~/...` path: it works in every session, while an env var entry only protects by its name
when the variable is unset (the guard warns about that). In-project or relative folders are weak:
a search from the project root cannot be told apart from normal work.

Blocks file tools (after symlink resolution), Grep/Glob roots that contain the data dir, and shell
text that names it, unless the whole command matches `allowed_commands` and has no shell
metacharacters. A tripwire against accidents, not a security boundary (a determined shell command
gets around it). Messages never repeat the matched path or value.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
from pathlib import Path

import _policy as P

CONFIG = Path(__file__).resolve().parent / "data_guard.json"
META = re.compile(r"[;&|<>`$()\n\\]")
NORM_SLASH = re.compile(r"/{2,}")
NORM_DOT = re.compile(r"/(?:\./)+")
COMMON_NAMES = {"data", "tmp", "cache", "build", "src", "test", "tests", "docs", "share", "local", "config", "files",
                "output", "input", "logs", "store", "assets", "backup", "backups", "state", "temp", "mnt", "media",
                "projects", "public", "private", "storage", "export", "exports", "import", "imports", "dist"}
GLOB_CHARS = re.compile(r"[*?\[]")
ENV_SPEC = re.compile(r"\$\{?([A-Za-z_]\w*)\}?|([A-Z][A-Z0-9_]*)")

HINT = ("Real data lives in the protected data dir and the agent never reads it. Run only commands listed in "
        "allowed_commands in .claude/hooks/data_guard.json (they print counts only), or ask the user to run "
        "the step and report the counts. To commit text that names the dir, use `git commit -F <file>`")


class ConfigError(Exception):
    """data_guard.json exists but is unusable. `salvaged` holds data_dirs recovered from the text."""

    def __init__(self, msg: str, salvaged: dict | None = None):
        super().__init__(msg)
        self.salvaged = salvaged


def _salvage(text: str) -> dict | None:
    m = re.search(r'"data_dirs"\s*:\s*\[([^\]]*)', text)
    dirs = re.findall(r'"((?:[^"\\]|\\.)*)"(?!\s*:)', m.group(1)) if m else []
    return {"data_dirs": dirs} if dirs else None


def load(path: Path | None = None) -> dict | None:
    """None when the guard is not configured; ConfigError when the file is there but unusable."""
    f = path or CONFIG
    if not f.exists():
        return None
    text = f.read_text()
    try:
        cfg = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError("invalid JSON", _salvage(text)) from exc
    if not isinstance(cfg, dict) or not isinstance(cfg.get("data_dirs"), list) or not cfg["data_dirs"]:
        raise ConfigError("data_dirs missing or empty", _salvage(text))
    return cfg


R_CONFIG = P.Rule("D1-config", "SEC", "P1",
                  "data_guard.json is invalid, so the data-dir guard cannot tell which paths are protected and "
                  "pauses file tools and data-naming commands. Tell the user to fix .claude/hooks/data_guard.json")


def rule(cfg: dict, ts: list["Target"] | None = None) -> P.Rule:
    cls = cfg.get("class") if cfg.get("class") in ("P0", "P1") else "P1"
    unset = [t.var for t in ts or [] if t.var and t.unset]
    note = (f". Note: env var {', '.join(unset)} is not set in this session, so only its name is matched; "
            "tell the user") if unset else ""
    return P.Rule("D1-data-dir", "SEC", cls, HINT + note)


class Target:
    """One protected location: absolute paths/globs for file tools, literal forms for shell text."""

    def __init__(self, spec: str, root: Path):
        spec = spec.strip()
        self.paths: list[Path] = []
        self.globs: list[str] = []
        self.literals: list[str] = []
        bare = False
        self.var: str | None = None
        self.unset = False
        extra: list[re.Pattern] = []
        m = ENV_SPEC.fullmatch(spec)
        if m:
            var = self.var = m.group(1) or m.group(2)
            self.unset = not os.environ.get(var)
            # name only: catches $VAR, ${VAR:-x}, $(printenv VAR), os.environ["VAR"]
            extra.append(re.compile(r"(?<!\w)" + re.escape(var) + r"(?!\w)"))
            forms = [os.environ[var]] if not self.unset else []
        else:
            home = str(Path.home())
            exp = os.path.expandvars(os.path.expanduser(spec))
            forms = [exp]
            self.literals += [spec, exp]
            if not os.path.isabs(exp) and not exp.startswith("~"):
                self.literals.append(str(root / exp))  # relative entry: the absolute form too
                # a bare relative word ("data") is too common as text; tokens containing a "/"
                # are resolved instead (names_path)
                bare = "/" not in exp.strip("./")
            if exp.startswith(home + "/"):
                rest = exp[len(home):]
                self.literals += ["~" + rest, "$HOME" + rest, "${HOME}" + rest]
        for form in forms:
            if not form:
                continue
            self.literals.append(form)
            if GLOB_CHARS.search(form):
                self.globs.append(form if os.path.isabs(form) else str(root / form))
            else:
                p = Path(form)
                p = p if p.is_absolute() else root / p
                self.paths += [Path(os.path.abspath(p)), p.resolve()]
        if bare:
            self.literals = [x for x in self.literals if x not in (spec, exp)]
        self.literals = [x.rstrip("/") for x in dict.fromkeys(self.literals) if len(x.rstrip("/")) >= 3]
        self.rx = [self._literal_rx(x) for x in self.literals] + extra
        for p in self.paths:  # a distinctive folder name alone is enough to match (cd, relative, wildcards)
            if len(p.name) >= 5 and p.name.lower() not in COMMON_NAMES and p.name != root.name:
                self.rx.append(re.compile(r"(?<![\w./-])" + re.escape(p.name) + r"(?![\w.-])"))

    @staticmethod
    def _literal_rx(lit: str) -> re.Pattern:
        body = re.escape(lit).replace(r"\*", r"\S*").replace(r"\?", r"\S")
        lead = r"(?<![\w./-])" if not lit.startswith(("/", "~", "$")) else r"(?<![\w.-])"
        return re.compile(lead + body + r"(?![\w.-])")

    def contains(self, p: Path) -> bool:
        cands = {Path(os.path.abspath(p)), p.resolve()}
        for c in cands:
            if any(c == t or t in c.parents for t in self.paths):
                return True
            if any(fnmatch.fnmatch(str(c), g) or fnmatch.fnmatch(str(c), g.rstrip("/") + "/*") for g in self.globs):
                return True
        return False

    def names_path(self, cmd: str, cwd: Path) -> bool:
        """Path-like tokens of a shell command (contain a "/"), resolved against cwd: catches
        symlinks and relative spellings that the text match cannot see."""
        try:
            toks = shlex.split(cmd, comments=False)
        except ValueError:
            toks = cmd.split()
        for tok in toks[:80]:
            tok = tok.split("=", 1)[-1]
            if "/" in tok and not GLOB_CHARS.search(tok) and self.contains(_abs(tok, cwd)):
                return True
        return False

    def inside(self, p: Path) -> bool:
        """True when p is a strict ancestor of the data dir (a search root that would reach it)."""
        cands = {Path(os.path.abspath(p)), p.resolve()}
        return any(c != t and c in t.parents for c in cands for t in self.paths)

    def names(self, text: str) -> bool:
        text = NORM_SLASH.sub("/", NORM_DOT.sub("/", text))
        return any(r.search(text) for r in self.rx)


def targets(cfg: dict, root: Path) -> list[Target]:
    return [Target(s, root) for s in cfg["data_dirs"] if isinstance(s, str) and s.strip()]


def _abs(raw: str, root: Path) -> Path:
    p = Path(os.path.expanduser(os.path.expandvars(raw)))
    return p if p.is_absolute() else root / p


def allowed_command(cmd: str, cfg: dict, ts: list[Target] | None = None) -> bool:
    """cmd is the raw command. Configured $VAR / ${VAR} text may appear in it; other shell
    metacharacters never."""
    s = cmd.strip()
    probe = s
    for t in ts or []:
        if t.var:
            probe = probe.replace(f"${{{t.var}}}", "X").replace(f"${t.var}", "X")
    if META.search(probe):
        return False
    for pat in cfg.get("allowed_commands", []):
        try:
            if re.fullmatch(pat, s):
                return True
        except re.error:
            continue
    return False


HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)(\w+)\1")
SAFE_SINK = re.compile(r"^\s*(?:\w+=\S*\s+)*(?:cat|tee)\b[^|;&`(]*$")
COMMIT_SUBST = re.compile(r"\bgit\b[^|;&`]*\bcommit\b[^|;&`]*\$\(\s*cat\s*$")
MESSAGE_ARG = re.compile(r"(\s(?:-m|--message)(?:=|\s+))(\"(?:[^\"\\]|\\.)*\"|'[^']*')")


def strip_safe(cmd: str) -> str:
    """Drop only text that is certainly data: a heredoc body that feeds `cat`/`tee` without a pipe,
    or the `git commit -m "$(cat <<EOF ...)"` form, and -m values with no command substitution.
    A heredoc fed to anything else (interpreter, shell, sqlite3, ...) stays: it executes."""
    lines, out, i = cmd.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = HEREDOC.search(line)
        if not m:
            continue
        end = next((k for k in range(i, len(lines)) if lines[k].strip() == m.group(2)), None)
        prefix = line[:m.start()]
        tail = line[m.end():]  # `cat <<EOF | bash` pipes the body into a shell: not a safe sink
        if end is not None and not re.search(r"[|;&`]", tail) and (SAFE_SINK.match(prefix) or COMMIT_SUBST.search(prefix)):
            i = end  # the terminator line is kept, the body is dropped
    text = "\n".join(out)

    def keep_or_drop(mm: re.Match) -> str:
        v = mm.group(2)
        return mm.group(0) if v[0] == '"' and ("$(" in v or "`" in v) else mm.group(1) + '"…"'
    return MESSAGE_ARG.sub(keep_or_drop, text)


def check(tool: str, ti: dict, cmd: str, root: Path, cfg: dict, cwd: Path | None = None) -> P.Rule | None:
    """cmd is the raw Bash command."""
    ts = targets(cfg, root)
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        raw = ti.get("file_path") or ti.get("notebook_path") or ""
        if raw and any(t.contains(_abs(raw, root)) or t.names(raw) for t in ts):
            return rule(cfg, ts)
    elif tool in ("Grep", "Glob"):
        raw = ti.get("path") or ""
        if raw:
            p = _abs(raw, root)
            if any(t.contains(p) or (t.inside(p) and p.resolve() != root) for t in ts):
                return rule(cfg, ts)
        for key in ("glob", "pattern"):
            if key == "pattern" and tool != "Glob":
                continue
            pat = str(ti.get(key) or "")
            if not pat:
                continue
            if any(t.names(pat) for t in ts):
                return rule(cfg, ts)
            lit = GLOB_CHARS.split(os.path.expanduser(pat))[0]
            if os.path.isabs(lit) and not lit.endswith("/"):
                lit = os.path.dirname(lit)
            if os.path.isabs(lit) and any(t.contains(Path(lit)) or (t.inside(Path(lit)) and Path(lit).resolve() != root)
                                          for t in ts):
                return rule(cfg, ts)
    elif tool == "Bash":
        text = strip_safe(cmd)
        if any(t.names(text) or t.names_path(text, cwd or root) for t in ts) and not allowed_command(cmd, cfg, ts):
            return rule(cfg, ts)
    return None


def status_lines() -> list[str]:
    """Warnings for SessionStart."""
    try:
        cfg = load()
    except ConfigError:
        return ["Data guard: .claude/hooks/data_guard.json is invalid; file tools stay paused until the user fixes it."]
    if not cfg:
        return []
    out = []
    for s in cfg["data_dirs"]:
        m = ENV_SPEC.fullmatch(str(s).strip())
        if m and not os.environ.get(m.group(1) or m.group(2)):
            out.append(f"Data guard: env var {m.group(1) or m.group(2)} is not set in this session, so only its name is "
                       "matched, not its path. Tell the user (set it in .claude/settings.local.json env, or use a ~/ path).")
    return out


def raw_mentions(raw_input: str, root: Path) -> bool:
    """Used when the hook itself failed: fail closed only if the raw input names a data dir."""
    try:
        try:
            cfg = load()
        except ConfigError as exc:
            cfg = exc.salvaged
        return bool(cfg) and any(t.names(raw_input) for t in targets(cfg, root))
    except Exception:  # noqa: BLE001
        return False
