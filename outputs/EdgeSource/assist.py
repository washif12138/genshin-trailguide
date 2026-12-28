"""三种固定游戏提示的轻量视觉检测与前台按键操作。"""
import time
import base64
import win32api
import win32gui
import win32process
import numpy as np
import cv2 as cv
import mss
from PySide6.QtWidgets import QWidget,QLabel,QVBoxLayout,QCheckBox
from PySide6.QtCore import QThread,Signal
from gamekeys import by_name

# 1920×1080 参考画面。两个 F 的整列都要扫描，选中项会随列表上下移动。
PICKUP=(1086,327,1152,853)
DIALOGUE=(1205,477,1260,845)
DIALOGUE_SCAN=(1086,327,1260,853)
OPTION_PANEL=(1260,477,1900,853)
PLAY=(33,15,176,81)
DIAMOND=(933,1020,991,1071)
# F 右侧的聊天气泡，区分“与 NPC 交谈”提示和物品拾取项。
_BUBBLE=cv.imdecode(np.frombuffer(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAB8AAAAfCAAAAAA6xUnlAAAB+ElEQVQoFX3Bz0uTcRzA8feHZ097hq1sOJJCFqIQHaoxJGmSDBQjtIv+AQNDvHeRugVCJztEKXbxElFEgYJQ7KIkJCKjs5v4IEgwWz/W2HyefZ9vz9SCxPl6yW32cFCGAx4EakCgBoEagRqBmqRwwPGscFv0jBmquL8K2988ZShDGcpQhqQcHM9K3GqPNJ3FdPlZLm4ur5c5JEmcU70jHZbJP2419/pTmX2SpHW81+QId2lmS+GTZM+9Do6Re7peBuTxaAvH2n0+rwwlWzEasKczKNE0lJ3cUqJpbPplWTSN2ffzojnBo/eiOUFmQjSUVje644C79uValwlkP3feCOOzh0XjLi1UQuk4ZKcJpeOQnauEhvrwlVKicec/EBrqg8wbQncGILNQYeCuCZRSoiH7thAdi4E9W4iOxcCeLURH4vjsYdHg7hTbWvDt/mhuwbe7Hblg4stMiOYEDxdF05g9/lU0DZVevCuLphF3bSqPbMRMjuXuTK0o5MFYhDBHuVWKs4uAJJLpDiww+cuFKuTmlvFJgs7BnghgcaCKb2/pVZ46SYB1ZfBmkP89mVfUSZcHWOH+7otNHAji+/jsO3WSrFKnOHe+PXj6994m6UQQilMrKECSOB77FAcuj14PQm4yj09SDjgeKENxqLX/6qXm4OpM3lD8AW6/xAg56kkDAAAAAElFTkSuQmCC"
),np.uint8),cv.IMREAD_GRAYSCALE)

FEATURES=('pickup','dialogue_skip')
DEFAULT_ENABLED=('dialogue_skip',)


class EscapeHold:
    def __init__(self):
        self.start = None
        self.hwnd = None

    def update(self, hwnd, down, now):
        if not hwnd or not down or hwnd != self.hwnd:
            self.hwnd = hwnd
            self.start = now if hwnd and down else None
            return False
        if self.start is None:
            self.start = now
        return now - self.start >= 2.0


def load_enabled(cfg):
    return tuple(key for key in FEATURES
                 if bool(int(cfg.value(f'assist/{key}',int(key in DEFAULT_ENABLED)))))


def foreground():
    hwnd=win32gui.GetForegroundWindow()
    if hwnd and not win32gui.IsIconic(hwnd) and by_name(win32process.GetWindowThreadProcessId(hwnd)[1]):
        return hwnd

def bounds(hwnd):
    x,y=win32gui.ClientToScreen(hwnd,(0,0))
    _,_,w,h=win32gui.GetClientRect(hwnd)
    if w<640 or h<360:raise ValueError('游戏窗口过小')
    return x,y,w,h

def region(frame, box):
    """只缩放小块。物品、选项和底部提示相对中央定位，播放键贴左上角。"""
    h,w=frame.shape[:2]
    scale=min(h/1080,w/1920)
    dx=0 if box==PLAY else (w-1920*scale)/2
    dy=(h-1080*scale) * (0 if box==PLAY else 1 if box==DIAMOND else .5)
    x,y,r,b=box
    roi=frame[round(dy+y*scale):round(dy+b*scale),round(dx+x*scale):round(dx+r*scale)]
    if roi.shape[:2]==(b-y,r-x):return roi
    return cv.resize(roi,(r-x,b-y),interpolation=cv.INTER_AREA if scale>1 else cv.INTER_LINEAR)


