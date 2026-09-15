"""Compatible focus API combining pure metrics with explicit file readers."""
from __future__ import annotations

from cleanroom.domain.focus_metrics import *
from cleanroom.services.vision.focus_io import load_manual_circle, read_grayscale_image
