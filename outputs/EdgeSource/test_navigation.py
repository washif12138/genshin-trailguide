import math

import cv2 as cv
import numpy as np

from hud import PRESETS
from navigation import HeadingFilter, bearing, default_box, scale_rect, vector


def frame(degrees=None, size=212, arrow=90, box=(.5, .5, .5)):
    # 保持地形及箭头静止，仅移动白色视场。中心和扇形半径按 UI 缩放。
    h, w = (389, 499) if box == PRESETS[0] else (size, size)
    cx, cy, r = round(w * box[0]), round(h * box[1]), round(w * box[2])
    y, x = np.ogrid[-cy:h-cy, -cx:w-cx]
    radius = np.hypot(x, y) / r
    image = np.full((h, w, 3), (74, 130, 88), np.uint8)
    image[x + 2*y > .34*r] = (126, 95, 30)
    cv.line(image, (cx-r, cy+r//2), (cx+r, cy-r//9), (110, 142, 166), max(2,r//18))
    if degrees is not None:
        direction = np.degrees(np.arctan2(x, -y))
        inside = np.abs((direction - degrees + 180) % 360 - 180) < 45
        opacity = (inside * np.clip(.42 - .55 * radius, 0, 1))[:, :, None]
        image = (image + (255 - image)*opacity).astype(np.uint8)
    shape = np.float32([(0, -.13), (.1, .08), (0, .05), (-.1, .08)])
    matrix = cv.getRotationMatrix2D((0, 0), -arrow, r)
    points = np.rint(shape @ matrix[:, :2].T + (cx, cy)).astype(np.int32)
    cv.fillPoly(image, [points], (225, 220, 40))
    return image


def error(rad, degrees):
    return abs((math.degrees(rad) - degrees + 180) % 360 - 180)


BOX = (.5, .5, .5)


def test_rotating_fan_over_fixed_map_and_arrow():
    for size in (144, 212, 284):
        for degrees in range(0, 360, 15):
            angle, confidence = bearing(frame(degrees, size), BOX)
            assert angle is not None and confidence >= .32, (size, degrees)
            assert error(angle, degrees) < 6


def test_arrow_rotation_does_not_change_camera_bearing_in_full_capture():
    for arrow in range(0, 360, 45):
        angle, _ = bearing(frame(215, arrow=arrow, box=PRESETS[0]), PRESETS[0])
        assert error(angle, 215) < 5


def test_arrow_only_no_fan_or_lost_fan_hides_beacon():
    tracker = HeadingFilter()
    assert tracker.update(frame(20), BOX)[0] is not None
    assert tracker.update(frame(), BOX) == (None, 0.)
    assert bearing(np.zeros((212, 212, 3), np.uint8), BOX) == (None, 0.)
    assert vector((24, 0, [], None, None, 0.)) is None
    assert vector((24, 0, [], None, math.pi / 2, .1)) is None
    assert vector((None, None, [], 45, None, 0.)) is None


def test_fast_pan_and_wrap_across_north():
    tracker = HeadingFilter()
    for degrees in (355, 359, 2, 5, 100, 280, 60):
        angle, _ = tracker.update(frame(degrees), BOX)
        assert error(angle, degrees) < 6


def test_beacon_rotates_opposite_camera_for_fixed_target_and_caption():
    for degrees in (0, 90, 180, 270):
        heading = math.radians(degrees)
        relative = vector((24, 0, [], None, heading, .9))
        assert error(relative[0], 90-degrees) < .01
        assert relative[1] == '跟随'
        cue = vector((None, None, [], 135, heading, .9))
        assert error(cue[0], 135-degrees) < .01
        path = vector((24, 0, [(1, 0, -28)], None, heading, .9))
        assert error(path[0], -degrees) < .01
    assert vector((2, 2, [], None, None, 0.))[1] == '已跟上'


def test_calibrated_geometry():
    assert default_box(1920, 1080) == PRESETS[0]
    assert scale_rect((1, 125, 50, 1000, 900), (0, 0, 1920, 1080), (0, 0), 1.25) == (1, 100, 40, 800, 720)
