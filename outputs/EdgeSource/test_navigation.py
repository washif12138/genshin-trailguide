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

def test_turn_filter_and_shortest_direction():
    from navigation import TurnFilter, turn_vector
    f = TurnFilter()
    assert f.update((math.radians(350), .9, math.radians(9)), 0) is None
    target = f.update((math.radians(352), .9, math.radians(9)), .18)
    assert error(target, 0) < 1
    assert turn_vector(math.radians(40), .9, target)[1] == '左转 40°'
    assert turn_vector(math.radians(320), .9, target)[1] == '右转 40°'
    assert turn_vector(math.pi, .9, target)[1] == '回头 180°'
    assert turn_vector(0, .9, target)[1] == '已对齐'
    assert turn_vector(None, 0, target) is None
    assert turn_vector(0, .2, target) is None
    assert f.update((math.pi, 1, 0), .33) is None
    assert f.update((math.pi, .2, 0), .49) is None
    assert f.update(None, .7) is None
    assert f.update((math.pi, 1, 0), 1.5) is None


def test_rotation_sign_with_real_matcher_and_compressed_fans():
    from core import Matcher
    from main import analyse
    from hud import Trail
    rng = np.random.default_rng(10)
    base = frame(40, size=256)
    noise = cv.GaussianBlur(rng.normal(0, 37, base.shape[:2]), (5,5), 1.1)
    base = np.clip(base.astype(float) + noise[:,:,None], 0, 255).astype('uint8')
    video = cv.imdecode(cv.imencode('.jpg',base,[cv.IMWRITE_JPEG_QUALITY,83])[1],1)
    game = cv.warpAffine(base,cv.getRotationMatrix2D((128,128),-30,1),(256,256))
    result, path, target = analyse(Matcher(),Trail(),game,video,3,(video,BOX))
    assert result and path and target
    angle, quality, rotation = target
    assert error(rotation, 30) < 2
    assert error(angle+rotation, 70) < 6
    assert quality > .45


def guide_pair(game_degrees, video_degrees):
    # 保持地形相同，在游戏与视频中转动白扇，并按默认框裁切视频。
    rng = np.random.default_rng(15)
    noise = cv.GaussianBlur(rng.normal(0, 48, (352,352)), (5,5), 1.05)
    def image(angle, box, w, h):
        terrain = frame(angle, size=352).astype(float) + noise[:,:,None]
        terrain = np.clip(terrain,0,255).astype(np.uint8)
        u,v,r = box
        scale = w*r/176
        m = np.float32([[scale,0,u*w-w*r],[0,scale,v*h-w*r]])
        return cv.warpAffine(terrain,m,(w,h),borderMode=cv.BORDER_REPLICATE)
    game = image(game_degrees, PRESETS[0], 499, 389)
    video = image(video_degrees, PRESETS[1], 291, 226)
    return game, cv.imdecode(cv.imencode('.jpg',video,[cv.IMWRITE_JPEG_QUALITY,87])[1],1)


def test_default_video_crop_and_camera_directions():
    from main import analyse
    from core import Matcher
    from hud import crop, Trail
    from navigation import TurnFilter, turn_vector, in_turn_range
    assert in_turn_range((12, 0)) and not in_turn_range((13, 0))
    assert not in_turn_range((None, None))
    for a, b, expected in [(15,80,'右转 65°'), (315,200,'左转 115°')]:
        game, video = guide_pair(a, b)
        result, _, target = analyse(Matcher(), Trail(), crop(game, PRESETS[0]),
                                    crop(video, PRESETS[1]), 1, (video, PRESETS[1]))
        assert in_turn_range(result) and target
        f = TurnFilter()
        assert f.update(target, 0) is None
        hint = turn_vector(*bearing(game, PRESETS[0]), f.update(target, .2))
        assert hint[1] == expected


def test_clipped_edges_alone_cannot_supply_white_fan():
    im = np.full((226, 291, 3), 155, np.uint8)
    for box in [PRESETS[1], (.5,.8,.6), (.9,.9,.5)]:
        assert bearing(im, box) == (None, 0.)
