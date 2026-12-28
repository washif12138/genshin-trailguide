import cv2 as cv
import numpy as np
import pytest

import assist
from assist import (DEFAULT_ENABLED, PromptActions, _BUBBLE, detect_prompts, load_enabled,
                    has_dialogue_panel, dialogue_option_bubbles, client_point, send_dialogue_sequence)


def key_frame(x, y, letter='F'):
    frame = np.full((1080, 1920, 3), 55, np.uint8)
    cv.rectangle(frame, (x-20, y-16), (x+20, y+16), (255,)*3, -1)
    ink = (44,)*3
    cv.rectangle(frame, (x-5, y-9), (x-2, y+8), ink, -1)
    cv.rectangle(frame, (x-5, y-9), (x+6, y-7), ink, -1)
    cv.rectangle(frame, (x-5, y-2), (x+4, y), ink, -1)
    if letter == 'E':
        cv.rectangle(frame, (x-5, y+6), (x+6, y+8), ink, -1)
    if letter == 'D':
        bubble = cv.cvtColor(_BUBBLE, cv.COLOR_GRAY2BGR)
        frame[y-16:y-16+bubble.shape[0], x+58:x+58+bubble.shape[1]] = bubble
    return frame


@pytest.mark.parametrize('x,y,expected', [
    (1118, 353, 'pickup'), (1118, 821, 'pickup'),
    (1230, 504, 'dialogue_f'), (1230, 816, 'dialogue_f'),
])
def test_entire_column_and_resolution(x, y, expected):
    frame = key_frame(x, y, 'D' if expected == 'dialogue_f' else 'F')
    for size in [(1920, 1080), (1280, 720), (2560, 1440)]:
        hits = detect_prompts(cv.resize(frame, size, interpolation=cv.INTER_AREA))
        assert [k for k, hit in hits.items() if hit and k != 'dialogue_panel'] == [expected]


def test_wrong_key_and_wrong_position_ignored():
    for frame in [key_frame(1118, 503, 'E'), key_frame(1230, 401), key_frame(1300, 630)]:
        assert not any(detect_prompts(frame).values())


def test_npc_interaction_f_is_excluded_from_pickup_and_auto_choice():
    # 入口 F 与右侧聊天气泡成对出现，必须排除，避免靠近 NPC 时误触交谈。
    assert detect_prompts(key_frame(1118, 539, 'D')) == {
        'pickup': False, 'dialogue_f': False, 'dialogue_panel': False, 'dialogue_skip': False,
    }


def test_real_user_selection_layout_is_dialogue_f_not_pickup():
    # 选项区的 F 与聊天气泡在右侧。自动选项已移除，组合快进才负责最后的 F。
    frame = key_frame(1230, 580, 'D')
    assert detect_prompts(frame) == {
        'pickup': False, 'dialogue_f': True, 'dialogue_panel': True, 'dialogue_skip': False,
    }
    actions = PromptActions()
    enabled = DEFAULT_ENABLED
    hits = detect_prompts(frame)
    assert actions.choose(hits, enabled, 1.0) is None
    assert actions.choose(hits, enabled, 1.1) is None


def test_option_panel_blocks_fast_dialogue_when_f_glyph_is_missed():
    frame = key_frame(1230, 580, 'D')
    hits = detect_prompts(frame)
    hits['dialogue_f'] = False
    hits['dialogue_skip'] = True
    actions = PromptActions()
    assert hits['dialogue_panel']
    assert actions.choose(hits, DEFAULT_ENABLED, 0.0) is None


def test_pickup_off_by_default_and_each_can_be_configured():
    class Settings:
        values = {}

        def value(self, key, default):
            return self.values.get(key, default)

    cfg = Settings()
    assert load_enabled(cfg) == ('dialogue_skip',)
    cfg.values['assist/pickup'] = 1
    cfg.values['assist/dialogue_skip'] = 0
    assert load_enabled(cfg) == ('pickup',)


def test_skip_markers_independently_and_disabled_play():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    cv.circle(frame, (71, 48), 20, (236,)*3, -1)
    cv.fillPoly(frame, [np.int32([(66,38),(66,58),(79,48)])], (62,)*3)
    assert detect_prompts(frame)['dialogue_skip']
    frame //= 2
    assert not detect_prompts(frame)['dialogue_skip']
    cv.polylines(frame, [np.int32([(960,1030),(974,1044),(960,1058),(946,1044)])],
                 True, (45,113,155), 2)
    cv.fillPoly(frame, [np.int32([(951,1049),(969,1049),(960,1058)])], (0,194,252))
    assert detect_prompts(frame)['dialogue_skip']


