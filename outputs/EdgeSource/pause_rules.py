"""字幕规则与播放状态。所有时间都使用播放器的秒数。"""
from dataclasses import dataclass, asdict
import json

from core import caught_up


@dataclass(frozen=True)
class Rule:
    keywords: tuple[str, ...]
    delay: float
    cooldown: float
    resume: str


@dataclass(frozen=True)
class Group:
    name: str
    rules: tuple[Rule, ...]
    version: int = 1

    def export(self):
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)


def compact(s):
    return ''.join(s.split())


def parse_group(data):
    if not isinstance(data, dict):
        raise ValueError('根节点应为 JSON 对象')
    if type(data.get('version')) is not int or data['version'] != 1:
        raise ValueError('version 必须为 1')
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('请填写规则组名称 name')
    rows = data.get('rules')
    if not isinstance(rows, list) or not rows:
        raise ValueError('rules 应为非空数组')
    rules = []
    for i, row in enumerate(rows, 1):
        prefix = f'第 {i} 条规则的 '
        if not isinstance(row, dict):
            raise ValueError(f'第 {i} 条规则必须是对象')
        keys = row.get('keywords')
        if not isinstance(keys, list) or not keys or any(
                not isinstance(k, str) or not compact(k) for k in keys):
            raise ValueError(prefix + 'keywords 应为非空字符串数组')
        for key in ('delay', 'cooldown'):
            n = row.get(key)
            if type(n) not in (float, int) or not 0 <= n <= 1e12:
                raise ValueError(prefix + key + ' 应为非负的秒数')
        if row.get('resume') not in ('manual', 'map_match'):
            raise ValueError(prefix + 'resume 应为 manual 或 map_match')
        rules.append(Rule(tuple(k.strip() for k in keys), row['delay'],
                          row['cooldown'], row['resume']))
    return Group(name.strip(), tuple(rules))


def match_rule(rules, text):
    line = compact(text)
    if not line:
        return None
    matches = (r for r in rules if any(compact(k) in line for k in r.keywords))
    return max(matches, key=lambda r: (r.delay, r.resume == 'manual'), default=None)


class PauseController:
    """单个播放分 P 的暂停状态。只在视频工作线程中使用。"""
    def __init__(self):
        self.last_time = None
        self.last_paused = None
        self.plays = None
        self.seek = None
        self.rules = ()
        self.protected = False
        self.cooldown_until = 0
        self.cancel()

    def cancel(self):
        self.pending = None
        self.due = None
        self.held = None
        self.count = 0

    def manual_resume(self):
        self.cancel()
        self.protected = True

    def record(self, s):
        self.last_time = s['t']
        self.last_paused = s['paused']
        self.plays = s.get('plays')
        self.seek = s.get('seek')

    def observe(self, s, text, rules, active):
        t = s['t']
        # 识别 Edge 直接播放和两次采样之间的快速暂停/播放。
        # 程序主动恢复会先 record，因而不会误进手动保护。
        played = self.plays is not None and s.get('plays') != self.plays
        if active and not s['paused'] and (self.last_paused or played):
            self.manual_resume()
        if not active:
            self.protected = False
            self.cancel()
        if self.rules != rules:
            self.rules = rules
            current = self.pending or self.held
            if current and current not in rules:
                self.cancel()
        backwards = self.last_time is not None and t < self.last_time
        if backwards:
            self.cooldown_until = 0
        if backwards or (self.seek is not None and s.get('seek') != self.seek):
            self.cancel()
        self.record(s)
        if s['paused']:
            self.pending = self.due = None
            if not s['own']:
                self.held = None
            return None
        self.held = None
        if not active or self.protected or t < self.cooldown_until:
            return None
        if not self.pending:
            self.pending = match_rule(rules, text)
            if self.pending:
                self.due = t + self.pending.delay
        if self.pending and t >= self.due:
            return self.pending
        return None

    def paused_by_rule(self, rule, s):
        self.cancel()
        self.held = rule
        self.cooldown_until = s['t'] + rule.cooldown
        self.record(s)

    def command(self, result, valid, distance_command):
        if self.protected:
            self.count = self.count + 1 if valid and caught_up(result) else 0
            if self.count >= 3:
                self.protected = False
                self.count = 0
            return None
        if self.held:
            if self.held.resume == 'map_match':
                self.count = self.count + 1 if valid and result else 0
                if self.count >= 3:
                    return 'resume'
            return None
        if self.pending:
            return None
        return distance_command
