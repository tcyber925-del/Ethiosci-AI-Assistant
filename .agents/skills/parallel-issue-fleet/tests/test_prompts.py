"""Worker briefs must forbid draft pull requests.

A draft PR costs the advisory review: the automatic triggers are `opened`
and `synchronize`, and the automatic path denies a draft, so the `review`
check lands skipped and `ready_for_review` never re-triggers it.

`references/prompts.md` is a hand-maintained copy of the same brief, so it
gets the same assertions to catch drift.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "fleet.py"
PROMPTS_MD = SKILL / "references" / "prompts.md"

DRAFT_CONSTRAINT = "Do not open the pull request as a draft."


def load_fleet():
    spec = importlib.util.spec_from_file_location("fleet_prompts_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_worker_brief_forbids_drafts():
    text = load_fleet().worker_prompt("o/r", "25", "issue/25-x", "main")
    assert DRAFT_CONSTRAINT in text
    assert "without the" in text and "draft flag" in text


def test_worktree_brief_forbids_drafts():
    text = load_fleet().worktree_prompt("o/r", "25", "issue/25-x", "main", "/tmp/w1")
    assert DRAFT_CONSTRAINT in text
    assert "without the" in text and "draft flag" in text
    assert "/tmp/w1" in text


def test_reference_copy_matches_the_briefs():
    text = PROMPTS_MD.read_text()
    assert DRAFT_CONSTRAINT in text
    assert "draft flag" in text
