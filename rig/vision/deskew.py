"""Straighten a photographed or scanned page before anything else looks at it.

A page shot on a phone is a degree or three off square. That is invisible to a
human and fatal to an XY-cut, which looks for whitespace bands that run clear
across the page -- tilt a page by two degrees and every gutter smears shut.
"""
from __future__ import annotations

import cv2
import numpy as np


def estimate_angle(gray: np.ndarray, limit: float = 12.0) -> float:
    """The rotation, in degrees, that would straighten this page.

    Note the sign: this is the *correction*, not the tilt. A page shot 1.6
    degrees counter-clockwise returns about -1.6, which is what you pass
    straight to `cv2.getRotationMatrix2D` to undo it.
    """
    edges = cv2.Canny(gray, 60, 180, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=120,
                            minLineLength=max(40, gray.shape[1] // 6), maxLineGap=12)
    if lines is None or len(lines) == 0:
        return 0.0
    # OpenCV 4 returns (N, 1, 4); OpenCV 5 returns (N, 4).
    segments = np.asarray(lines).reshape(-1, 4)
    angles = []
    for x1, y1, x2, y2 in segments:
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        a = (a + 90) % 180 - 90          # fold to [-90, 90)
        if abs(a) < limit:                # near-horizontal rules
            angles.append(a)
        elif abs(abs(a) - 90) < limit:    # near-vertical rules vote too
            angles.append(a - np.sign(a) * 90)
    if not angles:
        return 0.0
    return float(np.median(angles))


def deskew(img: np.ndarray, angle: float | None = None) -> tuple[np.ndarray, float]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    a = estimate_angle(gray) if angle is None else angle
    if abs(a) < 0.15:
        return img, 0.0
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
    border = (255, 255, 255) if img.ndim == 3 else 255
    out = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=border)
    return out, round(a, 3)
