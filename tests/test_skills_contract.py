"""Contract tests for the canonical PFI skill and the legacy redirects."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = REPO_ROOT / "skills"

LEGACY_SKILLS = (
    "pfi-index-files",
    "pfi-enrich-files",
    "pfi-search-files",
    "pfi-cluster-files",
    "pfi-organize-files",
)

REQUIRED_TOKENS = (
    "pfi context",
    "pfi start",
    "pfi review",
    "pfi apply",
    "--approved-plan",
    "pfi verify",
    "pfi undo",
    "pfi capabilities",
    "pfi explain",
    "--max-bytes",
    "plan hash",
)

# Internal choreography the canonical skill must not teach.
FORBIDDEN_TOKENS = (
    "selection_id",
    "proposal-create",
    "approval-create",
    "organization-compile",
    "runspec",
)


def test_canonical_skill_is_present_and_operational() -> None:
    skill = SKILLS_ROOT / "pfi" / "SKILL.md"
    assert skill.is_file(), "skills/pfi/SKILL.md must exist"
    text = skill.read_text(encoding="utf-8")
    for token in REQUIRED_TOKENS:
        assert token in text, f"canonical skill must cover {token!r}"
    for token in FORBIDDEN_TOKENS:
        assert token not in text, f"canonical skill must not teach {token!r}"
    assert "owner" in text and "approve" in text
    assert len(text.splitlines()) <= 90, "canonical skill must stay a concise protocol"


def test_legacy_skills_are_short_redirects() -> None:
    for name in LEGACY_SKILLS:
        path = SKILLS_ROOT / name / "SKILL.md"
        assert path.is_file(), f"{name}/SKILL.md must remain as a redirect"
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 20, f"{name} redirect must be short"
        assert "`pfi`" in "\n".join(lines), f"{name} must point at the canonical pfi skill"


def test_install_script_covers_all_six_skills() -> None:
    script = (REPO_ROOT / "scripts" / "install_skills.py").read_text(encoding="utf-8")
    listed = set(re.findall(r'"(pfi[\w-]*)"', script))
    expected = {"pfi", *LEGACY_SKILLS}
    assert expected <= listed, f"install_skills.py must list {sorted(expected)}"
    for name in expected:
        assert (SKILLS_ROOT / name).is_dir(), f"skill dir {name} must exist"
