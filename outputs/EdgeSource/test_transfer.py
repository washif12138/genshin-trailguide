"""字幕导入、共享冷却和手动保护回归测试。"""
import json
import pytest

from pause_rules import PauseController, parse_group, Rule, match_rule

MAP = Rule(('传送到','传送点'), 5, 15, 'map_match')
STOP = Rule(('镇守',), 0, 3, 'manual')
RULES = (MAP, STOP)
NEAR = (4, 1, 12)
FAR = (61, 5, 13)


def state(t, paused=False, own=False, plays=0, seek=0):
    return dict(t=t, paused=paused, own=own, plays=plays, seek=seek)


def test_no_builtins_and_longest_match():
    p = PauseController()
    assert p.observe(state(0), '传送到镇守', (), True) is None
    assert p.pending is None
    assert p.observe(state(1), '镇守传 送 点', RULES, True) is None
    assert p.pending == MAP
    assert p.observe(state(5.99), '', RULES, True) is None
    assert p.observe(state(6), '', RULES, True) == MAP
    alternate = Rule(('传送',), 5, 0, 'manual')
    assert match_rule((MAP, alternate), '传送点') == alternate


def test_pause_ownership_and_shared_cooldown():
    p = PauseController()
    p.observe(state(1), '传送到', RULES, True)
    p.paused_by_rule(MAP, state(6, True, True))
    for valid in [True, False, True, True]:
        assert p.command(FAR, valid, 'resume') is None
    assert p.command(FAR, True, None) == 'resume'
    p.cancel()
    p.record(state(6.1, plays=1))
    assert not p.observe(state(20.9, plays=1), '镇守', RULES, True)
    assert not p.protected
    assert p.observe(state(21, plays=1), '镇守', RULES, True) == STOP
    p.paused_by_rule(STOP, state(21, True, True, 1))
    for _ in range(5):
        assert not p.command(NEAR, True, 'resume')
    assert p.cooldown_until == 24


def test_backward_clears_global_cooldown_and_pending():
    p = PauseController()
    p.cooldown_until = 60
    p.observe(state(30), '', RULES, True)
    assert p.observe(state(25, seek=1), '镇守', RULES, True) == STOP
    p.cancel()
    p.observe(state(32, seek=1), '传送到', RULES, True)
    assert p.pending == MAP
    assert not p.observe(state(23, seek=2), '', RULES, True)
    assert not p.pending


def test_manual_resume_until_three_near_samples():
    p = PauseController()
    p.observe(state(0), '镇守', RULES, True)
    p.paused_by_rule(STOP, state(0, True, True))
    assert not p.observe(state(.3, plays=1), '镇守', RULES, True)
    assert p.protected and not p.held
    for now in (20, 100, 200):
        assert p.command(FAR, True, 'pause') is None
        assert p.observe(state(now, plays=1), '镇守', RULES, True) is None
    for valid in [True, True, False, True, True]:
        assert p.command(NEAR, valid, 'slow') is None
        assert p.protected
    assert not p.command(NEAR, True, 'slow')
    assert not p.protected
    assert p.observe(state(201, plays=1), '镇守', RULES, True) == STOP


def test_manual_pause_then_play_between_polls():
    p = PauseController()
    p.observe(state(4), '传送点', RULES, True)
    assert p.observe(state(12, plays=1), '镇守', RULES, True) is None
    assert p.protected and p.pending is None
    assert not p.observe(state(15, plays=1), '镇守', RULES, False)
    assert not p.protected


def test_pending_cancelled_on_pause_seek_or_disable():
    for s, rules in [(state(13,True), RULES), (state(20,seek=1),RULES), (state(14), (STOP,))]:
        p = PauseController()
        p.observe(state(11),'传送到',RULES,True)
        assert p.pending
        assert not p.observe(s,'',rules,True)
        assert p.pending is None


def test_zero_cooldown_allows_same_line_again():
    p = PauseController()
    rule = Rule(('口令',), 0, 0, 'map_match')
    assert p.observe(state(1), '口令', (rule,), True) == rule
    p.paused_by_rule(rule, state(1,True,True))
    p.cancel()
    p.record(state(1.1, plays=1))
    assert p.observe(state(1.2, plays=1),'口令',(rule,),True) == rule


def test_import_roundtrip():
    data = dict(name='采集', version=1, rules=[dict(
        keywords=['果实'], delay=.5, cooldown=5, resume='manual')])
    group = parse_group(data)
    assert json.loads(group.export()) == data


@pytest.mark.parametrize('change', [
    dict(keywords=[' ']), dict(keywords='a'), dict(delay=True), dict(delay=-1),
    dict(cooldown=float('nan')), dict(cooldown=float('inf')), dict(resume='other')])
def test_reject_invalid_rule(change):
    row = dict(keywords=['a'], delay=0, cooldown=2, resume='manual')
    with pytest.raises(ValueError):
        parse_group(dict(name='x', version=1, rules=[row | change]))