def find_f_key_centers(roi):
    # 从深色字形出发检查周围键帽，亮背景与白色键帽连通时也能识别。
    gray=cv.cvtColor(roi,cv.COLOR_BGR2GRAY)
    stats=cv.connectedComponentsWithStats((gray<150).astype(np.uint8))[2]
    found=[]
    for x,y,w,h,area in stats[1:]:
        if not (12<=h<=25 and .45<=w/h<=.94 and .22<=area/(w*h)<=.68):continue
        cx,cy=x+w//2,y+h//2
        pad=round(h*.79)
        if min(cx,cy,gray.shape[1]-cx,gray.shape[0]-cy)<pad:continue
        cap=gray[cy-pad:cy+pad,cx-pad:cx+pad]
        if (cap>190).mean()<.73:continue
        glyph=cv.resize(gray[y:y+h,x:x+w],(12,18),interpolation=cv.INTER_LINEAR)<165
        # 横画、竖画和右下留白共同排除 E、P、T 等其它按键。
        if (glyph[:4,:].mean()>.49 and glyph[6:11,:10].mean()>.37
                and glyph[:,1:4].mean()>.62 and glyph[12:,5:].mean()<.1
                and glyph[4:7,7:].mean()<.32):
            found.append((cx,cy))
    return found


def find_f_key(roi):
    return bool(find_f_key_centers(roi))


def has_dialogue_bubble(frame, center):
    """只在 F 键右侧有限范围匹配对话气泡，排除普通物品提示。"""
    x,y=center
    x0,x1=x+40,x+108
    y0,y1=y-36,y+37
    if x0<0 or y0<0:return False
    search=region(frame,(x0,y0,x1,y1))
    gray=cv.cvtColor(search,cv.COLOR_BGR2GRAY)
    for scale in (.80,.90,1.,1.10,1.20):
        template=cv.resize(_BUBBLE,None,fx=scale,fy=scale,interpolation=cv.INTER_AREA if scale<1 else cv.INTER_LINEAR)
        if template.shape[0]>gray.shape[0] or template.shape[1]>gray.shape[1]:continue
        score=cv.matchTemplate(gray,template,cv.TM_CCOEFF_NORMED).max()
        if score>=.72:return True
    return False


def has_dialogue_panel(frame):
    """Detect the right-side option list even when its F glyph is briefly missed."""
    search=region(frame,OPTION_PANEL)
    gray=cv.cvtColor(search,cv.COLOR_BGR2GRAY)
    for scale in (.78,.88,1.,1.12,1.22):
        template=cv.resize(_BUBBLE,None,fx=scale,fy=scale,
                           interpolation=cv.INTER_AREA if scale<1 else cv.INTER_LINEAR)
        if template.shape[0]>gray.shape[0] or template.shape[1]>gray.shape[1]:continue
        if cv.matchTemplate(gray,template,cv.TM_CCOEFF_NORMED).max()>=.72:
            return True
    return False


def play_triangle(roi):
    # 播放键是浅色圆盘中的深色向右三角。禁用的灰色“自动”不触发。
    gray=cv.cvtColor(roi,cv.COLOR_BGR2GRAY)
    stats=cv.connectedComponentsWithStats((gray<150).astype(np.uint8))[2]
    for x,y,w,h,area in stats[1:]:
        if not (14<=h<=26 and .48<w/h<.95 and .36<area/(w*h)<.72):continue
        cx,cy=x+w//2,y+h//2
        if abs(cx-39)>9 or abs(cy-33)>9:continue
        tile=gray[cy-13:cy+13,cx-13:cx+13]
        if (tile>178).mean()<.58:continue
        tri=cv.resize(gray[y:y+h,x:x+w],(12,18))<150
        if (tri[:,0:2].mean()>.8 and tri[7:11,8:11].mean()>.54
                and tri[:5,7:].mean()<.17 and tri[-5:,7:].mean()<.17):
            return True
    return False


