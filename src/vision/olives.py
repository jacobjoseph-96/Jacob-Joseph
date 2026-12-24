"""Finds olives in a stereo pair by colour and shape and measures where they are."""

from dataclasses import dataclass
from math import hypot

import cv2
import numpy as np

# HSV ranges, hue 0..179. Every colour has a second range for its pale, bright highlight.
# Young leaves are as green as olives, so colour alone is not enough.
GREEN = [((27, 80, 30), (40, 255, 255)), ((27, 25, 140), (40, 255, 255))]
WARM = [((0, 80, 30), (20, 255, 255)), ((165, 80, 30), (179, 255, 255)), ((0, 25, 150), (12, 255, 255))]

STEM_DISC = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))    # wider than any stem
MIN_AREA = 700            # pixels, smaller spots are too far away to matter
MAX_AXIS_RATIO = 1.60     # an olive is about 1.4 times as long as wide, a leaf 4 times
MIN_SOLIDITY = 0.96       # area of the spot / area of its convex hull
TRIM = 0.7                # share of the widest radius, more would cut the tips of the olive
MAX_MISFIT = 0.025        # mean gap between outline and ellipse, as a share of the radius
OLIVE_WIDTH = (18, 30)    # mm, a pair that gives another size is not one olive
MAX_ROW_OFFSET = 4        # pixels, in rectified pictures both views share the same row
MAX_SIZE_CHANGE = 0.10    # an olive looks almost equally large in both pictures


@dataclass(frozen=True)
class Camera:
    focal: float = 800
    baseline: float = 50
    cx: float = 640
    cy: float = 360


@dataclass(frozen=True)
class Blob:
    """An ellipse in a picture: centre, short axis, long axis (pixels), angle (degrees)."""
    u: float
    v: float
    w: float
    h: float
    angle: float


@dataclass(frozen=True)
class Rejected:
    blob: Blob
    reason: str    # "colour" or "shape"


@dataclass(frozen=True)
class Olive:
    left: Blob
    right: Blob
    disparity: float
    camera: tuple[float, float, float]    # mm, seen from the left camera
    distance: float


def colour_mask(hsv, ranges):
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in ranges:
        mask |= cv2.inRange(hsv, low, high)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))    # noise holes
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, STEM_DISC)                     # stems, twigs


def contours_of(mask):
    found, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    return [c for c in found if cv2.contourArea(c) >= MIN_AREA]


def cut_off_thin_parts(contour):
    """A leaf or stem that touches an olive has the same colour, but it is thinner.
    Shrink the spot by most of its widest radius, then grow it back: thin parts are gone."""
    x, y, w, h = cv2.boundingRect(contour)
    spot = np.zeros((h + 2, w + 2), np.uint8)
    cv2.drawContours(spot, [contour], -1, 1, cv2.FILLED, offset=(1 - x, 1 - y))
    depth = cv2.distanceTransform(spot, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    radius = TRIM * depth.max()
    outside_core = (depth <= radius).astype(np.uint8)
    grown = cv2.distanceTransform(outside_core, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) < radius
    return [c + (x - 1, y - 1) for c in contours_of(grown.astype(np.uint8))]


def has_olive_shape(contour):
    centre, (w, h), angle = cv2.fitEllipse(contour)
    solidity = cv2.contourArea(contour) / cv2.contourArea(cv2.convexHull(contour))
    # Turn and stretch the outline: if it is an ellipse, every point now has radius 1.
    x, y = (contour[:, 0] - centre).T
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    radius = np.hypot((x * c + y * s) / (w / 2), (y * c - x * s) / (h / 2))
    misfit = abs(radius - 1).mean()
    return (max(w, h) < MAX_AXIS_RATIO * min(w, h)    # leaves are long and thin
            and solidity > MIN_SOLIDITY               # no notches or bites
            and misfit < MAX_MISFIT)                  # the outline fills its ellipse


def find(image):
    """Olive shaped green spots, and what was rejected with the reason."""
    hsv = cv2.cvtColor(cv2.GaussianBlur(image, (5, 5), 0), cv2.COLOR_BGR2HSV)
    olives, rejected = [], []
    for ranges, right_colour in ((GREEN, True), (WARM, False)):
        for spot in contours_of(colour_mask(hsv, ranges)):
            for contour in cut_off_thin_parts(spot):
                (u, v), (w, h), angle = cv2.fitEllipse(contour)
                blob = Blob(u, v, w + 1, h + 1, angle)    # the contour runs through pixel centres
                olive_shape = has_olive_shape(contour)
                if right_colour and olive_shape:
                    olives.append(blob)
                elif right_colour:
                    rejected.append(Rejected(blob, "shape"))
                elif olive_shape:
                    rejected.append(Rejected(blob, "colour"))
    return olives, rejected


def locate(left, right, camera):
    disparity = left.u - right.u
    # A point in front of both cameras always moves to the left.
    if disparity <= 0:
        return None
    z = camera.focal * camera.baseline / disparity
    x = (left.u - camera.cx) * z / camera.focal
    y = (left.v - camera.cy) * z / camera.focal
    distance = hypot(x, y, z)
    return Olive(left, right, disparity, (x, y, z), distance)


def mismatch(left, right):
    """0 for a perfect pair, None if the two spots cannot be the same olive."""
    row = abs(left.v - right.v) / MAX_ROW_OFFSET
    width = abs(left.w - right.w) / max(left.w, right.w) / MAX_SIZE_CHANGE
    height = abs(left.h - right.h) / max(left.h, right.h) / MAX_SIZE_CHANGE
    return row + width + height if max(row, width, height) < 1 else None


def match(lefts, rights, camera):
    """Pairs each olive once, best pair first. Nearest olive comes first in the result."""
    pairs = []
    for left in lefts:
        for right in rights:
            cost, olive = mismatch(left, right), locate(left, right, camera)
            if cost is None or olive is None:
                continue
            # A wrong pair gives a wrong depth, and then the olive would have an impossible size.
            width = left.w * olive.camera[2] / camera.focal
            if OLIVE_WIDTH[0] < width < OLIVE_WIDTH[1]:
                pairs.append((cost, olive))
    olives, used = [], set()
    for _, olive in sorted(pairs, key=lambda pair: pair[0]):
        if olive.left not in used and olive.right not in used:
            used |= {olive.left, olive.right}
            olives.append(olive)
    return sorted(olives, key=lambda olive: olive.distance)


def detect(left_image, right_image, camera=Camera()):
    """Returns the olives, nearest first, and what was rejected in the left picture."""
    lefts, rejected = find(left_image)
    rights, _ = find(right_image)
    return match(lefts, rights, camera), rejected