def test_skip_sequence_repeats_only_after_marker_transition():
    actions = PromptActions()
    skip = dict(pickup=False, dialogue_f=False, dialogue_panel=False, dialogue_skip=True)
    empty = dict(pickup=False, dialogue_f=False, dialogue_panel=False, dialogue_skip=False)
    enabled = actions.keys
    assert actions.choose(skip, enabled, 0) is None
    assert actions.choose(skip, enabled, .1) == 'dialogue_skip'
    actions.sent('dialogue_skip', .1)
    assert actions.choose(skip, enabled, .2) is None
    assert actions.choose(empty, enabled, .5) is None
    assert actions.choose(skip, enabled, .6) is None
    assert actions.choose(skip, enabled, .7) == 'dialogue_skip'


@pytest.mark.parametrize('target,vk', [('pickup', 70), ('dialogue_skip', None)])
def test_repeat_rate_and_release(target, vk):
    actions = PromptActions()
    empty = dict.fromkeys(actions.keys, False)
    hits = {**empty, target: True}
    assert actions.keys[target][0] == vk
    assert actions.choose(hits, actions.keys, 0) is None
    assert actions.choose(hits, actions.keys, .1) == target
    actions.sent(target, .1)
    assert actions.choose(hits, actions.keys, .15) is None
    assert actions.choose(hits, actions.keys, .5) == target
    assert actions.choose(empty, actions.keys, .5) is None


def test_dialogue_option_bubbles_are_sorted_and_last_is_selected_candidate():
    frame = key_frame(1230, 520, 'D')
    frame2 = key_frame(1230, 650, 'D')
    frame[650-20:650+21] = frame2[650-20:650+21]
    bubbles = dialogue_option_bubbles(frame)
    assert len(bubbles) == 2
    assert bubbles[0][1] < bubbles[1][1]


def test_client_point_scales_reference_coordinates(monkeypatch):
    monkeypatch.setattr(assist, 'bounds', lambda hwnd: (100, 200, 1280, 720))
    frame = np.zeros((720, 1280, 3), np.uint8)
    assert client_point(123, frame, (960, 540)) == (740, 560)


def test_dialogue_sequence_clicks_last_detected_option(monkeypatch):
    frame = key_frame(1230, 520, 'D')
    frame2 = key_frame(1230, 650, 'D')
    frame[630:671] = frame2[630:671]
    empty = np.zeros_like(frame)

    class Capture:
        def __init__(self): self.calls = 0
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def grab(self, box):
            self.calls += 1
            return frame if self.calls == 1 else empty

    cap = Capture()
    clicks = []
    monkeypatch.setattr(assist.mss, 'MSS', lambda: cap)
    monkeypatch.setattr(assist, 'foreground', lambda: 1)
    monkeypatch.setattr(assist, 'bounds', lambda hwnd: (0, 0, 1920, 1080))
    monkeypatch.setattr(assist, 'click_dialogue_option',
                        lambda hwnd, im, point: clicks.append(point) or True)
    monkeypatch.setattr(assist, 'send_key',
                        lambda *args: pytest.fail('the click closed the option panel'))
    monkeypatch.setattr(assist.time, 'sleep', lambda _: None)
    assert send_dialogue_sequence(1)
    assert clicks == [dialogue_option_bubbles(frame)[-1]]


def test_dialogue_sequence_fallback_uses_f_only_after_confirmed_option_click(monkeypatch):
    frame = key_frame(1230, 580, 'D')

    class Capture:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def grab(self, box): return frame

    clicks, keys = [], []
    monkeypatch.setattr(assist.mss, 'MSS', lambda: Capture())
    monkeypatch.setattr(assist, 'foreground', lambda: 1)
    monkeypatch.setattr(assist, 'bounds', lambda hwnd: (0, 0, 1920, 1080))
    monkeypatch.setattr(assist, 'click_dialogue_option',
                        lambda hwnd, im, point: clicks.append(point) or True)
    monkeypatch.setattr(assist, 'send_key',
                        lambda vk, hwnd: keys.append(vk) or True)
    assert send_dialogue_sequence(1)
    assert clicks == [dialogue_option_bubbles(frame)[-1]]
    assert keys == [70]

def test_escape_requires_continuous_foreground_hold():
    hold = assist.EscapeHold()
    assert not hold.update(10, True, 1)
    assert not hold.update(10, False, 2)
    assert not hold.update(10, True, 3)
    assert not hold.update(None, True, 4.9)
    assert not hold.update(10, True, 5)
    assert not hold.update(10, True, 6.99)
    assert hold.update(10, True, 7)