def gold_diamond(roi):
    # 金色菱形有空心上半部和向下收尖的亮色底部。不要把黄色字幕当提示。
    hsv=cv.cvtColor(roi,cv.COLOR_BGR2HSV)
    mask=cv.inRange(hsv,(15,120,105),(31,255,255))
    bright=cv.inRange(hsv,(16,170,185),(30,255,255))
    contours,_=cv.findContours(mask,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x,y,w,h=cv.boundingRect(contour)
        if not (21<=w<=38 and .8<=h/w<=1.2 and abs(x+w/2-27)<6):continue
        shape=cv.resize(mask[y:y+h,x:x+w],(28,28))>127
        core=cv.resize(bright[y:y+h,x:x+w],(28,28))>127
        if (shape[7:17,10:18].mean()<.15 and core[21:25,12:16].mean()>.6
                and shape[5:11,5:11].mean()>.22 and shape[5:11,17:23].mean()>.22
                and shape[:6,:6].mean()<.1 and shape[:6,-6:].mean()<.1):
            return True
    return False


def detect_prompts(frame):
    # 先扫描两种 F 所在的整列，再用右侧气泡图标分类。
    x0,y0,_,_=DIALOGUE_SCAN
    scan=region(frame,DIALOGUE_SCAN)
    centers=[(x0+x,y0+y) for x,y in find_f_key_centers(scan)]
    pickup=any(
        1086<=x<1152 and 327<=y<853 and not has_dialogue_bubble(frame,(x,y))
        for x,y in centers
    )
    dialogue_f=any(
        x>=1180 and has_dialogue_bubble(frame,(x,y))
        for x,y in centers
    )
    dialogue_panel=dialogue_f or has_dialogue_panel(frame)
    return {
        'pickup':pickup,
        'dialogue_f':dialogue_f,
        'dialogue_panel':dialogue_panel,
        'dialogue_skip':play_triangle(region(frame,PLAY)) or gold_diamond(region(frame,DIAMOND)),
    }


class PromptActions:
    keys={'pickup':(70,'自动拾取 · F'),
          'dialogue_skip':(None,'快速对话 · 空格跳过并点击末项')}

    def __init__(self):
        self.last=None
        self.ready_at=0.
        self.absent=0

    def choose(self,hits,enabled,now):
        # The option list has priority over fast dialogue. Never send pickup
        # while an option panel is visible. The skip action itself includes F.
        if hits.get('dialogue_panel') and not hits.get('dialogue_skip'):
            self.absent=0
            self.last=None
            return
        else:
            self.absent+=1
            target='pickup' if hits['pickup'] and not hits.get('dialogue_panel') else (
                'dialogue_skip' if hits['dialogue_skip'] else None)
        previous,self.last=self.last,target
        if not target or target not in enabled or previous!=target or now<self.ready_at:return
        return target

    def sent(self,target,now):
        self.ready_at=now+{'pickup':.18,'dialogue_skip':.35}[target]


def send_key(vk,hwnd):
    if foreground()!=hwnd:return False
    if any(win32api.GetAsyncKeyState(k)&0x8000 for k in (16,17,18,27,91,92,32,70)):
        return False
    scan=win32api.MapVirtualKey(vk,0)
    win32api.keybd_event(vk,scan,0,0)
    try:time.sleep(.035)
    finally:win32api.keybd_event(vk,scan,2,0)
    return True


def send_wheel(hwnd,delta=120):
    if foreground()!=hwnd:return False
    win32api.mouse_event(0x0800,0,0,delta,0)
    return True


def dialogue_option_bubbles(frame):
    """Return option bubble centers from top to bottom, using the visible F prompts."""
    x0,y0,_,_=DIALOGUE_SCAN
    scan=region(frame,DIALOGUE_SCAN)
    centers=[(x0+x,y0+y) for x,y in find_f_key_centers(scan)]
    return sorted(
        ((x+74,y) for x,y in centers if x>=1180 and has_dialogue_bubble(frame,(x,y))),
        key=lambda point:point[1],
    )


def client_point(hwnd,frame,point):
    """Convert the 1920x1080 reference UI point to desktop coordinates."""
    h,w=frame.shape[:2]
    scale=min(h/1080,w/1920)
    dx=(w-1920*scale)/2
    dy=(h-1080*scale)/2
    x,y=bounds(hwnd)[:2]
    return round(x+dx+point[0]*scale),round(y+dy+point[1]*scale)


def click_dialogue_option(hwnd,frame,point):
    """Hold a left click long enough for the game UI to register it."""
    if foreground()!=hwnd:return False
    screen=client_point(hwnd,frame,point)
    old=win32api.GetCursorPos()
    win32api.SetCursorPos(screen)
    try:
        time.sleep(.06)
        if foreground()!=hwnd or win32api.GetAsyncKeyState(27)&0x8000:return False
        win32api.mouse_event(0x0002,0,0,0,0)
        time.sleep(.14)
        win32api.mouse_event(0x0004,0,0,0,0)
        time.sleep(.14)
    finally:
        win32api.SetCursorPos(old)
    return True


def send_dialogue_sequence(hwnd,timeout=4.0,cancelled=lambda:False):
    """Keep skipping, click the last option, then use its F prompt if still visible."""
    deadline=time.monotonic()+timeout
    with mss.MSS() as cap:
        while time.monotonic()<deadline:
            if cancelled() or foreground()!=hwnd:return False
            x,y,w,h=bounds(hwnd)
            frame=np.asarray(cap.grab((x,y,x+w,y+h)))
            options=dialogue_option_bubbles(frame)
            if options:
                if cancelled() or not click_dialogue_option(hwnd,frame,options[-1]):return False
                # Let the game process the mouse-up and transition. If the
                # option is still visibly present, confirm it with its own F prompt.
                verify_until=time.monotonic()+.42
                while time.monotonic()<verify_until:
                    if cancelled() or foreground()!=hwnd:return False
                    time.sleep(.08)
                    frame=np.asarray(cap.grab((x,y,x+w,y+h)))
                    if not dialogue_option_bubbles(frame):return True
                if dialogue_option_bubbles(frame):
                    return send_key(70,hwnd)
                return True
            hits=detect_prompts(frame)
            if hits.get('dialogue_skip'):
                if not send_key(32,hwnd):return False
            time.sleep(.12)
    return False

class Watch(QThread):
    status=Signal(str)
    stopAll=Signal()
    def __init__(self,parent):
        super().__init__(parent)
        self.enabled=()
    def run(self):
        try:
            actions=PromptActions()
            esc=EscapeHold()
            previous=None
            last_block_notice=0.
            with mss.MSS() as cap:
                while not self.isInterruptionRequested():
                    self.msleep(75)
                    enabled=self.enabled
                    hwnd=foreground() if enabled else None
                    down=bool(hwnd and win32api.GetAsyncKeyState(27)&0x8000)
                    if esc.update(hwnd,down,time.monotonic()):
                        self.enabled=()
                        self.stopAll.emit()
                        continue
                    if not hwnd or down:
                        previous=None
                        continue
                    if previous!=(hwnd,enabled):
                        actions=PromptActions()
                        previous=hwnd,enabled
                    x,y,w,h=bounds(hwnd)
                    frame=np.asarray(cap.grab((x,y,x+w,y+h)))
                    hits=detect_prompts(frame)
                    if foreground()!=hwnd:
                        actions.last=None
                        continue
                    target=actions.choose(hits,enabled,time.monotonic())
                    if target and self.enabled==enabled and not self.isInterruptionRequested():
                        vk,label=actions.keys[target]
                        def cancelled():
                            return (self.isInterruptionRequested() or self.enabled!=enabled
                                    or bool(win32api.GetAsyncKeyState(27)&0x8000))
                        sent=send_dialogue_sequence(hwnd,cancelled=cancelled) if target=='dialogue_skip' else send_key(vk,hwnd)
                        if sent:
                            actions.sent(target,time.monotonic())
                            self.status.emit(label+time.strftime('  %H:%M:%S'))
                        elif target=='dialogue_f' and time.monotonic()-last_block_notice>=1:
                            last_block_notice=time.monotonic()
                            self.status.emit('已识别对话选项 F · 按键未发送，请确认游戏前台且未按住 Shift/Ctrl/Alt/Esc/F')
        except Exception as e:
            self.enabled=()
            self.stopAll.emit()
            self.status.emit('辅助已停止 · '+str(e)[:72])

class Assist(QWidget):
    def __init__(self,cfg):
        super().__init__()
        self.cfg=cfg
        self.watch=Watch(self)
        self.switches={}
        root=QVBoxLayout(self)
        root.addWidget(QLabel('仅在原神前台生效。自动拾取默认关闭，快速对话可能跳过剧情或误选选项。'))
        rows=(
            ('pickup','自动拾取 · 物品区 F','物品列表旁的 F 键可见时，按 F 连续拾取。'),
            ('dialogue_skip','快速对话 · 空格跳过并点击选项','检测到剧情提示时连续发送空格；出现选项后识别 F 气泡并点击最末一项。'),
        )
        for key,title,hint in rows:
            check=self.switches[key]=QCheckBox(title)
            check.setChecked(key in load_enabled(cfg))
            check.toggled.connect(
                lambda on,k=key:cfg.setValue(f'assist/{k}',int(on)))
            check.toggled.connect(self.updateRules)
            root.addWidget(check)
            label=QLabel(hint)
            label.setWordWrap(True)
            root.addWidget(label)
        self.info=QLabel('按游戏窗口大小缩放识别区，连续两帧确认后触发。建议使用默认界面缩放。')
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        self.watch.status.connect(self.info.setText)
        self.watch.stopAll.connect(self.off)
        self.updateRules()
    def off(self):
        self.watch.enabled=()
        for key,check in self.switches.items():
            check.blockSignals(True)
            check.setChecked(False)
            check.blockSignals(False)
            self.cfg.setValue(f'assist/{key}',0)
        self.info.setText('辅助已关闭')
    def shutdown(self):
        self.watch.enabled=()
        self.watch.requestInterruption()
        self.watch.wait()
    def updateRules(self):
        self.watch.enabled=tuple(key for key,check in self.switches.items() if check.isChecked())
        if self.watch.enabled and not self.watch.isRunning():
            self.watch.start()
        self.info.setText('监听中 · 切回原神测试提示识别' if self.watch.enabled else '已关闭')

