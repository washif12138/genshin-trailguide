import ctypes,ctypes.wintypes,sys,time,math,re,queue,json,os
from pathlib import Path
from urllib.parse import urlparse,parse_qs
import win32gui as win
import cv2 as cv,numpy as np,mss
from playwright.sync_api import sync_playwright
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from core import Matcher,Policy
from concurrent.futures import ThreadPoolExecutor
from playback import capture,Parts
from navigation import logical_rect,game_box,HeadingFilter,Beacon,keep_topmost
from assist import Assist
from gamekeys import game_window,privilege
from keyboard_monitor import KeyboardMonitor
from appearance import Editor,defaults,place,decorate
from captions import Captions,srt,key_for
root=Path(os.getenv("LOCALAPPDATA",str(Path.home())))/"GenshinGuide"
DEFAULT="BV13B4j6iEio"
clock=time.monotonic

def url(text,part):
    m=re.search(r'BV[a-zA-Z0-9]{10}',text)
    if not m:raise ValueError('请输入 BV 号或含 BV 号的链接')
    return f'https://www.bilibili.com/video/{m[0]}/?p={part}'

# 只在攻略页面的可见播放器上操作。跳转、换源和用户输入均撤销暂停归属。
JS="""(cmd)=>{
 if(location.hostname!='www.bilibili.com'||!location.pathname.startsWith('/video/'))return null;
 let v=[...document.querySelectorAll('video')].filter(e=>e.clientWidth>160&&e.videoWidth&&e.getBoundingClientRect().bottom>0).sort((a,b)=>b.clientWidth-a.clientWidth)[0];
 if(!v)return null;
 let s=window.__ggState;
 if(!s||s.v!==v){
 s=window.__ggState={v,id:performance.timeOrigin+performance.now(),rev:0,manual:0,own:false,slow:0};
 for(let k of ['seeking','emptied','ended','play'])v.addEventListener(k,()=>{s.own=false;s.rev++});
 for(let k of ['pointerdown','keydown'])document.addEventListener(k,()=>{s.own=false;s.manual++},true);
 }
 if(s.slow&&Math.abs(v.playbackRate-s.tmp)>.001)s.slow=0;
 function restore(){if(s.slow){v.playbackRate=s.slow;s.slow=0}}
 let id=[s.id,s.rev,s.manual,location.href,v.currentSrc].join('|');
 if(cmd.action&&cmd.id===id){
 let a=cmd.action;
 if(['clear','toggle','play','manualPause','seekback','seekforward'].includes(a)){s.own=false;restore()}
 if(a=='normal')restore();
 if(a=='seekback')v.currentTime=Math.max(0,v.currentTime-5);
 if(a=='seekforward')v.currentTime=Math.min(v.duration||Infinity,v.currentTime+5);
 if(a=='play'&&v.paused&&!v.ended)v.play().catch(()=>{});
 if(a=='manualPause'&&!v.paused&&!v.ended)v.pause();
 if(a=='toggle'){if(v.paused)v.play().catch(()=>{});else v.pause()}
 if(a=='pause'&&!v.paused&&v.readyState>=3&&!v.seeking&&!v.ended){
 restore();v.pause();s.own=v.paused;s.at=v.currentTime}
 if(a=='slow'&&!s.slow&&!v.paused){s.slow=v.playbackRate;s.tmp=Math.max(.25,s.slow*.75);v.playbackRate=s.tmp}
 if(a=='resume'&&v.paused&&s.own&&Math.abs(v.currentTime-s.at)<.08&&!v.ended&&!v.seeking){
 s.own=false;restore();v.play().catch(()=>{})}
 }
 let r=v.getBoundingClientRect(),z=Math.min(r.width/v.videoWidth,r.height/v.videoHeight);
 let w=v.videoWidth*z,h=v.videoHeight*z;
 return {id,source:[s.id,location.pathname,location.search,v.currentSrc].join("|"),ended:v.ended,seeking:v.seeking,t:v.currentTime,duration:v.duration,paused:v.paused,own:s.own,slow:!!s.slow,
 ok:!v.ended&&!v.seeking&&v.readyState>=(v.paused?2:3),
 x:r.x+(r.width-w)/2,y:r.y+(r.height-h)/2,w,h};
}"""
from hud import center,PRESETS,Preview,Trail,Radar,FLAGS,pix,crop
def game_frame(cap):
    h=win.GetForegroundWindow()
    if not game_window(h) or win.IsIconic(h) or win.GetForegroundWindow()!=h:
        raise ValueError('请切回原神窗口，保持小地图可见')
    _,_,w,hg=win.GetClientRect(h)
    x,y=win.ClientToScreen(h,(0,0))
    return (h,x,y,w,hg),np.asarray(cap.grab((x,y,x+round(w*.26),y+round(hg*.36))))[:,:,:3].copy()

def analyse(matcher,trail,game,video,t):
    result=matcher.match(game,video)
    path=trail.step(game,result,t) if result else []
    return result,path

class Transfer:
    def __init__(self):
        self.due=None
        self.held=False
        self.count=0
        self.seen=False
    def observe(self,text,now,paused):
        hit=bool(re.search('传送(?:到|点|點)', ''.join(text.split())))
        if hit and not self.seen and not paused and self.due is None and not self.held:
            self.due=now+5
        self.seen=hit
        if paused and not self.held:self.due=None
        return self.due is not None and now>=self.due and not paused
    def hold(self):
        self.held=True
        self.due=None
        self.count=0
    def ready(self,valid):
        self.count=self.count+1 if valid and self.held else 0
        return self.count>=3


class KeywordPause:
    """Pause once when a subtitle keyword appears, until the user resumes."""
    def __init__(self,keyword='镇守'):
        self.keyword=keyword
        self.seen=False
        self.held=False
    def observe(self,text,paused):
        hit=self.keyword in ''.join(str(text).split())
        trigger=hit and not self.seen and not self.held and not paused
        self.seen=hit
        return trigger
    def hold(self):
        self.held=True
    def resume(self):
        self.held=False
    def reset(self):
        self.seen=False
        self.held=False

