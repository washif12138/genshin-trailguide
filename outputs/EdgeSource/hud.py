import math,ctypes
from PySide6.QtWidgets import QWidget,QLabel
from PySide6.QtCore import Qt,QPointF,Signal
from PySide6.QtGui import QImage,QPixmap,QPainter,QPen,QColor,QPolygonF
import numpy as np,cv2 as cv
from core import Matcher

def center(im,box):
    h,w=im.shape[:2]
    mask=cv.inRange(cv.cvtColor(im,cv.COLOR_BGR2HSV),(83,145,165),(103,255,255))
    _,_,stats,cent=cv.connectedComponentsWithStats(mask)
    found=[]
    for (_,_,a,b,n),(x,y) in zip(stats[1:],cent[1:]):
        if .025*w<a<.21*w and .025*w<b<.21*w and n>.00055*w*w:
            d=math.hypot(x/w-box[0],y/h-box[1])
            if d<.24:found.append((d,x/w,y/h))
    if found:
        _,x,y=min(found)
        return float(x),float(y),box[2]


PRESETS=((167/499,125/389,106/499),(147/291,134/226,175/291))

def crop(im,box):
    h,w=im.shape[:2]
    x,y,r=box
    x,y,r=round(x*w),round(y*h),round(r*w)
    if r<20:raise ValueError('小地图过小')
    # 视频中地图可超出边界，缺失部分以相邻边缘延伸，避免黑边角点
    a=cv.copyMakeBorder(im,r,r,r,r,cv.BORDER_REPLICATE)
    return a[y:y+2*r,x:x+2*r].copy()

def pix(im):
    a=np.ascontiguousarray(im)
    return QPixmap.fromImage(QImage(a.data,a.shape[1],a.shape[0],a.strides[0],QImage.Format_BGR888))

class Preview(QLabel):
    changed=Signal()
    def __init__(self,box):
        super().__init__('等待画面')
        self.setFixedSize(316,246)
        self.setAlignment(Qt.AlignCenter)
        self.box=box
        self.im=self.origin=None
        self.setCursor(Qt.CrossCursor)
    def updateImage(self,im=None):
        if im is not None:self.im=im
        if self.im is None:return
        a=pix(self.im).scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation)
        w,h=a.width(),a.height()
        self.dims=w,h
        x,y,r=self.box
        p=QPainter(a)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#51ffbb'),2))
        p.drawEllipse(QPointF(x*w,y*h),r*w,r*w)
        p.drawEllipse(QPointF(x*w,y*h),5,5)
        p.drawText(8,h-9,f'R {r*self.im.shape[1]:.0f} px')
        p.end()
        self.setPixmap(a)
    def mousePressEvent(self,e):
        if self.im is None:return
        w,h=self.dims
        pos=e.position()-QPointF((self.width()-w)/2,(self.height()-h)/2)
        self.origin=pos
        self.box=max(0,min(1,pos.x()/w)),max(0,min(1,pos.y()/h)),self.box[2]
        self.updateImage()
    def mouseMoveEvent(self,e):
        if self.origin is None:return
        w,h=self.dims
        d=e.position()-QPointF((self.width()-w)/2,(self.height()-h)/2)-self.origin
        if math.hypot(d.x(),d.y())>18:
            self.box=(*self.box[:2],min(.85,math.hypot(d.x(),d.y())/w))
            self.updateImage()
    def mouseReleaseEvent(self,e):
        self.mouseMoveEvent(e)
        self.origin=None
        self.changed.emit()
    def wheelEvent(self,e):
        self.box=(*self.box[:2],max(.08,min(.85,self.box[2]+e.angleDelta().y()/12000)))
        self.updateImage()
        self.changed.emit()

