"""Read-only TMPython checkout for a YASE-exported camera image.

YASE exports the exact AdvancedIMAQ image reference as an uncompressed BMP.
This module decodes the BMP with the Python standard library and NumPy, then
returns simple statistics. It performs no alignment calculation or motion.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import struct
from typing import Any

import numpy as np
from tmpython.statement import TMPythonStatementJ


JsonDict = dict[str, Any]
LOG_DIRECTORY = (Path(__file__).resolve().parent / "log").resolve()
PROCESS_DATA_DIRECTORY = Path(r"D:\TestMasterData\Data\Python_Automation").resolve()
ALLOWED_IMAGE_DIRECTORIES = (LOG_DIRECTORY, PROCESS_DATA_DIRECTORY)
PYTHON_SAVED_IMAGE_PATH = LOG_DIRECTORY / "python_vision_saved.bmp"


class VisionImageFileCheck(TMPythonStatementJ):
    """Load a YASE-exported image matrix and return JSON-safe statistics."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            image_path = validated_image_path(params_in.get("image_path"))
            image, bmp_info = load_bmp(image_path)
            saved_path, source_hash, saved_hash = save_verified_copy(image_path)
            result = summarize_image(image, image_path, bmp_info)
            result.update(
                {
                    "python_saved_image_path": str(saved_path),
                    "source_sha256": source_hash,
                    "python_saved_sha256": saved_hash,
                    "lossless_copy_verified": source_hash == saved_hash,
                    "python_saved_file_size_bytes": int(saved_path.stat().st_size),
                }
            )
            return result
        except Exception as exc:
            return {
                "schema_version": 1,
                "ok": False,
                "status": "Python could not load the YASE image export",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }


