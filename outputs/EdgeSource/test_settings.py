"""使用临时配置和离屏 Qt 界面，不启动浏览器或发送按键。"""
import os
import json
import pytest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
import main
import assist


@pytest.fixture(scope='module')
def app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    return QApplication.instance() or QApplication([])


def test_settings_roundtrip(app, monkeypatch, tmp_path):
    cfg = QSettings(str(tmp_path / 'test.ini'), QSettings.IniFormat)
    cfg.setValue('tpBox', 1)
    cfg.setValue('zhenshouPause', 1)
    monkeypatch.setattr(main, 'QSettings', lambda *args: cfg)
    monkeypatch.setattr(assist.Watch, 'start', lambda self: None)
    window = main.Window()
    try:
        assert window.engine.rules == ()
        assert window.assist.watch.enabled == ('dialogue_skip',)
        window.assist.switches['pickup'].setChecked(True)
        window.assist.off()
        assert assist.load_enabled(cfg) == ()
        assert window.menu.count() == window.tabs.count() == 9
        for index in range(window.menu.count()):
            window.menu.setCurrentRow(index)
            assert window.tabs.currentIndex() == index
        assert window.menu.item(4).text() == '暂停设置'
        window.menu.setCurrentRow(4)
        window.pausePages.helpButton.click()
        assert window.pausePages.currentIndex() == 1
        from pause_rules import parse_group
        data = json.loads(window.pausePages.example.toPlainText())
        assert [r.resume for r in parse_group(data).rules] == ['map_match', 'manual']
        assert window.engine.rules == ()
        window.pausePages.backButton.click()
        assert window.pausePages.currentIndex() == 0
        panel = window.rulePanel
        files = []
        for index in (1, 2):
            path = tmp_path / f'{index}.json'
            row = dict(keywords=['小地图'], delay=index, cooldown=5, resume='manual')
            path.write_text(json.dumps(dict(name=str(index), version=1, rules=[row])),
                            encoding='utf-8-sig')
            files.append(str(path))
        monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *a: (files, ''))
        panel.load_files()
        assert len(window.engine.rules) == 2
        window.check.setChecked(True)
        window.subtitlePause.setChecked(False)
        assert window.engine.auto and not window.engine.rules
        window.check.setChecked(False)
        window.subtitlePause.setChecked(True)
        assert not window.engine.auto and len(window.engine.rules) == 2
        panel.items.item(0).setCheckState(Qt.Unchecked)
        assert [r.delay for r in window.engine.rules] == [2]
        saved = tmp_path / 'export.json'
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(saved), ''))
        panel.save_file()
        assert json.loads(saved.read_text(encoding='utf-8'))['rules'] == [row]
        cfg.sync()
        restored = main.RulePanel(QSettings(cfg.fileName(), QSettings.IniFormat))
        assert restored.publish() == window.engine.rules
        monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
        panel.remove_group()
        assert not window.engine.rules
        assert path.exists()
        window.track.setChecked(False)
        assert window.turn.isEnabled() and window.engine.turn and not window.engine.track
    finally:
        window.close()


def test_turn_hud_with_only_turn_switch_enabled(app, monkeypatch, tmp_path):
    import navigation
    from hud import PRESETS
    from test_navigation import guide_pair
    from test_engine_pause import Player
    from types import SimpleNamespace
    from concurrent.futures import Future

    class Immediate:
        def submit(self, fn, *args):
            result = Future()
            result.set_result(fn(*args))
            return result

    cfg = QSettings(str(tmp_path / 'turn.ini'), QSettings.IniFormat)
    cfg.setValue('track', 0)
    cfg.setValue('turn', 1)
    cfg.setValue('alignBox', 0)
    monkeypatch.setattr(main, 'QSettings', lambda *args: cfg)
    monkeypatch.setattr(assist.Watch, 'start', lambda self: None)
    monkeypatch.setattr(main.win, 'GetForegroundWindow', lambda: 1)
    monkeypatch.setattr(main.win, 'GetWindowText', lambda _: '模拟')
    monkeypatch.setattr(main, 'logical_rect', lambda rect: rect)
    monkeypatch.setattr(main, 'keep_topmost', lambda _: True)
    monkeypatch.setattr(navigation, 'keep_topmost', lambda _: True)
    page = Player()
    monkeypatch.setattr(main, 'clock', lambda: page.now)
    game, video = guide_pair(15,80)
    rect = (1,0,0,1920,1080)
    monkeypatch.setattr(main, 'game_frame', lambda _: (rect,game))
    monkeypatch.setattr(main, 'capture', lambda *_: (None,video,'模拟'))
    monkeypatch.setattr(main.Captions, 'tick', lambda *_: ('',None))
    window = main.Window()
    try:
        engine = window.engine
        engine.active = True
        assert tuple(map(tuple,engine.boxes)) == PRESETS
        monkeypatch.setattr(engine, 'msleep', lambda _: page.advance(.1))
        monkeypatch.setattr(page, 'is_closed', lambda: page.now >= 1.2)
        engine.process(SimpleNamespace(pages=[page]), None, Immediate())
        assert window.beacon.isVisible()
        assert window.beacon.text == '右转 65°'
        assert window.beacon.x() > 960
        assert '右转' in window.angleInfo.text()
        assert '右转' in window.overlay.text()
        window.paintMap(rect,(0,0,[],None,None))
        assert not window.beacon.isVisible()
        assert '等待视频白扇' in window.angleInfo.text()
        window.updateView(rect,None,0,page.now)
        assert '等待游戏白扇' in window.angleInfo.text()
        window.paintMap(rect,(36,0,[],None,None))
        assert not window.beacon.isVisible()
    finally:
        window.close()