class Engine(QThread):
    diagnostics=Signal(str)
    newPart=Signal(object)
    aligned=Signal(object)
    notice=Signal(str)
    status=Signal(str)
    frames=Signal(object,object)
    video=Signal(object,object)
    nav=Signal(object,object)
    view=Signal(object,object,float,float)
    ccSignal=Signal(object,str,str,object)
    def __init__(self):
        super().__init__()
        self.q=queue.Queue()
        self.cc=Captions()
        self.cues=True
        self.transfer=True
        self.align=True
        self.track=True
        self.videoFps=30
        self.videoWidth=400
        self.compat=False
        self.autopart=True
        self.pauseZhenshou=True
        self.active=self.auto=False
        self.done=False
        self.boxes=((.33,.31,.18),)*2
        self.policy=Policy()
    def action(self,a,s):
        return self.page.evaluate(JS,dict(action=a,id=s['id']))
    def control(self,a,s):
        # 每次都从同一媒体重新读状态，播放必须有时间推进。
        expected=max(0,s['t']-5) if a=='seekback' else min(s.get('duration') or math.inf,s['t']+5)
        self.action(a,s)
        for _ in range(16):
            self.page.wait_for_timeout(75)
            r=self.page.evaluate(JS,{})
            if not r or r['source']!=s['source']:return None
            if r['seeking']:continue
            if a in ('play','resume') and not r['paused'] and r['t']>s['t']+.01:return r
            if a=='manualPause' and r['paused'] and not r['own']:return r
            if a=='pause' and r['paused'] and r['own']:return r
            if a in ('seekback','seekforward') and abs(r['t']-expected)<.9:return r
        return None
    def hotCommand(self,a):
        if self.isRunning():self.q.put(a)
    def run(self):
        try:
            with sync_playwright() as pw,mss.MSS() as cap:
                context=pw.chromium.launch_persistent_context(str(root/'Edge'),channel='msedge',headless=False,no_viewport=True,chromium_sandbox=True,
                    args=['--disable-backgrounding-occluded-windows','--disable-renderer-backgrounding','--disable-background-timer-throttling'])
                try:self.loop(context,cap)
                finally:context.close()
        except Exception as e:
            self.status.emit('浏览器已关闭或启动失败，请重新打开 • '+str(e).splitlines()[0][:80])
    def loop(self,context,cap):
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.process(context,cap,pool)
    def process(self,context,cap,pool):
        p=self.page=context.pages[0] if context.pages else context.new_page()
        p.set_default_timeout(2300)
        self.cc=Captions()
        matcher=Matcher()
        lastCal=lastMatch=-100
        tp=Transfer()
        keywordPause=KeywordPause()
        prev=cache=None
        trail=Trail()
        headingFilter=HeadingFilter()
        lastView=-100
        viewKey=None
        full=job=lastKey=None
        parts=Parts()
        line=''
        hint=None
        lastTime=lastCC=lastVideo=-100
        stats=clock()
        count=0
        fps=0
        mode='等待视频'
        config=None
        rect=None
        while not self.done and not p.is_closed():
            start=clock()
            rect=cue=None
            interval=1/max(8,self.videoFps) if self.active and self.videoWidth else .11
            if self.active and self.track:interval=min(interval,.05)
            try:
                while not self.q.empty():
                    a=self.q.get_nowait()
                    s=p.evaluate(JS,{})
                    tp=Transfer()
                    if a=='toggle':
                        if not s:
                            self.notice.emit('未找到攻略播放器，请检查 Edge 页面')
                            continue
                        a='play' if s['paused'] else 'manualPause'
                    if a=='play':
                        keywordPause.resume()
                    if a in ('play','manualPause','seekback','seekforward'):
                        tp.seen=True
                        try:r=self.control(a,s) if s else None
                        except Exception:
                            self.notice.emit('播放器未响应，请核对独立 Edge 的攻略页')
                            continue
                        label={'play':'播放','manualPause':'暂停','seekback':'后退','seekforward':'前进'}[a]
                        self.notice.emit(f"{label}已确认 · {r['t']:.1f} 秒" if r else (label+'未确认，请检查播放器' if s else '未找到攻略播放器，请检查 Edge 页面'))
                    elif s:self.action('clear',s)
                    prev=cache=job=full=None
                    lastMatch=lastCC=-100
                    self.policy=Policy()
                    if a.startswith('https:'):
                        parts=Parts()
                        self.cc=Captions()
                        self.ccSignal.emit(None,'等待攻略','',())
                        p.goto(a,wait_until='commit',timeout=15000)
                if not p.url.startswith("https://www.bilibili.com/video/"):raise ValueError('请打开 B 站攻略视频')
                s=p.evaluate(JS,{})
                msg=parts.advance(p,s,start,lambda:p.evaluate(JS,{}),lambda:self.autopart and self.q.empty() and not self.done)
                if msg:
                    self.ccSignal.emit(None,msg,'',())
                    raise ValueError(msg)
                if not s or not s['ok']:raise ValueError('等待播放器就绪，请在 Edge 开始播放')
                key=key_for(p.url)
                if key and key!=lastKey:
                    lastKey=key
                    self.newPart.emit(key)
                    self.cc=Captions()
                    prev=cache=full=job=None
                    tp=Transfer()
                    lastCal=lastCC=lastMatch=-100
                    if parts.pending==key and s['paused'] and self.autopart and self.q.empty():
                        parts.pending=None
                        r=self.control('play',s)
                        if r:s=r
                        else:self.notice.emit('连播未确认，请按 ↑ 播放')
                    parts.pending=None
                if start-lastCC>=.12 or prev!=s['id']:
                    lastCC=start
                    try:
                        line,hint=self.cc.tick(p,s['t'])
                        self.ccSignal.emit(self.cc.key,self.cc.status,line,self.cc.rows)
                    except Exception:
                        line,hint='',None
                        self.ccSignal.emit(None,'字幕暂时不可用，请重读','',())
                if (self.pauseZhenshou and keywordPause.observe(line,s['paused'])
                        and self.q.empty()):
                    r=self.control('pause',s)
                    if r:
                        keywordPause.hold()
                        s=r
                        self.notice.emit('字幕识别到“镇守” · 已暂停，请手动播放')
                    else:
                        self.notice.emit('“镇守”自动暂停未确认')
                cue=hint if self.cues else None
                if prev!=s['id']:
                    if prev is not None:
                        tp=Transfer()
                        tp.seen=True
                    trail=Trail()
                    headingFilter.reset()
                    job=None
                    self.policy=Policy()
                    cache=None
                    prev=s['id']
                    if s['slow']:self.action('normal',s)
                if not self.active or not self.transfer:
                    tp=Transfer()
                elif tp.held and (not s['own'] or not s['paused']):
                    tp=Transfer()
                    tp.seen=True
                elif tp.observe(line,clock(),s['paused']) and self.q.empty():
                    r=self.control('pause',s)
                    if r:
                        tp.hold()
                        s=r
                        cache=None
                        self.policy=Policy()
                        trail=Trail()
                        headingFilter.reset()
                        job=None
                        self.notice.emit('传送暂停已确认 · 等待地图')
                    else:
                        tp=Transfer()
                        tp.seen=True
                        self.notice.emit('传送暂停未确认')
                width=self.videoWidth if self.active else 0
                cfg=(width,self.compat)
                if cfg!=config:
                    config=cfg
                    cache=full=job=None
                need_map=cache is None or (not s['paused'] and start-lastVideo>=.13)
                need_frame=width and (full is None or not s['paused'] and s['t']!=lastTime)
                if need_map or need_frame:
                    frame,roi,mode=capture(p,s,width if need_frame else 0,need_map,self.compat)
                    if frame is not None:
                        full=frame
                        lastTime=s['t']
                        count+=1
                    if start-stats>=1:
                        fps=round(count/(start-stats))
                        stats,count=start,0
                    if roi is not None:
                        cache=roi
                        lastVideo=start
                        self.frames.emit(None,roi)
                vi=cache
                if self.active:
                    # 视角独立于慢速视频配准，暂停播放或原地转镜头时仍然采样。
                    sample=None
                    if self.track and start-lastView>=.045:
                        sample=game_frame(cap)
                        viewRect,viewImage=sample
                        viewBox=game_box(viewRect,self.boxes[0])
                        if viewKey!=(viewRect,viewBox) or start-lastView>.25:
                            headingFilter.reset()
                        viewKey=(viewRect,viewBox)
                        lastView=start
                        angle,quality=headingFilter.update(viewImage,viewBox)
                        self.view.emit(viewRect,angle,quality,start)
                    if job is not None and job[0].done():
                        future,old,oldRect,at,boxes=job
                        job=None
                        res,path=future.result()
                        rect=oldRect
                        if (not self.q.empty() or old['id']!=s['id'] or old['paused']!=s['paused']
                            or boxes!=self.boxes or start-at>.85 or abs(s['t']-old['t'])>1.3
                            or win.GetForegroundWindow()!=rect[0]):
                            raise ValueError('画面变化，重新确认')
                        end=s
                    else:
                        if job is None and start-lastMatch>=.13:
                            lastMatch=start
                            rect,gi=sample if sample is not None else game_frame(cap)
                            if tuple(self.boxes[0])==PRESETS[0] and abs(rect[3]/rect[4]-16/9)>.015:
                                self.boxes=(game_box(rect,self.boxes[0]),self.boxes[1])
                                self.aligned.emit(self.boxes)
                            self.frames.emit(gi,None)
                            gh,gw=gi.shape[:2]
                            vh,vw=vi.shape[:2]
                            black=(gi.max(axis=2)<12).mean()
                            dpi=ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(rect[0]))
                            self.diagnostics.emit(f'{win.GetWindowText(rect[0])[:20]}  {rect[3]}×{rect[4]} · {dpi/96:.0%} · 游戏 {gw}×{gh} 黑像素 {black:.0%} · 视频 {vw}×{vh} · {mode} {fps if width and not s["paused"] else 0} fps')
                            self.video.emit(rect,full)
                            if black>.96:raise ValueError('游戏抓屏全黑 · 请改用无边框窗口并检查遮挡')
                            if vi.max()<12:raise ValueError('视频画面全黑 · 请切换兼容截图')
                            if self.align and start-lastCal>=30:
                                lastCal=start
                                updated=[]
                                for im,box in zip((gi,vi),self.boxes):
                                    found=center(im,box)
                                    updated.append(found if found and math.dist(found[:2],box[:2])<.16 else box)
                                if tuple(updated)!=self.boxes:
                                    self.boxes=tuple(updated)
                                    self.aligned.emit(self.boxes)
                                    self.policy=Policy()
                                    trail=Trail()
                                    headingFilter.reset()
                            game=crop(gi,self.boxes[0])
                            task=pool.submit(analyse,matcher,trail,game,crop(vi,self.boxes[1]),s['t'])
                            job=(task,s,rect,start,self.boxes)
                            self.currentRect=rect
                        elif need_frame and getattr(self,'currentRect',None):
                            self.video.emit(self.currentRect,full)
                        self.msleep(max(1,round((interval-(clock()-start))*1000)))
                        continue
                    valid,cmd=self.policy.check(res,clock(),s['paused'],s['own'],s['slow'])
                    if keywordPause.held:
                        cmd=None
                    if tp.held:
                        cmd=None
                        if tp.ready(valid and bool(res)) and self.q.empty() and self.active and self.transfer and end['own']:
                            r=self.control('resume',end)
                            tp=Transfer()
                            tp.seen=True
                            self.notice.emit('地图已确认 · 继续播放' if r else '恢复未确认 · 请按 ↑')
                            if r:s=r
                            else:self.action('clear',end)
                    elif tp.due is not None:
                        cmd=None
                    elif self.auto and cmd and self.active and self.q.empty():
                        if cmd in ('pause','resume'):
                            r=self.control(cmd,end)
                            if r:s=r
                        else:self.action(cmd,end)
                    if not valid:
                        if s['slow']:self.action('normal',s)
                        raise ValueError('等待匹配 · 靠近攻略位置或重新框选')
                    x,y,n=res
                    self.nav.emit(rect,(x,y,path,cue))
                    self.diagnostics.emit(f'{win.GetWindowText(rect[0])[:20]} · 匹配 {n} 点 · 路径 {len(path)} 点')
                    d=math.hypot(x,y)/1.28
                    arrow='●' if d<4 else '→↘↓↙←↖↑↗'[round(math.atan2(y,x)*4/math.pi)%8]
                    state=('自动暂停' if s['own'] else '已暂停') if s['paused'] else ('减速' if s['slow'] else '播放')
                    self.status.emit(f'{arrow}   {d:.0f}% 半径   ·   {state}   ·   {n} 点')
                else:self.status.emit('攻略已连接 · 开始后切回游戏')
            except Exception as e:
                if rect and str(e).startswith('等待匹配'):
                    self.nav.emit(rect,(None,None,[],cue))
                else:self.nav.emit(None,None)
                job=None
                if not str(e).startswith('等待匹配'):
                    trail=Trail()
                if not isinstance(e,ValueError) or not str(e).startswith('等待匹配'):
                    self.policy=Policy()
                tp.count=0
                self.status.emit('传送暂停 · 等待地图连续匹配' if tp.held else str(e).splitlines()[0][:65] or '等待画面')
                try:
                    st=p.evaluate(JS,{})
                    if st and st['slow']:self.action('normal',st)
                except Exception:pass
            self.msleep(max(1,round((interval-(clock()-start))*1000)))