def validated_image_path(value: Any) -> Path:
    """Accept only an existing file in an approved machine data directory."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("image_path must be a nonempty string")

    path = Path(value).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"image_path is not a regular file: {path}")
    if not any(directory == path.parent or directory in path.parents for directory in ALLOWED_IMAGE_DIRECTORIES):
        allowed = ", ".join(str(directory) for directory in ALLOWED_IMAGE_DIRECTORIES)
        raise ValueError(f"image_path must be under one of: {allowed}")
    if path.stat().st_size <= 0:
        raise ValueError(f"image file is empty: {path}")
    return path


def file_sha256(path: Path) -> str:
    """Return the lowercase SHA-256 digest without loading the file at once."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def save_verified_copy(source_path: Path) -> tuple[Path, str, str]:
    """Atomically save and verify a byte-for-byte copy under python_env/log."""

    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    destination = PYTHON_SAVED_IMAGE_PATH.resolve()
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        shutil.copyfile(source_path, temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()

    source_hash = file_sha256(source_path)
    saved_hash = file_sha256(destination)
    if source_hash != saved_hash:
        raise IOError("Python-saved BMP failed SHA-256 verification")
    return destination, source_hash, saved_hash


def load_bmp(image_path: Path) -> tuple[np.ndarray, JsonDict]:
    """Decode an uncompressed 8-, 24-, or 32-bit Windows BMP."""

    data = image_path.read_bytes()
    if len(data) < 54 or data[:2] != b"BM":
        raise ValueError("image is not a supported Windows BMP file")

    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    dib_size = struct.unpack_from("<I", data, 14)[0]
    if dib_size < 40 or len(data) < 14 + dib_size:
        raise ValueError(f"unsupported BMP DIB header size: {dib_size}")

    width = struct.unpack_from("<i", data, 18)[0]
    signed_height = struct.unpack_from("<i", data, 22)[0]
    planes = struct.unpack_from("<H", data, 26)[0]
    bits_per_pixel = struct.unpack_from("<H", data, 28)[0]
    compression = struct.unpack_from("<I", data, 30)[0]
    if width <= 0 or signed_height == 0:
        raise ValueError(f"invalid BMP dimensions: {width} x {signed_height}")
    if planes != 1:
        raise ValueError(f"unsupported BMP plane count: {planes}")
    if compression != 0:
        raise ValueError(f"compressed BMP is not supported (compression={compression})")
    if bits_per_pixel not in (8, 24, 32):
        raise ValueError(f"unsupported BMP bit depth: {bits_per_pixel}")

    height = abs(signed_height)
    row_stride = ((width * bits_per_pixel + 31) // 32) * 4
    required_size = pixel_offset + row_stride * height
    if pixel_offset < 14 + dib_size or required_size > len(data):
        raise ValueError("BMP pixel data is truncated or has an invalid offset")

    rows = np.frombuffer(
        data,
        dtype=np.uint8,
        count=row_stride * height,
        offset=pixel_offset,
    ).reshape(height, row_stride)
    top_down = signed_height < 0
    if not top_down:
        rows = rows[::-1]

    source_channels = 1
    if bits_per_pixel == 8:
        indices = rows[:, :width]
        palette_start = 14 + dib_size
        palette_entries = max(0, (pixel_offset - palette_start) // 4)
        if palette_entries:
            palette = np.frombuffer(
                data,
                dtype=np.uint8,
                count=palette_entries * 4,
                offset=palette_start,
            ).reshape(palette_entries, 4)
            if int(np.max(indices)) >= palette_entries:
                raise ValueError("BMP pixel index exceeds the color palette")
            bgr = palette[indices, :3].astype(np.float64)
            image = 0.114 * bgr[:, :, 0] + 0.587 * bgr[:, :, 1] + 0.299 * bgr[:, :, 2]
        else:
            image = indices
    else:
        source_channels = bits_per_pixel // 8
        packed = rows[:, : width * source_channels].reshape(height, width, source_channels)
        bgr = packed[:, :, :3].astype(np.float64)
        image = 0.114 * bgr[:, :, 0] + 0.587 * bgr[:, :, 1] + 0.299 * bgr[:, :, 2]

    return image, {
        "file_format": "BMP",
        "bits_per_pixel": int(bits_per_pixel),
        "source_channels": int(source_channels),
        "bmp_top_down": bool(top_down),
        "bmp_row_stride_bytes": int(row_stride),
    }


def summarize_image(
    image: np.ndarray,
    image_path: Path,
    image_info: JsonDict | None = None,
) -> JsonDict:
    """Return deterministic scalar measurements without modifying the image."""

    pixels = np.asarray(image)
    if pixels.ndim != 2:
        raise ValueError(f"expected a 2D image matrix, got shape {pixels.shape}")
    if pixels.size == 0:
        raise ValueError("image matrix contains no pixels")

    finite_mask = np.isfinite(pixels)
    finite_count = int(np.count_nonzero(finite_mask))
    if finite_count == 0:
        raise ValueError("image matrix contains no finite pixel values")

    finite_pixels = pixels[finite_mask]
    safe_pixels = np.where(finite_mask, pixels, np.nan)
    brightest_flat = int(np.nanargmax(safe_pixels))
    darkest_flat = int(np.nanargmin(safe_pixels))
    brightest_y, brightest_x = np.unravel_index(brightest_flat, pixels.shape)
    darkest_y, darkest_x = np.unravel_index(darkest_flat, pixels.shape)
    file_info = image_path.stat()

    result: JsonDict = {
        "schema_version": 1,
        "ok": True,
        "status": "YASE BMP image export loaded successfully in Python",
        "image_path": str(image_path),
        "width_px": int(pixels.shape[1]),
        "height_px": int(pixels.shape[0]),
        "pixel_count": int(pixels.size),
        "finite_pixel_count": finite_count,
        "pixel_min": float(np.min(finite_pixels)),
        "pixel_max": float(np.max(finite_pixels)),
        "pixel_mean": float(np.mean(finite_pixels)),
        "pixel_stddev": float(np.std(finite_pixels)),
        "brightest_x_px": int(brightest_x),
        "brightest_y_px": int(brightest_y),
        "darkest_x_px": int(darkest_x),
        "darkest_y_px": int(darkest_y),
        "file_size_bytes": int(file_info.st_size),
        "file_mtime_ns": int(file_info.st_mtime_ns),
    }
    if image_info:
        result.update(image_info)
    return result
