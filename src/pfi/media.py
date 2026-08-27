from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


THUMBNAIL_SIZE = 512
HASH_SIZE = 8
PHASH_SAMPLE_SIZE = 32
SUPPORTED_KINDS = {"media.normalized-thumbnail", "media.perceptual-hash"}


def _libraries() -> tuple[Any, Any, Any]:
    try:
        import numpy as np
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise ValueError("media provider requires the 'ml' extra (Pillow and NumPy)") from exc
    return np, Image, ImageOps


def _normalized_image(path: Path, max_pixels: int) -> Any:
    _, Image, ImageOps = _libraries()
    with Image.open(path) as opened:
        pixels = int(opened.width) * int(opened.height)
        if pixels > max_pixels:
            raise ValueError(f"image has {pixels} pixels, above decode ceiling {max_pixels}")
        oriented = ImageOps.exif_transpose(opened)
        return oriented.convert("RGB")


def _write_thumbnail(image: Any, destination: Path) -> dict[str, Any]:
    _, Image, ImageOps = _libraries()
    fitted = ImageOps.contain(
        image, (THUMBNAIL_SIZE, THUMBNAIL_SIZE), method=Image.Resampling.LANCZOS
    )
    canvas = Image.new("RGB", (THUMBNAIL_SIZE, THUMBNAIL_SIZE), "black")
    offset = ((THUMBNAIL_SIZE - fitted.width) // 2, (THUMBNAIL_SIZE - fitted.height) // 2)
    canvas.paste(fitted, offset)
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, format="PNG", compress_level=9, optimize=False)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    return {
        "path": str(destination), "sha256": digest, "width": THUMBNAIL_SIZE,
        "height": THUMBNAIL_SIZE, "format": "png", "fit": "contain-black",
    }


def _dhash(image: Any) -> str:
    _, Image, _ = _libraries()
    pixels = image.convert("L").resize((HASH_SIZE + 1, HASH_SIZE), Image.Resampling.LANCZOS)
    values = list(pixels.getdata())
    bits = 0
    for row in range(HASH_SIZE):
        for column in range(HASH_SIZE):
            left = values[row * (HASH_SIZE + 1) + column]
            right = values[row * (HASH_SIZE + 1) + column + 1]
            bits = (bits << 1) | int(left > right)
    return f"{bits:016x}"


def _phash(image: Any) -> str:
    np, Image, _ = _libraries()
    pixels = np.asarray(
        image.convert("L").resize(
            (PHASH_SAMPLE_SIZE, PHASH_SAMPLE_SIZE), Image.Resampling.LANCZOS
        ),
        dtype=np.float64,
    )
    size = PHASH_SAMPLE_SIZE
    coordinates = np.arange(size)
    transform = np.cos((2 * coordinates[:, None] + 1) * coordinates[None, :] * np.pi / (2 * size))
    # einsum avoids platform BLAS variance observed with tiny DCT matrices on
    # some Accelerate/NumPy combinations while preserving the same transform.
    coefficients = np.einsum("xu,xy,yv->uv", transform, pixels, transform, optimize=False)
    low = coefficients[:HASH_SIZE, :HASH_SIZE]
    threshold = float(np.median(low.flatten()[1:]))
    bits = 0
    for value in low.flatten():
        bits = (bits << 1) | int(value > threshold)
    return f"{bits:016x}"


def hamming_distance(left: str, right: str) -> int:
    if len(left) != len(right):
        raise ValueError("perceptual hashes must have equal width")
    return (int(left, 16) ^ int(right, 16)).bit_count()


def process_media(
    path: Path,
    kind: str,
    derived_dir: Path,
    content_sha256: str | None,
    *,
    max_pixels: int = 40_000_000,
) -> dict[str, Any]:
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"builtin media provider does not support: {kind}")
    if max_pixels < 1:
        raise ValueError("max_pixels must be positive")
    image = _normalized_image(path, max_pixels)
    source_identity = content_sha256 or hashlib.sha256(path.read_bytes()).hexdigest()
    thumbnail_path = derived_dir / "thumbnails" / source_identity[:2] / f"{source_identity}.png"
    thumbnail = _write_thumbnail(image, thumbnail_path)
    if kind == "media.normalized-thumbnail":
        payload = {"thumbnail": thumbnail, "source_width": image.width, "source_height": image.height}
    else:
        payload = {
            "dhash": _dhash(image), "phash": _phash(image), "bits": 64,
            "source_width": image.width, "source_height": image.height,
            "thumbnail_sha256": thumbnail["sha256"],
        }
    return {
        "schema_version": 1, "status": "completed", "confidence": 1.0,
        "model": "pfi-deterministic-media",
        "version": "1", "payload": payload,
        "privacy": {"scope": "local", "bytes_uploaded": 0},
    }
