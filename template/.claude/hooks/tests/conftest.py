"""Collect test_orchestrate.py only when the orchestrate skill exists (orchestrator_mode on, or the dev repo).

"Not collected" rather than "skipped": CI in generated projects fails on skipped tests.
"""
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2] / "skills"
collect_ignore = [] if next(SKILLS.glob("*orchestrate*/scripts/worktrees.py"), None) else ["test_orchestrate.py"]
