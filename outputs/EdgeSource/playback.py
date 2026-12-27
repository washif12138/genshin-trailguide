"""独立 Edge 取帧。地图细节与浮窗刷新率独立。"""
import base64
import numpy as np
import cv2 as cv
from captions import key_for

DRAW="""([width,needMap])=>{
 const s=window.__ggState,v=s?.v;
 if(!v||!v.videoWidth||!v.videoHeight||v.readyState<2||s.tainted)return null;
 const w=v.videoWidth,h=v.videoHeight;
 function read(name,x,y,out,q){
   const c=s[name]??=document.createElement('canvas');
   const height=Math.round(out*y/x);
   if(c.width!==out||c.height!==height){c.width=out;c.height=height}
   c.getContext('2d',{alpha:false,willReadFrequently:true}).drawImage(v,0,0,x,y,0,0,out,height);
   return c.toDataURL('image/jpeg',q).split(',')[1];
 }
 try{
   return [width?read('pip',w,h,Math.min(w,width),.82):null,
           needMap?read('map',w*.26,h*.36,Math.min(600,Math.round(w*.26)),.96):null]
 }catch(e){if(e.name==='SecurityError')s.tainted=true;return null}
}"""
def decode(data):
 im=cv.imdecode(np.frombuffer(data,np.uint8),1)
 if im is None:raise ValueError('视频帧解码失败')
 return im
def capture(page,s,width,need_map,compat=False):
 if not compat:
  result=page.evaluate(DRAW,[width,need_map])
  if result is not None:
   full,roi=(decode(base64.b64decode(b)) if b else None for b in result)
   if roi is None or roi.max()>10:return full,roi,'视频直采'
 if min(s['x'],s['y'])<-1:raise ValueError('请将播放器完整显示在网页中')
 w,h=s['w'],s['h']
 clip=dict(x=max(0,s['x']),y=max(0,s['y']),width=w if width else w*.26,height=h if width else h*.36)
 im=decode(page.screenshot(clip=clip,type='jpeg',quality=92,scale='css'))
 if abs(im.shape[1]-clip['width'])>3 or abs(im.shape[0]-clip['height'])>3:raise ValueError('请使用网页全屏，完整显示播放器')
 roi=im[:round(h*.36),:round(w*.26)].copy() if need_map else None
 full=cv.resize(im,(width,round(width*h/w)),interpolation=cv.INTER_AREA) if width else None
 return full,roi,'兼容截图'

PAGES="""bv=>{
 const cc=window.__guideCC;
 if(cc?.key?.startsWith(bv+'-')&&cc.pages?.length)return cc.pages;
 const data=window.__INITIAL_STATE__?.videoData;
 if(data?.bvid===bv&&data.pages?.length)return data.pages.map(p=>p.page);
 return null
}"""
QUERY="""async bv=>{
 try{const r=await fetch('https://api.bilibili.com/x/player/pagelist?bvid='+bv,{credentials:'include',signal:AbortSignal.timeout(3500)});return(await r.json()).data?.map(p=>p.page)}catch{return null}
}"""
class Parts:
 def __init__(self):
  self.ended=None;self.since=0;self.message='';self.pending=None
 def advance(self,page,s,now,read,enabled):
  key=key_for(page.url)
  if not key or not s or not s.get('ended'):
   self.ended=None;self.message='';return
  if not enabled():
   self.ended=None;return '本 P 已结束 · 连播已关闭'
  if self.ended!=(key,s['id']):
   self.ended=(key,s['id']);self.message='本 P 已结束 · 等待网站连播';self.since=now
  if now-self.since<1.6:return self.message
  bv,part=key
  pages=page.evaluate(PAGES,bv) or page.evaluate(QUERY,bv)
  self.since=now+8
  if not pages or part not in pages:self.message='分 P 列表不可用 · 稍后重试'
  elif part+1 not in pages:self.message='已播完最后一 P';self.since=float('inf')
  elif enabled() and key_for(page.url)==key:
   fresh=read()
   if fresh and fresh['id']==s['id'] and fresh['ended']:
    self.pending=(bv,part+1);self.message=f'正在打开 P{part+1}';page.goto(f'https://www.bilibili.com/video/{bv}/?p={part+1}',wait_until='commit',timeout=15000)
  return self.message

