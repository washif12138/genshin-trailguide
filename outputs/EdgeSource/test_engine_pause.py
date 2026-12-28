"""用模拟播放器和地图驱动实际工作循环，覆盖暂停归属及续播。"""
from concurrent.futures import Future
from types import SimpleNamespace

import numpy as np
import pytest

import main
from pause_rules import Rule


class Pool:
    def __init__(self):
        self.far = False

    def submit(self, *_):
        task = Future()
        task.set_result(((55 if self.far else 2, 0, 12), [], None))
        return task


class Player:
    url = 'https://www.bilibili.com/video/BV13B4j6iEio/?p=1'

    def __init__(self):
        self.now = 0
        self.log = []
        self.s = dict(id=1, source='test', ok=True, paused=False, own=False,
                      seeking=False, slow=False, t=0, plays=0, seek=0)

    def set_default_timeout(self, t):
        pass

    def is_closed(self):
        return self.now >= 8

    def advance(self, dt):
        self.now += dt
        if not self.s['paused']:
            self.s['t'] += dt

    def wait_for_timeout(self, ms):
        self.advance(ms / 1000)

    def play(self):
        self.s.update(paused=False, own=False, plays=self.s['plays']+1, id=self.s['id']+1)

    def evaluate(self, js, args):
        assert js == main.JS
        action = args.get('action')
        if action:
            self.log.append((action, self.now))
            if action == 'pause':
                self.s.update(paused=True, own=True)
            if action == 'clear':
                self.s.update(own=False)
            if action in ('resume','play'):
                self.play()
        return self.s.copy()


@pytest.mark.parametrize('mode', ['remove', 'browser', 'hotkey', 'map_match', 'distance_off'])
def test_ownership_and_manual_playback(mode, monkeypatch):
    page = Player()
    pool = Pool()
    engine = main.Engine()
    engine.active = engine.auto = True
    engine.track = engine.align = False
    policy = 'map_match' if mode in ('map_match', 'distance_off') else 'manual'
    engine.rules = (Rule(('标记',), 0, 3, policy),)
    img = np.full((180,240,3), 100, np.uint8)
    monkeypatch.setattr(main,'clock',lambda: page.now)
    monkeypatch.setattr(main,'capture',lambda *_: (None, img, '模拟'))
    monkeypatch.setattr(main,'game_frame',lambda *_: ((1,0,0,1920,1080), img))
    monkeypatch.setattr(main.win,'GetForegroundWindow',lambda: 1)
    monkeypatch.setattr(main.win,'GetWindowText',lambda _: '模拟')
    monkeypatch.setattr(main.Captions,'tick',lambda *_: ('标记', None))
    acted = False

    def tick(ms):
        nonlocal acted
        page.advance(.1)
        if page.s['paused'] and not acted and page.now > .4:
            acted = True
            if mode == 'remove':
                engine.rules = ()
            elif mode == 'distance_off':
                engine.auto = False
                engine.q.put('distance')
            elif mode in ('browser','hotkey'):
                pool.far = True
                if mode == 'browser':
                    page.play()
                else:
                    engine.q.put('toggle')
        if page.now > 5:
            pool.far = False

    monkeypatch.setattr(engine, 'msleep', tick)
    engine.process(SimpleNamespace(pages=[page]), None, pool)
    actions = [action for action, _ in page.log]
    if mode == 'remove':
        assert actions == ['pause','clear']
        assert page.s['paused']
    elif mode in ('map_match', 'distance_off'):
        assert actions[:4] == ['pause','resume','pause','resume']
    else:
        assert actions == (['pause','play','pause'] if mode=='hotkey' else ['pause','pause'])
        assert page.log[-1][1] > 5