class Trail:
    # 轨迹点来自视频小地图的连续目标位置。游戏小地图移动时整条视频路线
    # 随地图平移，角色真正走到前缀附近后才消费已走过的路线。
    FOLLOW_RADIUS=14
    SAMPLE_STEP=8
    def __init__(self):
        self.matcher=Matcher()
        self.reset()
    def reset(self):
        self.points=[]
        self.last=None
    def step(self,game,target,t):
        moved=False
        # 以相邻游戏地图之间的位移补偿玩家移动。视频目标自身变化不会
        # 触发消退，因此攻略继续播放而玩家停留时路线仍完整保留。
        if self.last is not None:
            shift=self.matcher.match(game,self.last)
            if not shift or math.hypot(*shift[:2])>55 or not self.points or not 0<=t-self.points[-1][0]<2:
                self.reset()
            else:
                self.points=[(u,x+shift[0],y+shift[1]) for u,x,y in self.points]
                moved=math.hypot(*shift[:2])>=1.5
                while moved and len(self.points)>1 and math.hypot(self.points[0][1],self.points[0][2])<=self.FOLLOW_RADIUS:
                    self.points.pop(0)
        self.last=game
        x,y=target[:2]
        # 保留视频路线的几何形状。目标采样跳得较远时插入中间点，避免
        # 只剩一条会被下一帧覆盖的短线。
        if not self.points:
            self.points.append((t,x,y))
        else:
            last_x,last_y=self.points[-1][1:]
            distance=math.dist((x,y),(last_x,last_y))
            if distance>=2 and t>self.points[-1][0]:
                count=max(1,math.ceil(distance/self.SAMPLE_STEP))
                for i in range(1,count+1):
                    ratio=i/count
                    self.points.append((t-(count-i)*.01,
                        last_x+(x-last_x)*ratio,last_y+(y-last_y)*ratio))
        return self.points.copy()

FLAGS=Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowTransparentForInput|Qt.WindowDoesNotAcceptFocus
class Radar(QWidget):
    def __init__(self):
        super().__init__(None,FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet('background:transparent')
        self.data=None
    def paintEvent(self,event):
        if not self.data:return
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r=self.width()/2
        p.translate(r,r)
        x,y,path=self.data[:3]
        cue=self.data[3] if len(self.data)>3 else None
        if cue is not None:
            p.save()
            p.rotate(cue)
            p.setPen(QPen(QColor('#063557'),3))
            p.setBrush(QColor('#42ecff'))
            p.drawPolygon(QPolygonF([QPointF(0,2-r),QPointF(14,26-r),QPointF(0,20-r),QPointF(-14,26-r)]))
            p.setPen(QPen(QColor('#42ecff'),4))
            p.drawArc(-int(r)+7,-int(r)+7,int(r*2)-14,int(r*2)-14,68*16,44*16)
            p.restore()
        if x is None:
            p.setPen(QPen(QColor(255,201,101,175),2,Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(),r-3,r-3)
            p.end()
            return
        pts=QPolygonF([QPointF(a*r/128,b*r/128) for _,a,b in path])
        from PySide6.QtGui import QPainterPath
        clip=QPainterPath()
        clip.addEllipse(QPointF(),r-1,r-1)
        p.setClipPath(clip)
        if len(pts)>1:
            for color,w in [('#163047',5),('#ffcf48',2.8)]:
                p.setPen(QPen(QColor(color),w))
                p.drawPolyline(pts)
        # 初始只有一个目标采样点时，也立即显示从角色到目标的指引线。
        elif d:=math.hypot(x,y):
            p.setPen(QPen(QColor('#163047'),5))
            p.drawLine(QPointF(),QPointF(x*r/128,y*r/128))
            p.setPen(QPen(QColor('#ffcf48'),2.8))
            p.drawLine(QPointF(),QPointF(x*r/128,y*r/128))
        p.setPen(QPen(QColor('#072839'),2))
        p.setBrush(QColor('#ff734d'))
        d=math.hypot(x,y)
        if d>8:
            p.rotate(math.degrees(math.atan2(y,x)))
            p.drawEllipse(QPointF(d*r/128,0),5,5)
            p.setBrush(QColor('#ffff83'))
            p.drawPolygon(QPolygonF([QPointF(r-3,0),QPointF(r-20,-8),QPointF(r-16,0),QPointF(r-20,8)]))
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#71ffac'),2))
            p.drawEllipse(QPointF(),16,16)
        p.end()
