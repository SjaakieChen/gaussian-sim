"""Camera abstraction for the autofocus UI: move camera Z, grab an image.

This SUB is intentionally standalone (no wiring into cleanroom_workflow.py
or an .xseq sequence yet -- see the package README). On a developer machine
there is no TestMaster/YASE hardware to talk to, so ``SimulatedCameraInterface``
is what the UI runs against by default: it takes one real, already-sharp
sample image and synthetically blurs it based on simulated distance from a
hidden "true focus" Z, so the hill-climb loop and UI can be exercised
end-to-end without a rig. It is clearly labeled SIMULATED wherever the UI
surfaces it.

``RealCameraInterface`` is the seam for later hardware integration. It is
deliberately left unimplemented rather than guessed: the actual move/grab
calling convention on this rig goes through YASE's own native statement
library from inside an .xseq (see how cleanroom_manual_save.py's docstring
notes it "has no hardware API and never returns a movement target" --
moves are issued by the sequence itself, not by arbitrary Python). Wiring
this up for real needs someone who can see that statement library, or the
.xseq's own move step exposed to Python in some other way; guessing at
Library/Statement names here would be worse than leaving it unimplemented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import cv2
import numpy as np


class CameraInterface(Protocol):
    """Everything the autofocus UI needs from a camera: move Z, grab a frame."""

    def move_camera_z_um(self, delta_um: float) -> float:
        """Move the camera Z axis by ``delta_um`` (signed) and return the new Z."""
        ...

    def grab_image(self) -> np.ndarray:
        """Return the current frame as a float64 grayscale array."""
        ...

    def current_z_um(self) -> float:
        """Return the current camera Z without moving."""
        ...


class SimulatedCameraInterface:
    """Dev/no-hardware stand-in. NOT real data -- see module docstring.

    Blurs ``sharp_image`` with a Gaussian whose sigma grows with distance
    from ``true_focus_z_um``, so moving toward focus visibly sharpens the
    image and moving away visibly softens it, exactly like a real defocus
    sweep would, without requiring the actual rig.
    """

    def __init__(
        self,
        sharp_image: np.ndarray,
        *,
        start_z_um: float = -250.0,
        true_focus_z_um: float = 0.0,
        blur_per_um: float = 0.06,
        max_sigma: float = 18.0,
    ) -> None:
        if sharp_image.ndim != 2:
            raise ValueError(f"expected a 2D grayscale image, got shape {sharp_image.shape}")
        self.sharp_image = sharp_image
        self.true_focus_z_um = true_focus_z_um
        self.blur_per_um = blur_per_um
        self.max_sigma = max_sigma
        self._z_um = start_z_um

    def move_camera_z_um(self, delta_um: float) -> float:
        self._z_um += delta_um
        return self._z_um

    def current_z_um(self) -> float:
        return self._z_um

    def grab_image(self) -> np.ndarray:
        sigma = min(self.max_sigma, abs(self._z_um - self.true_focus_z_um) * self.blur_per_um)
        if sigma < 0.15:
            return self.sharp_image.copy()
        return cv2.GaussianBlur(self.sharp_image, (0, 0), sigmaX=sigma)


def load_simulated_camera(
    sharp_image_path: str | Path, **kwargs: float
) -> SimulatedCameraInterface:
    """Convenience constructor: load a grayscale image file and wrap it."""

    image = cv2.imread(str(sharp_image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"could not read image: {sharp_image_path}")
    return SimulatedCameraInterface(image.astype(np.float64, copy=False), **kwargs)


class RealCameraInterface:
    """Not implemented -- future hardware-integration seam. See module docstring."""

    def move_camera_z_um(self, delta_um: float) -> float:
        raise NotImplementedError(
            "RealCameraInterface is not wired up yet -- this SUB is standalone/simulated "
            "for now. See camera_interface.py's module docstring."
        )

    def grab_image(self) -> np.ndarray:
        raise NotImplementedError(
            "RealCameraInterface is not wired up yet -- this SUB is standalone/simulated "
            "for now. See camera_interface.py's module docstring."
        )

    def current_z_um(self) -> float:
        raise NotImplementedError(
            "RealCameraInterface is not wired up yet -- this SUB is standalone/simulated "
            "for now. See camera_interface.py's module docstring."
        )
