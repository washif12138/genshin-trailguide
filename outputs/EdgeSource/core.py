import cv2 as cv
import numpy as np
from math import hypot, atan2
cv.setNumThreads(2)

def caught_up(result):
    return bool(result and hypot(*result[:2]) <= 9)


class Matcher:
    # 两个圆形小地图统一成直径 256 的局部坐标，屏幕右、下为正
    def __init__(self):
        self.sift=cv.SIFT_create(contrastThreshold=.016,sigma=1.35)
        self.mask=np.zeros((256,256),np.uint8)
        cv.circle(self.mask,(128,128),115,255,-1)
        cv.circle(self.mask,(128,128),23,0,-1)
        self.last=None

    def features(self,img):
        gray=cv.cvtColor(cv.resize(img,(256,256)),cv.COLOR_BGR2GRAY)
        return self.sift.detectAndCompute(cv.createCLAHE(2,(6,6)).apply(gray),self.mask)

    def match(self,game,video):
        self.rotation=None
        if self.last is None or not np.array_equal(video,self.last):
            self.v=self.features(video)
            self.last=video.copy()
        k,d=self.v
        l,e=self.features(game)
        if min(len(k),len(l))<10:return
        pairs=cv.BFMatcher().knnMatch(d,e,k=2)
        good={m.trainIdx:m for m,n in pairs if m.distance<.76*n.distance}
        if len(good)<9:return
        a=np.float32([k[m.queryIdx].pt for m in good.values()])
        b=np.float32([l[i].pt for i in good])
        M,inliers=cv.estimateAffinePartial2D(a,b,method=cv.RANSAC,ransacReprojThreshold=3)
        if M is None:return
        n=int(inliers.sum())
        pts=a[inliers.ravel()>0]
        if n<9 or n<len(a)*.55 or cv.contourArea(cv.convexHull(pts))<1800:return
        if not .68<hypot(*M[0,:2])<1.48:return
        x,y=M@[128,128,1]-128
        if hypot(x,y)<125:
            # 图像 y 轴向下，视频到游戏的正旋转为顺时针。
            self.rotation=atan2(M[1,0],M[0,0])
            return float(x),float(y),n

class Policy:
    def __init__(self):
        self.prev=None
        self.pending=None
        self.since=0
        self.last=-100

    def check(self,result,now,paused,owned,slow):
        if now-self.last>.85:self.prev=self.pending=None
        self.last=now
        prev,self.prev=self.prev,result
        if not result or not prev or hypot(result[0]-prev[0],result[1]-prev[1])>24:
            self.pending=None
            return False,None
        r=hypot(*result[:2])/1.28
        cmd=None
        if paused:
            if owned and r<10:cmd='resume'
        elif r>35:cmd='pause'
        elif r>21 and not slow:cmd='slow'
        elif r<17 and slow:cmd='normal'
        if cmd!=self.pending:
            self.pending,self.since=cmd,now
        if cmd and now-self.since>=(1 if cmd=='pause' else .55):
            self.pending=None
            return True,cmd
        return True,None
