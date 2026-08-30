from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
RUNNER = REPOSITORY / "scripts/m9_private_text_qualification.py"


def test_prepare_only_is_bounded_private_and_redacted(tmp_path: Path) -> None:
    root = tmp_path / "private-corpus"
    root.mkdir()
    (root / "alpha.txt").write_text("alpha private fixture", encoding="utf-8")
    (root / "beta.txt").write_text("beta private fixture", encoding="utf-8")
    manifest = tmp_path / "private-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "name": "private-runner-fixture",
                "version": "1",
                "k": [1, 2],
                "candidate_paths": ["alpha.txt", "beta.txt"],
                "queries": [
                    {
                        "text": f"private query {index}",
                        "relevant_paths": {"alpha.txt" if index % 2 == 0 else "beta.txt": 3},
                    }
                    for index in range(8)
                ],
            }
        ),
        encoding="utf-8",
    )
    state = tmp_path / "private-state"
    report = tmp_path / "private-report.md"
    environment = {**os.environ, "PFI_STATE_DIR": str(state)}
    completed = subprocess.run(
        [
            str(RUNNER),
            "--root", str(root),
            "--manifest", str(manifest),
            "--state-dir", str(state),
            "--private-report", str(report),
            "--prepare-only",
        ],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )

    output = json.loads(completed.stdout)
    assert output == {"candidate_count": 2, "query_count": 8, "status": "prepared"}
    assert completed.stderr == ""
    assert report.stat().st_mode & 0o777 == 0o600
    report_text = report.read_text(encoding="utf-8")
    assert str(root) not in report_text
    assert "alpha.txt" not in report_text
    assert "private query" not in report_text
    assert (state / "ledger.sqlite3").is_file()
