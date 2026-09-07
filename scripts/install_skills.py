from __future__ import annotations

import argparse
from pathlib import Path


SKILLS = (
    "pfi-index-files",
    "pfi-enrich-files",
    "pfi-search-files",
    "pfi-cluster-files",
    "pfi-organize-files",
)


def install(link_root: Path, source_root: Path) -> list[str]:
    link_root.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []
    for name in SKILLS:
        source = source_root / name
        target = link_root / name
        if target.is_symlink() and target.resolve() == source.resolve():
            installed.append(f"unchanged {target}")
            continue
        if target.exists() or target.is_symlink():
            raise RuntimeError(f"refusing to replace existing skill path: {target}")
        target.symlink_to(source, target_is_directory=True)
        installed.append(f"linked {target} -> {source}")
    return installed


def main() -> None:
    parser = argparse.ArgumentParser(description="Link PFI skills into Codex and Claude skill directories")
    parser.add_argument("--codex", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--claude", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    messages: list[str] = []
    if args.codex:
        messages.extend(install(Path.home() / ".codex" / "skills", repo / "skills"))
    if args.claude:
        messages.extend(install(Path.home() / ".claude" / "skills", repo / "skills"))
    print("\n".join(messages))


if __name__ == "__main__":
    main()