class Window(QWidget):
    arrow=Signal(int)
    def __init__(self):
        super().__init__()
        self.setWindowTitle('行迹 TrailGuide  ·  原神攻略助手')
        self.cfg=QSettings('GenshinGuide','Runner')
        self.engine=Engine()
        self.engine.aligned.connect(self.autoAligned)
        self.overlay=QLabel('',None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowTransparentForInput|Qt.WindowDoesNotAcceptFocus)
        self.overlay.setStyleSheet('background:#102127;color:#92f1cf;font: bold 18px "Microsoft YaHei";padding:12px;border-radius:8px')
        self.overlay.move(540,32)
        self.ccHud=QLabel('',None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowTransparentForInput|Qt.WindowDoesNotAcceptFocus)
        self.ccHud.setAttribute(Qt.WA_ShowWithoutActivating)
        self.ccHud.setAlignment(Qt.AlignCenter)
        self.ccHud.setTextFormat(Qt.PlainText)
        self.ccHud.setWordWrap(True)
        self.ccHud.setStyleSheet('background:rgba(5,16,24,215);padding:7px 18px;border-radius:8px')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(24,20,24,24)
        layout.setSpacing(8)
        def row(*items):
            l=QHBoxLayout()
            for item in items:l.addWidget(item if isinstance(item,QWidget) else QLabel(item))
            layout.addLayout(l)
        outer=layout
        self.tabs=QTabWidget()
        def tab(name):
            nonlocal layout
            if layout is not outer:layout.addStretch()
            panel=QWidget()
            self.tabs.addTab(panel,name)
            layout=QVBoxLayout(panel)
            layout.setContentsMargins(16,16,16,16)
            layout.setSpacing(12)
        def remember(box,name,default=True,attr=None):
            def update(value):
                self.cfg.setValue(name,int(value))
                if attr:setattr(self.engine,attr,value)
            box.setChecked(bool(int(self.cfg.value(name,int(default)))))
            if attr:setattr(self.engine,attr,box.isChecked())
            box.toggled.connect(update)
        def spin(key,minval,maxval,default,suffix):
            box=QSpinBox()
            box.setRange(minval,maxval)
            box.setValue(int(self.cfg.value(key,default)))
            box.setSuffix(suffix)
            box.valueChanged.connect(lambda value:self.cfg.setValue(key,value))
            return box
        self.link=QLineEdit(self.cfg.value('link',DEFAULT))
        self.part=QSpinBox()
        self.part.setRange(1,999)
        self.part.setValue(int(self.cfg.value('part',2)))
        self.link.textChanged.connect(self.parse)
        def button(t,f):
            b=QPushButton(t)
            b.clicked.connect(f)
            return b
        self.modeToggle=QCheckBox('深色模式')
        self.modeToggle.setChecked(str(self.cfg.value('theme','dark'))!='light')
        self.modeToggle.toggled.connect(self.applyTheme)
        self.link.returnPressed.connect(self.open)
        row('攻略',self.link,'P',self.part,button('粘贴并打开',self.pasteAndOpen),button('打开 Edge',self.open),self.modeToggle)
        outer.addWidget(self.tabs)
        tab('跟跑与校准')
        self.track=QCheckBox('带路标记 · 跟随白色视角扇形')
        self.track.setToolTip('按小地图白色扇形的朝向换算带路方向。扇形不清晰时隐藏方向标记，保留小地图轨迹。')
        self.ring=QCheckBox('未匹配时显示校准圈')
        remember(self.track,'track',True,'track')
        remember(self.ring,'ring')
        row(self.track,self.ring)
        self.ccRows=()
        self.ccKey=None
        self.ccLabel=QLabel('在独立 Edge 登录后可重读字幕')
        self.ccLabel.setMinimumWidth(276)
        self.ccToggle=QCheckBox('字幕方位')
        self.ccToggle.setChecked(True)
        self.ccToggle.toggled.connect(lambda v:setattr(self.engine,'cues',v))
        self.ccSave=button('导出 SRT',self.exportCC)
        self.ccSave.setEnabled(False)
        remember(self.ccToggle,'ccToggle',True,'cues')
        self.styles=defaults()
        self.styles[0].update(size=int(self.cfg.value('ccSize',22)),fg=self.cfg.value('ccColor','#69ddff'))
        self.styles=json.loads(self.cfg.value('styles022',json.dumps(self.styles)))
        for label in (self.ccHud,self.overlay):
            label.setAttribute(Qt.WA_TranslucentBackground)
            label.setAttribute(Qt.WA_ShowWithoutActivating)
            label.setTextFormat(Qt.PlainText)
        self.tpBox=QCheckBox('传送到 / 传送点 · 5 秒后暂停')
        self.zhenshouBox=QCheckBox('字幕出现“镇守”时自动暂停，需手动播放')
        self.alignBox=QCheckBox('30 秒自动校准')
        for b,field in ((self.tpBox,'transfer'),(self.alignBox,'align')):
            b.setChecked(True)
            b.toggled.connect(lambda on,f=field:setattr(self.engine,f,on))
        self.zhenshouBox.setChecked(bool(int(self.cfg.value('zhenshouPause',1))))
        self.zhenshouBox.toggled.connect(lambda on:(setattr(self.engine,'pauseZhenshou',on),
                                                     self.cfg.setValue('zhenshouPause',int(on))))
        remember(self.tpBox,'tpBox',True,'transfer')
        remember(self.alignBox,'alignBox',True,'align')
        self.ccText=QLabel('等待播放 · 蓝色箭头为字幕口令')
        self.ccText.setTextFormat(Qt.PlainText)
        self.ccText.setFixedWidth(760)
        self.ccText.setStyleSheet('color:#69ddff;background:#192d3a;padding:7px')

        self.engine.ccSignal.connect(self.setCC)
        row('游戏  /  切回原神后采集','攻略  /  建议网页全屏')
        boxes=json.loads(self.cfg.value('boxes2',json.dumps(PRESETS)))
        self.panels=[Preview(b) for b in boxes]
        row(*self.panels)
        row('点圆心，拖动或滚轮调整半径',self.alignBox,button('恢复预设',self.restore),button('保存校准图',self.export))
        row('黄线为轨迹，红点为目标，绿圈表示跟上。蓝箭头为字幕方位。虚线圈表示尚未匹配。')
        tab('视频浮窗')
        self.autopart=QCheckBox('播完后自动进入同一视频的下一 P')
        self.compat=QCheckBox('强制兼容截图')
        remember(self.autopart,'autopart',True,'autopart')
        remember(self.compat,'forceCapture',False,'compat')
        row(self.autopart,self.compat)
        self.beacon=Beacon()
        self.viewSample=self.navTarget=None
        self.engine.view.connect(self.updateView)
        self.track.toggled.connect(self.refreshBeacon)
        self.pip=QLabel(None,FLAGS)
        self.pip.setAttribute(Qt.WA_ShowWithoutActivating)
        self.radar=Radar()
        self.corner=QComboBox()
        self.corner.addItems(['右下角','右上角','左下角','关闭视频窗','自定义位置'])
        self.corner.setCurrentIndex(int(self.cfg.value('pipCorner',2)))
        self.sizeBox=spin('pipWidth',180,1600,420,' px')
        self.fpsBox=spin('videoFps',8,60,30,' fps')
        self.setVideoFps(self.fpsBox.value())
        self.fpsBox.valueChanged.connect(self.setVideoFps)
        self.pipX=spin('pipX',0,100,2,' %')
        self.pipY=spin('pipY',0,100,96,' %')
        self.sizeBox.valueChanged.connect(self.configureVideo)
        self.corner.currentIndexChanged.connect(self.configureVideo)
        self.configureVideo()
        self.engine.video.connect(self.display)
        self.engine.nav.connect(self.paintMap)
        self.timer=QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.guard)
        self.timer.start()
        self.lastFrame=0
        self.gameID=0
        self.gameX=self.gameY=self.gameW=self.gameH=0
        row('视频窗',self.corner,'宽度',self.sizeBox,'目标帧率',self.fpsBox)
        row('自定义水平位置',self.pipX,'垂直位置',self.pipY)
        self.runBtn=button('开始跟跑',self.toggle)
        self.check=QCheckBox('自动减速和暂停 / 恢复')
        self.check.toggled.connect(self.sync)
        self.runBtn.setStyleSheet('background:#65e8c1;color:#102631')
        self.label=QLabel('等待打开攻略   ·   距离按小地图半径显示')
        self.label.setWordWrap(True)
        for panel in self.panels:panel.changed.connect(self.save)
        self.engine.boxes=tuple(p.box for p in self.panels)
        self.keys={37:lambda:self.engine.hotCommand('seekback'),39:lambda:self.engine.hotCommand('seekforward'),38:lambda:self.engine.hotCommand('toggle'),40:self.togglePip}
        self.hud=True
        self.alpha=QSlider(Qt.Horizontal)
        self.alpha.setRange(20,100)
        self.alpha.setValue(int(self.cfg.value('videoOpacity',100)))
        self.pip.setWindowOpacity(self.alpha.value()/100)
        self.alpha.valueChanged.connect(self.videoAlpha)
        row('视频窗不透明度',self.alpha,button('同步到字幕和状态框',self.shareAlpha))
        row('宽度按屏幕逻辑像素设置，高度随视频比例调整。实际帧率见诊断页。')
        row('取帧异常时试用兼容截图，并保持独立 Edge 的播放器完整可见。')
        tab('字幕与外观')
        row(self.ccLabel,self.ccToggle,button('重读字幕',self.retryCC),self.ccSave)
        row(self.ccText)
        row(self.tpBox,self.zhenshouBox,button('字幕与状态框 · 外观和位置',self.editStyle))
        row('传送暂停后，连续确认地图位置才会恢复播放。手动暂停始终优先。')
        self.assist=Assist(self.cfg)
        self.tabs.addTab(self.assist,'游戏辅助')
        tab('按键与诊断')
        self.hot=QCheckBox('BGI 键盘监听 · ← 快退 · → 快进 · ↑ 播放 / 暂停 · ↓ 显示 / 隐藏视频')
        self.hot.toggled.connect(lambda b:self.cfg.setValue('bgiGuideKeys',int(b)))
        self.hot.setChecked(bool(int(self.cfg.value('bgiGuideKeys',1))))
        self.arrow.connect(self.press,Qt.QueuedConnection)
        self.keyboard=KeyboardMonitor(self.arrow.emit)
        self.gameCount=0
        self.gameSeen=False
        self.ownLevel=privilege()
        self.gameLevel='待检测'
        self.levelWindow=None
        self.lastArrow=''
        self.lastCorner=2
        self.inputTimer=QTimer(self)
        self.inputTimer.setTimerType(Qt.PreciseTimer)
        self.inputTimer.setInterval(150)
        self.inputTimer.timeout.connect(self.scan)
        self.inputTimer.start()
        row(self.hot)
        self.ccHud.hide()
        self.feedback=QLabel('等待 BGI 方向键')
        self.engine.notice.connect(self.notify)
        self.keyState=QLabel('等待连接')
        row(self.keyState,self.feedback)
        self.lastGame=QLabel(f'助手{self.ownLevel} · 尚未识别到原神前台')
        row(self.lastGame)
        self.diag=QLabel('等待采样 · 在跟跑状态切回原神，随后回到此页查看上次采集')
        self.diag.setWordWrap(True)
        self.diag.setTextFormat(Qt.PlainText)
        self.engine.diagnostics.connect(self.diag.setText)
        self.engine.newPart.connect(self.selectPart)
        row(self.diag)
        self.hudInfo=QLabel("尚未绘制小地图")
        self.hudInfo.setWordWrap(True)
        row(self.hudInfo)
        self.lastMatchInfo=QLabel('正在等待第一次游戏采集')
        self.lastMatchInfo.setWordWrap(True)
        row(self.lastMatchInfo)
        row('全黑请切换无边框窗口。看见虚线圈时请核对两边的圆心、半径和地图位置。')
        row('按键无响应时检查助手与游戏权限是否一致。')
        layout.addStretch()
        layout=outer
        row(self.runBtn,button('播放 / 暂停',lambda:self.engine.hotCommand('toggle')),self.check)
        row(self.label)
        self.noticeUntil=0
        self.applyStyle()
        self.applyTheme()
        self.engine.finished.connect(self.disconnected)
        self.engine.status.connect(self.showStatus)
        self.engine.frames.connect(self.frames)
        self.watch=QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(lambda:self.overlay.hide())
    def configureVideo(self,*_):
        i=self.corner.currentIndex()
        self.cfg.setValue('pipCorner',i)
        self.pipX.setEnabled(i==4)
        self.pipY.setEnabled(i==4)
        self.engine.videoWidth=0 if i==3 else self.sizeBox.value()
        if i==3:self.pip.hide()
    def pasteAndOpen(self):
        pasted=QApplication.clipboard().text().strip()
        if not re.search(r'BV[a-zA-Z0-9]{10}',pasted):
            self.label.setText('剪贴板里没有 B 站 BV 视频链接')
            return
        self.link.setText(pasted)
        self.parse(pasted)
        self.open()
    def applyTheme(self,*_):
        dark=self.modeToggle.isChecked()
        self.cfg.setValue('theme','dark' if dark else 'light')
        if dark:
            bg='#111c27'; panel='#172534'; field='#233649'; fg='#e3edf4'; muted='#a9bdc9'; selected='#28475a'; accent='#65e8c1'
            preview='#0a121a'
        else:
            bg='#f2f5f8'; panel='#ffffff'; field='#e8eef3'; fg='#172532'; muted='#526574'; selected='#d9eaf0'; accent='#087f67'
            preview='#e6edf2'
        QApplication.instance().setStyleSheet(
            f'QWidget{{background:{bg};color:{fg};font:14px "Microsoft YaHei"}}'
            f'QTabWidget::pane{{background:{panel};border:1px solid {selected}}}'
            f'QTabBar::tab{{padding:10px 16px;color:{muted};background:{field}}}'
            f'QTabBar::tab:selected{{color:{accent};background:{selected};border-bottom:2px solid {accent}}}'
            f'QCheckBox{{spacing:8px}} QComboBox,QLineEdit,QSpinBox{{background:{field};color:{fg};padding:8px;border:1px solid {selected};border-radius:6px}}'
            f'QPushButton{{background:{field};color:{accent};padding:9px;border:1px solid {selected};border-radius:6px;font-weight:bold}}'
            f'QPushButton:hover{{background:{selected}}} Preview{{background:{preview};border-radius:8px}}'
            f'QSlider::groove:horizontal{{background:{field};height:6px}} QSlider::handle:horizontal{{background:{accent};width:14px;margin:-5px 0;border-radius:7px}}'
        )
        self.modeToggle.setText('深色模式' if dark else '白色模式')
    def selectPart(self,key):
        if key[0] in self.link.text():
            self.part.setValue(key[1])
            self.cfg.setValue('part',key[1])
    def notify(self,text):
        self.feedback.setText(text)
        self.noticeUntil=0
        self.showStatus(text)
        self.noticeUntil=clock()+1.6
    def autoAligned(self,boxes):
        if self.engine.boxes!=boxes:return
        for panel,box in zip(self.panels,boxes):
            panel.box=box
            panel.updateImage()
        self.cfg.setValue('boxes2',json.dumps(self.engine.boxes))
    def retryCC(self):
        if not self.engine.isRunning():return self.ccLabel.setText('请先打开 Edge')
        self.engine.cc.retry=True
        self.setCC(None,'正在重读…','',())
    def setCC(self,key,status,line,rows):
        self.ccRows,self.ccKey=rows,key
        self.ccSave.setEnabled(bool(key and rows))
        self.ccHud.setText(line or '')
        if not line:self.ccHud.hide()
        label=(f'P{key[1]} · ' if key else '')+status
        if rows:label+=f' · {len(rows)} 条'
        elif line:label='网页实时字幕 · 无完整时间轴'
        self.ccLabel.setText(label)
        self.ccText.setText(self.fontMetrics().elidedText(line or '蓝色箭头为字幕口令 · 黄箭头为视觉定位',Qt.ElideRight,738))
    def videoAlpha(self,n):
        self.cfg.setValue('videoOpacity',n)
        self.pip.setWindowOpacity(n/100)
    def setVideoFps(self,value):
        try:self.engine.videoFps=max(1,int(value))
        except (TypeError,ValueError):return
        self.cfg.setValue('videoFps',self.engine.videoFps)
    def shareAlpha(self):
        for st in self.styles:st['alpha']=self.alpha.value()
        self.applyStyle()
    def editStyle(self):
        dlg=Editor(self)
        if dlg.exec():
            self.styles=dlg.styles
            self.applyStyle()
        dlg.deleteLater()
    def applyStyle(self):
        self.cfg.setValue('styles022',json.dumps(self.styles))
        for label,st in zip((self.ccHud,self.overlay),self.styles):
            decorate(label,st)
        self.ccText.setStyleSheet(f"color:{self.styles[0]['fg']};background:#192d3a;padding:7px")
    def togglePip(self):
        i=self.corner.currentIndex()
        if i==3:
            self.corner.setCurrentIndex(self.lastCorner)
            self.notify('视频窗已开启' if self.engine.active else '视频窗已开启，请开始跟跑')
        else:
            self.lastCorner=i
            self.corner.setCurrentIndex(3)
            self.pip.hide()
            self.notify('视频窗已隐藏')
    def press(self,k):
        if not self.keyboard.handle or not self.engine.isRunning() or not self.hot.isChecked():return
        self.gameSeen=True
        self.gameCount+=1
        self.lastArrow={37:'←',38:'↑',39:'→',40:'↓'}[k]
        if k!=40:self.notify('已收到 '+self.lastArrow+' · 等待播放器确认')
        self.keys[k]()
    def scan(self):
        enabled=bool(self.hot.isChecked() and self.engine.isRunning())
        if enabled!=bool(self.keyboard.handle):
            error=self.keyboard.enable(enabled)
            if error:
                self.hot.setChecked(False)
                self.keyState.setText(f'键盘监听失败 · Windows {error}')
                return
        if not enabled:
            self.keyState.setText('等待打开攻略' if self.hot.isChecked() else '键盘监听关闭')
            return
        hwnd=win.GetForegroundWindow()
        isGame=game_window(hwnd)
        if isGame and hwnd!=self.levelWindow:
            self.gameLevel=privilege(hwnd)
        self.levelWindow=hwnd if isGame else None
        self.gameSeen |= isGame
        self.keyState.setText('方向键已启用' if isGame else '监听中 · 等待切回原神')
        status='原神在前台' if isGame else ('曾识别到原神前台' if self.gameSeen else '尚未识别到原神前台')
        self.lastGame.setText(f'助手{self.ownLevel} · 游戏{self.gameLevel} · {status} · 游戏内收到 {self.gameCount} 次 {self.lastArrow}')
    def exportCC(self):
        if not self.ccRows or not self.ccKey:return
        key,rows=self.ccKey,self.ccRows
        name=f'{key[0]}-P{key[1]}.srt'
        f,_=QFileDialog.getSaveFileName(self,'保存当前分 P 字幕',name,'SubRip (*.srt)')
        if f:
            try:Path(f).write_text(srt(rows),encoding='utf-8-sig')
            except OSError as e:QMessageBox.warning(self,'保存失败',str(e))
    def restore(self):
        for panel,box in zip(self.panels,PRESETS):
            panel.box=box
            panel.updateImage()
        self.save()
    def guard(self):
        if self.beacon.isVisible() and not self.freshView():
            self.beacon.hide()
        if not self.engine.active or not self.hud or win.GetForegroundWindow()!=self.gameID or clock()-self.lastFrame>1.1:
            self.ccHud.hide()
            self.radar.hide()
            self.beacon.hide()
            self.pip.hide()
            self.overlay.hide()
    def display(self,rect,im):
        self.gameID,x,y,w,h=logical_rect(rect)
        self.gameX,self.gameY,self.gameW,self.gameH=x,y,w,h
        if self.ccHud.text() and self.engine.active and self.hud and self.gameID==win.GetForegroundWindow():
            self.ccHud.setFixedWidth(min(int(w*.68),self.ccHud.fontMetrics().horizontalAdvance(self.ccHud.text())+54))
            self.ccHud.setFixedHeight(max(self.ccHud.sizeHint().height(),self.ccHud.heightForWidth(self.ccHud.width())))
            place(self.ccHud,self.styles[0],(x,y,w,h))
            self.ccHud.show()
        self.lastFrame=clock()
        if not self.engine.active or not self.hud or self.gameID!=win.GetForegroundWindow():return
        i=self.corner.currentIndex()
        if i==3 or im is None:return self.pip.hide()
        width=max(1,min(self.sizeBox.value(),w-36,int((h-58)*im.shape[1]/im.shape[0])))
        a=pix(im)
        if width!=a.width():a=a.scaledToWidth(width,Qt.SmoothTransformation)
        self.pip.setPixmap(a)
        self.pip.setFixedSize(a.size())
        if i==4:
            place(self.pip,dict(x=self.pipX.value(),y=self.pipY.value()),(x,y,w,h))
        else:
            self.pip.move(x+(16 if i==2 else w-a.width()-16),y+(20 if i==1 else h-a.height()-38))
        self.pip.show()
        keep_topmost(self.pip)
    def freshView(self):
        now=clock()
        return (self.viewSample is not None and self.navTarget is not None
                and self.viewSample[0]==self.navTarget[0]
                and now-self.viewSample[3]<.25 and now-self.navTarget[2]<.45)
    def updateView(self,rect,angle,quality,at):
        self.viewSample=(rect,angle,quality,at)
        self.refreshBeacon()
    def refreshBeacon(self):
        if not (self.track.isChecked() and self.engine.active and self.hud and self.freshView()):
            return self.beacon.hide()
        rect,data,_=self.navTarget
        if rect[0]!=win.GetForegroundWindow():return self.beacon.hide()
        angle, quality = self.viewSample[1:3]
        self.beacon.guide(logical_rect(rect), (*data, angle, quality))
        if angle is not None:
            self.hudInfo.setText(
                f'白扇方向 {round(math.degrees(angle)) % 360}° · 置信度 {quality:.0%} · 相对路线提示已更新'
            )
    def paintMap(self,rect,data):
        if not data or not self.engine.active or not self.hud or rect[0]!=win.GetForegroundWindow():
            self.navTarget=None
            self.beacon.hide()
            return self.radar.hide()
        self.navTarget=(rect,data,clock())
        self.refreshBeacon()
        rect=logical_rect(rect)
        if data[0] is None and data[3] is None and not self.ring.isChecked():
            self.hudInfo.setText('地图尚未匹配 · 校准圈已关闭')
            return self.radar.hide()
        _,x,y,w,h=rect
        u,v,r=self.engine.boxes[0]
        rw,rh=round(w*.26),round(h*.36)
        R=round(r*rw)
        self.radar.setGeometry(x+round(u*rw)-R,y+round(v*rh)-R,2*R,2*R)
        self.radar.data=data
        self.radar.show()
        self.radar.raise_()
        self.radar.update()
        top=keep_topmost(self.radar)
        state='已请求置顶' if top else '置顶失败'
        detail='地图尚未匹配 · 请检查两边框选' if data[0] is None else f'路径 {len(data[2])} 点'
        if self.track.isChecked():
            if self.freshView() and self.viewSample[1] is not None:
                detail+=f' · 白扇 {round(math.degrees(self.viewSample[1]))%360}°（上为 0°，顺时针）'
            else:detail+=' · 白扇不清晰，已隐藏方向'
        self.hudInfo.setText(f'小地图{state} · 圆心 ({x+round(u*rw)}, {y+round(v*rh)}) · 半径 {R} · {detail}')
    def disconnected(self):
        self.engine.active=False
        self.runBtn.setText('开始跟跑')
        self.overlay.hide()
    def hideHud(self):
        self.hud=not self.hud
        self.overlay.hide()
    def export(self):
        if any(p.im is None for p in self.panels):
            return QMessageBox.information(self,'校准','需要先采集游戏和视频画面')
        dest=QFileDialog.getExistingDirectory(self,'选择校准图目录')
        if dest:
            try:
                for tag,p in zip(('game','video'),self.panels):
                    cv.imencode('.png',p.im)[1].tofile(str(Path(dest)/f'{tag}-{time.time_ns()}.png'))
            except OSError as e:QMessageBox.warning(self,'保存失败',str(e))
    def parse(self,t):
        v=parse_qs(urlparse(t).query).get('p',['1'])[0]
        self.part.setValue(int(v) if v.isdigit() and len(v)<4 else 1)
    def save(self):
        self.engine.boxes=tuple(p.box for p in self.panels)
        self.cfg.setValue('boxes2',json.dumps(self.engine.boxes))
        self.engine.q.put('reset')
    def frames(self,g,v):
        for panel,img in zip(self.panels,(g,v)):
            if img is not None:panel.updateImage(img)
    def open(self):
        try:u=url(self.link.text(),self.part.value())
        except ValueError as e:return self.label.setText(str(e))
        self.cfg.setValue('link',u.split('/')[4])
        self.cfg.setValue('part',self.part.value())
        if self.engine.active:self.toggle()
        self.setCC(None,'正在打开…','',())
        self.engine.q.put(u)
        self.label.setText('正在连接独立 Edge…')
        if not self.engine.isRunning():self.engine.start()
    def toggle(self):
        if not self.engine.isRunning():return self.label.setText('请先打开攻略')
        self.engine.active=not self.engine.active
        self.engine.q.put('reset')
        self.runBtn.setText('停止跟跑' if self.engine.active else '开始跟跑')
        if not self.engine.active:self.overlay.hide()
    def sync(self,b):
        self.engine.auto=b
        self.engine.q.put('reset')
    def showStatus(self,t):
        if clock()<self.noticeUntil:return
        self.label.setText(t)
        if self.engine.active and '请切回原神' not in t:self.lastMatchInfo.setText('上次状态   '+t)
        if self.engine.active and self.hud and self.gameID==win.GetForegroundWindow():
            self.overlay.setText(t)
            self.overlay.adjustSize()
            place(self.overlay,self.styles[1],(self.gameX,self.gameY,self.gameW,self.gameH))
            self.overlay.show()
            self.watch.start(2000)
    def closeEvent(self,e):
        self.overlay.hide()
        self.ccHud.hide()
        self.radar.hide()
        self.pip.hide()
        self.beacon.hide()
        self.assist.shutdown()
        self.inputTimer.stop()
        self.keyboard.close()
        self.engine.done=True
        if self.engine.isRunning():
            e.ignore()
            self.hide()
            QTimer.singleShot(250,self.close)
        else:
            QApplication.quit()

if __name__=='__main__':
    try:ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:pass
    app=QApplication(sys.argv)
    app.setApplicationName('行迹 TrailGuide')
    app.setOrganizationName('TrailGuide')
    icon_path=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'branding'/'xingji-trailguide.ico'
    app.setWindowIcon(QIcon(str(icon_path)))
    app.setStyle('Fusion')
    window=Window()
    window.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    if '--check' in sys.argv:QTimer.singleShot(350,window.close)
    sys.exit(app.exec())

