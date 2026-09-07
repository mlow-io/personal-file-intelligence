from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_siglip2_manifest_is_bounded_offline_persistent_worker() -> None:
    manifest = json.loads((ROOT / "config/providers/siglip2-base-224.json").read_text())
    config = manifest["config"]
    assert manifest["adapter"] == "persistent-jsonl"
    assert manifest["resources"]["supports_batch"] is True
    assert manifest["resources"]["max_batch_items"] == 4
    assert config["download_policy"] == "forbidden"
    assert config["offline_only"] is True
    assert "--dimensions" in config["command"]
    assert config["worker_ready_contract"] == {
        "model": "google/siglip2-base-patch16-224",
        "revision": "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2",
        "dimensions": 768, "input_size": 224, "normalization": "l2",
        "pooling": "model-projection",
        "image_preprocessing": "SigLIPImageProcessor:auto-rgb-resize-center-crop-normalize",
        "text_preprocessing": "SigLIPTokenizer:auto-padding-max-length",
        "offline": True, "runtime": "transformers",
    }


def test_siglip2_worker_keeps_modalities_and_bounds_explicit() -> None:
    source = (ROOT / "providers/local-models/siglip2_visual_embedding.py").read_text()
    assert "local_files_only=True" in source
    assert 'os.environ["HF_HUB_OFFLINE"] = "1"' in source
    assert "image and text requests must not share a worker batch" in source
    assert "embedding violates dimension/normalization contract" in source
    assert '"type": "heartbeat"' in source
    assert 'frame.get("type") == "shutdown"' in source
