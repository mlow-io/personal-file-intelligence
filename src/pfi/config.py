from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    state_dir: Path

    @property
    def database_path(self) -> Path:
        return self.state_dir / "ledger.sqlite3"

    @property
    def quarantine_dir(self) -> Path:
        return self.state_dir / "quarantine"

    @property
    def backups_dir(self) -> Path:
        return self.state_dir / "backups"


def load_settings(state_dir: str | None = None) -> Settings:
    configured = state_dir or os.environ.get("PFI_STATE_DIR")
    if configured:
        resolved = Path(configured).expanduser().resolve()
    else:
        resolved = Path.home() / "Library" / "Application Support" / "PersonalFileIntelligenceKit"
    return Settings(state_dir=resolved)
