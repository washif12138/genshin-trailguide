import base64
import cv2 as cv
import numpy as np

from captions import key_for
from playback import Parts, PAGES, QUERY, capture


def encoded(image):
    return base64.b64encode(cv.imencode('.jpg', image)[1]).decode()


def test_capture_uses_separate_popup_and_map_frames():
    full = np.full((125, 200, 3), (20, 110, 210), np.uint8)
    roi = np.full((72, 208, 3), (110, 210, 20), np.uint8)

    class Page:
        def evaluate(self, *_):
            return [encoded(full), encoded(roi)]

    popup, minimap, method = capture(
        Page(), {'x': 0, 'y': 0, 'w': 320, 'h': 200}, 200, True
    )
    assert popup.shape == full.shape
    assert minimap.shape == roi.shape
    assert method == '视频直采'


def test_capture_falls_back_when_direct_frame_unavailable():
    image = np.full((200, 320, 3), 100, np.uint8)

    class Page:
        def evaluate(self, *_):
            return None

        def screenshot(self, **kwargs):
            assert kwargs['type'] == 'jpeg'
            return cv.imencode('.jpg', image)[1].tobytes()

    popup, minimap, method = capture(
        Page(), {'x': 0, 'y': 0, 'w': 320, 'h': 200}, 180, True
    )
    assert popup.shape[1] == 180
    assert minimap.shape == (72, 83, 3)
    assert method == '兼容截图'


def test_finished_part_advances_only_once_and_last_part_stops():
    class Page:
        url = 'https://www.bilibili.com/video/BV13B4j6iEio/?p=1'

        def __init__(self):
            self.visited = []

        def evaluate(self, script, *_):
            assert script in (PAGES, QUERY)
            return [1, 2]

        def goto(self, url, **_):
            self.visited.append(url)

    page = Page()
    parts = Parts()
    state = {'id': 'stable', 'ended': True}
    assert parts.advance(page, state, 0, lambda: state, lambda: True)
    parts.advance(page, state, 2, lambda: state, lambda: True)
    assert len(page.visited) == 1
    assert '/?p=2' in page.visited[0]
    assert key_for(page.visited[0]) == ('BV13B4j6iEio', 2)

    page.url = page.visited[0]
    parts = Parts()
    parts.advance(page, state, 0, lambda: state, lambda: True)
    assert parts.advance(page, state, 2, lambda: state, lambda: True) == '已播完最后一 P'
    assert parts.advance(page, state, 300, lambda: state, lambda: True) == '已播完最后一 P'

