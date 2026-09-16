"""Retain camera images with byte and source identity checks."""
from __future__ import annotations

from typing import Any

import hashlib
from pathlib import Path
import uuid

def archive_camera_image(image_path, archive_directory, *, expected_sha256=None):
    """Retain the real camera transfer file before its next use overwrites it.

    Short unique names belong to the caller's run directory. Both the copied
    bytes and the transfer file are checked before the archive is returned.
    Later camera captures may safely reuse the original transfer filename.
    """
    source = Path(image_path)
    contents = source.read_bytes()
    digest = hashlib.sha256(contents).hexdigest()
    if expected_sha256 and digest != expected_sha256:
        raise ValueError("Capture image changed before it could be retained")
    directory = Path(archive_directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    if suffix not in {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        suffix = ".image"
    destination = directory / ("f" + uuid.uuid4().hex[:16] + suffix)
    created = False
    try:
        with destination.open("xb") as stream:
            created = True
            stream.write(contents)
        if (hashlib.sha256(destination.read_bytes()).hexdigest() != digest or
                hashlib.sha256(source.read_bytes()).hexdigest() != digest):
            raise ValueError("Capture image changed while it was being retained")
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    return {"image_path": str(destination), "image_sha256": digest}


def read_gray(path: Path | str) -> Any:
    import cv2

    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"could not read grayscale optical image {path}")
    return image
