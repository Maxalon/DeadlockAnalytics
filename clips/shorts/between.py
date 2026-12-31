"""The pictures between two pictures, for a frame or three the game failed to draw.

`between(a, b, n)` moves what is in `a` and `b` towards each other. Where that doesn't fit (the game's own
panels stand still in front of a moving world) the two are blended in place, so writing stays sharp.
Pictures are arrays of height x width x 3 bytes.
"""

from __future__ import annotations

import cv2
import numpy as np

PATCH = (25, 25)  # how large an area has to fit together


def apart(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return cv2.blur(cv2.absdiff(a, b).max(2).astype(np.float32), PATCH)


def flow(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Where everything in `a` has gone in `b`; measured at half size, which is as good and much faster."""
    h, w = a.shape[:2]
    small = [
        cv2.resize(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY), (w // 2, h // 2), interpolation=cv2.INTER_AREA) for p in (a, b)
    ]
    return cv2.resize(cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM).calc(*small, None), (w, h)) * 2


def between(a: np.ndarray, b: np.ndarray, n: int) -> list[np.ndarray]:
    there, back = flow(a, b), flow(b, a)
    y, x = np.mgrid[0 : a.shape[0], 0 : a.shape[1]].astype(np.float32)
    in_place = apart(a, b)

    def moved(picture, way, t):
        return cv2.remap(
            picture, x - t * way[..., 0], y - t * way[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )

    out = []
    for t in ((i + 1) / (n + 1) for i in range(n)):
        from_a, from_b = moved(a, there, t), moved(b, back, 1 - t)
        fits = cv2.blur(np.clip((in_place - apart(from_a, from_b)) / 4 + 0.5, 0, 1), (9, 9))[..., None]
        moving = cv2.addWeighted(from_a, 1 - t, from_b, t, 0)
        still = cv2.addWeighted(a, 1 - t, b, t, 0)
        out.append(np.round(moving * fits + still * (1 - fits)).astype(np.uint8))
    return out
