"""Windows 抓屏坐标与 Qt 逻辑坐标分离。"""
import math
import time
from core import caught_up
import win32api
import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt,QPointF,QRectF
from PySide6.QtGui import QGuiApplication,QPainter,QPen,QColor,QPolygonF,QFont
from PySide6.QtWidgets import QWidget
from hud import FLAGS,PRESETS

def scale_rect(rect,physical,logical,scale):
    hwnd,x,y,w,h=rect
    return (hwnd,logical[0]+round((x-physical[0])/scale),
            logical[1]+round((y-physical[1])/scale),round(w/scale),round(h/scale))

def logical_rect(rect):
    try:
        display=win32api.GetMonitorInfo(win32api.MonitorFromWindow(rect[0],2))
        for screen in QGuiApplication.screens():
            if screen.name().casefold()==display['Device'].casefold():
                g=screen.geometry()
                return scale_rect(rect,display['Monitor'],(g.x(),g.y()),screen.devicePixelRatio())
    except Exception:pass
    return rect

def default_box(w,h):
    factor=(16/9)*h/w
    x,y,r=PRESETS[0]
    return (min(.85,x*factor),y,min(.5,r*factor))

def game_box(rect,box):
    if tuple(box)==PRESETS[0]:return default_box(*rect[3:])
    return box

# 从正上方顺时针采样。只取扇形边缘最清楚的内环，跳过角色和地图外圈图标。
_AZIMUTH = np.arange(360)
_ANGLES = np.deg2rad(_AZIMUTH.astype(np.float32))[:, None]
_RADII = np.linspace(.17, .52, 36, dtype=np.float32)
_DX, _DY = np.sin(_ANGLES) * _RADII, -np.cos(_ANGLES) * _RADII
_ALPHA = np.linspace(.31, .13, len(_RADII), dtype=np.float32)[:, None]


def _edge_support(inside, outside, valid):
    # 白色半透明叠加会让各通道按距白色的差值升高，并沿半径衰减。
    # 每条射线的多个采样点独立投票，限制道路、图标和路径线的影响。
    expected = (255 - outside) * _ALPHA
    error = inside - outside - expected
    scale = np.maximum(13**2, np.mean(expected * expected, axis=2))
    residual = np.sqrt(np.mean(error * error, axis=2) / scale)
    votes = np.maximum(0, 1 - residual / .9)
    # 越界的点不投票，也不对只剩少数有效像素的射线提高权重。
    return (votes * valid).mean(axis=1)


def bearing(game, box):
    """返回白扇中线相对小地图正上方的顺时针弧度和可信度。"""
    h, w = game.shape[:2]
    u, v, r = box
    x, y, radius = w * u, h * v, w * r
    if radius < 30 or not (0 <= x < w and 0 <= y < h):
        return None, 0.
    # 视频裁切可截掉地图外圈。只检查实际采样的两条射线，避免整帧被拒绝。
    sx, sy = x + radius * _DX, y + radius * _DY
    inside = (sx >= 0) & (sx <= w-1) & (sy >= 0) & (sy <= h-1)
    # 放大过的攻略小地图用更窄的采样间隔，减少邻近图标的干扰。
    step = 3 if radius >= 130 else 4
    valid = np.roll(inside, step, axis=0) & np.roll(inside, -step, axis=0)
    polar = cv.remap(game, sx, sy, cv.INTER_LINEAR).astype(np.float32)
    before, after = np.roll(polar, step, axis=0), np.roll(polar, -step, axis=0)
    # 约 90° 的两条径向边，一侧进入白扇，另一侧退出。
    left = np.roll(_edge_support(after, before, valid), 45)
    right = np.roll(_edge_support(before, after, valid), -45)
    scores = np.sqrt(left * right)
    best = int(scores.argmax())
    offsets = (_AZIMUTH - best + 180) % 360 - 180
    peak = float(scores[best])
    margin = peak - float(scores[np.abs(offsets) > 14].max())
    if peak < .32 or min(left[best], right[best]) < .21 or margin < .055:
        return None, 0.
    weights = np.maximum(0, scores - peak * .72) * (np.abs(offsets) <= 6)
    angle = best + np.average(offsets, weights=weights)
    confidence = min(1., peak / .55, margin / .15)
    return math.radians(angle % 360), confidence


class HeadingFilter:
    """小幅抖动做圆周平滑，大幅转动立即跟随。失去白扇时不输出旧方向。"""
    def __init__(self):
        self.reset()

    def reset(self):
        self.angle = None

    def update(self, game, box):
        angle, confidence = bearing(game, box)
        if angle is None:
            self.reset()
            return None, 0.
        if self.angle is not None:
            delta = (angle - self.angle + math.pi) % math.tau - math.pi
            if abs(delta) < math.radians(10):
                angle = (self.angle + .62 * delta) % math.tau
        self.angle = angle
        return angle, confidence


