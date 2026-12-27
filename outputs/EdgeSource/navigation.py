"""Windows 抓屏坐标与 Qt 逻辑坐标分离。"""
import math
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


def _edge_support(inside, outside):
    # 白色半透明叠加会让各通道按距白色的差值升高，并沿半径衰减。
    # 每条射线的多个采样点独立投票，限制道路、图标和路径线的影响。
    expected = (255 - outside) * _ALPHA
    error = inside - outside - expected
    scale = np.maximum(13**2, np.mean(expected * expected, axis=2))
    residual = np.sqrt(np.mean(error * error, axis=2) / scale)
    return np.maximum(0, 1 - residual / .9).mean(axis=1)


def bearing(game, box):
    """返回白扇中线相对小地图正上方的顺时针弧度和可信度。"""
    h, w = game.shape[:2]
    u, v, r = box
    x, y, radius = w * u, h * v, w * r
    if radius < 30 or min(x, w-x, y, h-y) < .53 * radius:
        return None, 0.
    polar = cv.remap(game, x + radius * _DX, y + radius * _DY,
                     cv.INTER_LINEAR).astype(np.float32)
    before, after = np.roll(polar, 4, axis=0), np.roll(polar, -4, axis=0)
    # 约 90° 的两条径向边，一侧进入白扇，另一侧退出。
    left = np.roll(_edge_support(after, before), 45)
    right = np.roll(_edge_support(before, after), -45)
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
    if x is not None and math.hypot(x, y) <= 9:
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


class Beacon(QWidget):
    def __init__(self):
        super().__init__(None,FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet('background:transparent')
        self.setFixedSize(94,94)
    def guide(self,rect,data):
        v=vector(data)
        if v is None:return self.hide()
        _,x,y,w,h=rect
        self.angle,self.text,self.cue=v
        radius=min(h*.24,w*.17)
        if self.text=='已跟上':radius=h*.2
        self.move(x+round(w*.5+radius*math.sin(self.angle))-47,
                  y+round(h*.5-radius*math.cos(self.angle))-47)
        self.show()
        self.raise_()
        keep_topmost(self)
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(47,47)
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