def vector(data):
    x, y, path, cue, heading, confidence = data
    if x is not None and caught_up((x, y)):
        return 0, '已跟上', False
    if heading is None or confidence < .32:
        return None
    if x is None:
        if cue is None:
            return None
        return math.radians(cue) - heading, '字幕', True
    # 优先引向尚未走过的路线，避免弯道直接穿向终点。
    x, y = next(((a, b) for _, a, b in path if math.hypot(a, b) > 18), (x, y))
    return math.atan2(x, -y) - heading, '跟随', False


def signed_angle(rad):
    return (rad + math.pi) % math.tau - math.pi


def in_turn_range(result):
    """与按距离恢复播放的 10% 半径范围一致，手动续播保护仍用原有判定。"""
    return bool(result and result[0] is not None and math.hypot(*result[:2]) < 12.8)


class TurnFilter:
    """检查连续两次视频白扇读数，避免单帧误检造成反向提示。"""
    def __init__(self):
        self.last = None
        self.at = 0

    def update(self, sample, now):
        previous = self.last
        self.last = None
        if not sample or sample[1] < .45:
            return None
        angle, _, rotation = sample
        current = (angle + rotation) % math.tau
        self.last = current
        gap, self.at = now - self.at, now
        if previous is None or gap > .45:
            return None
        delta = signed_angle(current - previous)
        if abs(delta) > math.radians(28):
            return None
        return (previous + .72 * delta) % math.tau


def turn_vector(heading, confidence, target):
    if heading is None or confidence < .45 or target is None:
        return None
    delta = math.degrees(signed_angle(target - heading))
    degrees = round(abs(delta))
    if degrees < 10:
        return 0., '已对齐', False
    if degrees > 135:
        return math.pi, f'回头 {degrees}°', False
    side = '右转' if delta > 0 else '左转'
    return math.copysign(math.pi/2, delta), f'{side} {degrees}°', False


class Beacon(QWidget):
    def __init__(self):
        super().__init__(None,FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet('background:transparent')
        self.setFixedSize(114,94)
        self.aligned_at=None
        self.turning=False
    def guide(self,rect,data,turning=False,target=None):
        self.turning=turning
        v=turn_vector(*data[-2:],target) if turning else vector(data)
        if v is None or v[1]!='已对齐':
            self.aligned_at=None
        elif self.aligned_at is None:
            self.aligned_at=time.monotonic()
        elif time.monotonic()-self.aligned_at>1.2:
            return self.hide()
        if v is None:return self.hide()
        _,x,y,w,h=rect
        self.angle,self.text,self.cue=v
        radius=min(h*.24,w*.17)
        if self.text=='已跟上':radius=h*.2
        self.move(x+round(w*.5+radius*math.sin(self.angle))-57,
                  y+round(h*.5-radius*math.cos(self.angle))-47)
        self.show()
        self.raise_()
        keep_topmost(self)
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(57,47)
        if self.turning:
            color=QColor('#71f9bc' if self.text=='已对齐' else '#64e3ff')
            p.setPen(QPen(color,2))
            p.setBrush(QColor(9,28,44,235))
            p.drawRoundedRect(QRectF(-49,-17,98,34),12,12)
            p.setFont(QFont('Microsoft YaHei',11,QFont.Bold))
            p.drawText(QRectF(-49,-17,98,34),Qt.AlignCenter,self.text)
            if self.text!='已对齐':
                p.rotate(math.degrees(self.angle))
                y=-20 if self.text.startswith('回头') else -49
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPolygon(QPolygonF([QPointF(0,y-8),QPointF(-7,y),QPointF(7,y)]))
            p.end()
            return
        accent=QColor('#59e8fe' if self.cue else '#71f9bc' if self.text=='已跟上' else '#ffda82')
        dark=QColor(12,30,46,226)
        p.setPen(QPen(dark,4))
        p.setBrush(dark)
        p.drawEllipse(QPointF(),19,19)
        p.setPen(QPen(accent,2))
        p.drawEllipse(QPointF(),18,18)
        p.setFont(QFont('Microsoft YaHei',9,QFont.Bold))
        p.setPen(Qt.white)
        p.drawText(QRectF(-23,-15,46,30),Qt.AlignCenter,self.text)
        if self.text!='已跟上':
            p.rotate(math.degrees(self.angle))
            p.setPen(QPen(dark,2))
            p.setBrush(accent)
            p.drawPolygon(QPolygonF([QPointF(0,-39),QPointF(10,-23),QPointF(0,-26),QPointF(-10,-23)]))
        p.end()

def keep_topmost(widget):
    """Bring click-through HUD windows above borderless game windows without activation."""
    try:
        import ctypes
        u=ctypes.windll.user32
        return bool(u.SetWindowPos(ctypes.c_void_p(int(widget.winId())),ctypes.c_void_p(-1),
                       0,0,0,0,0x0001|0x0002|0x0010|0x0040))
    except Exception:
        return False

