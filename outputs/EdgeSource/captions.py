import re,math,bisect
from pathlib import Path
from urllib.parse import urlsplit,parse_qs

# 读取网页允许访问的分 P 信息和字幕，异步执行，不阻塞截图。
FETCH=r"""([key,bv,part])=>{
 if(location.hostname!=='www.bilibili.com'||location.pathname.split('/')[2]!==bv)return;
 const state=window.__guideCC={key,status:'查询字幕中',rows:[]};
 const api='https://api.bilibili.com/x/';
 async function json(url,credentials='include'){
   const r=await fetch(url,{credentials,signal:AbortSignal.timeout(8000)});
   if(!r.ok)throw Error('HTTP '+r.status);
   return await r.json()
 }
 (async()=>{
  const pages=await json(api+'player/pagelist?bvid='+bv);
  state.pages=pages.data?.map(p=>p.page);
  const item=pages.data?.find(p=>p.page===part);
  if(!item){state.status='未找到分 P，请核对链接';return}
  const cid=state.cid=String(item.cid);
  const current=()=>location.pathname.split('/')[2]===bv&&Number(new URLSearchParams(location.search).get('p')||1)===part;
  let tracks=[],login=false,success=false;
  for(const player of ['player/wbi/v2','player/v2']){
    if(!current())return;
    try{
     const info=await json(api+player+'?bvid='+bv+'&cid='+cid);
     if(info.code!==0||String(info.data?.cid)!==cid)continue;
     success=true;
     login=login||!!info.data.need_login_subtitle;
     tracks=(info.data.subtitle?.subtitles||[]).filter(s=>s.subtitle_url&&/zh|中文|汉语/i.test(s.lan+' '+s.lan_doc));
     if(tracks.length||login)break;
    }catch{}
  }
  if(!tracks.length){state.status=login?'请在独立 Edge 登录后点重读字幕':success?'未提供可读中文轨，请尝试开启 CC':'接口未返回字幕，请开启 CC 或重试';return}
  const ai=s=>/^ai-/i.test(s.lan)||/AI|自动生成/i.test(s.lan_doc);
  tracks.sort((a,b)=>Number(ai(b))-Number(ai(a)));
  for(const s of tracks){
    if(!current())return;
    try{
      const u=new URL(s.subtitle_url,location.href);
      if(u.protocol!=='https:'||!/(^|\.)(hdslb\.com|bilibili\.com)$/i.test(u.hostname))continue;
      const data=await json(u.href,'omit');
      if(!Array.isArray(data.body)||!data.body.length)continue;
      state.rows=data.body.map(t=>[t.from,t.to,t.content]);
      state.status=ai(s)?'中文 AI 字幕':'中文字幕';
      return
    }catch{}
  }
  state.status='字幕文件不可读，请在播放器开启 CC';
 })().catch(()=>{state.status='查询失败，请开启 CC 或重试'});
}"""
POLL=r"""key=>{
 const c=window.__guideCC;
 const v=window.__ggState?.v;
 let live='';
 if(v){
 live=Array.from(v.textTracks||[]).filter(t=>t.mode==='showing').flatMap(t=>Array.from(t.activeCues||[],q=>q.text)).join(' ');
 if(!live)live=Array.from(document.querySelectorAll('.bpx-player-subtitle-panel-text,.bpx-player-subtitle-panel [class*=text],.bilibili-player-video-subtitle-panel-text,.bpx-player-subtitle-wrap')).filter(n=>n.getClientRects().length).map(n=>n.innerText).join(' ');
 }
 if(!c||c.key!==key)return null;
 const rows=c.sent?null:c.rows;
 if(rows?.length)c.sent=true;
 return {rows,status:c.status,live:live.slice(0,160)}
}"""

def key_for(url):
    u=urlsplit(url)
    m=re.fullmatch('/video/(BV[a-zA-Z0-9]{10})/?',u.path)
    if u.hostname!='www.bilibili.com' or not m:return None
    p=parse_qs(u.query).get('p',['1'])[0]
    if not p.isdigit() or not 1<=int(p)<=999:return None
    return m[1],int(p)

def direction(text):
    t=re.sub(r'[\s，,、]','',text)
    if re.search('不要|别往|不是|别去|别向',t):return
    m=re.search(r'小地[图圖](?:的|往|看|朝|向|在|最|正|方位|上面看){0,4}(东北|东南|西北|西南|左上|左下|右上|右下|[东西南北上下左右]|(?:十二|十一|十|[一二两三四五六七八九]|1[012]|[1-9])(?=点|點))',t)
    if not m:return
    a=m[1]
    for words in ['北 东北 东 东南 南 西南 西 西北','上 右上 右 右下 下 左下 左 左上']:
        if a in words.split():return words.split().index(a)*45
    return (int(a) if a.isdigit() else '零 一 二 三 四 五 六 七 八 九 十 十一 十二'.split().index(a.replace('两','二')))%12*30

def clean(rows):
    result=[]
    for row in rows:
        try:
            a,b,s=row
            a,b=float(a),float(b)
            if 0<=a<b<360000 and isinstance(s,str) and s.strip():
                result.append((a,b,' '.join(s.split())))
        except (ValueError,TypeError):pass
    return tuple(sorted(result))

def stamp(t):
    n=round(t*1000)
    return f'{n//3600000:02}:{n//60000%60:02}:{n//1000%60:02},{n%1000:03}'

def srt(rows):
    return ''.join(f'{i}\n{stamp(a)} --> {stamp(b)}\n{s}\n\n' for i,(a,b,s) in enumerate(rows,1))

class Captions:
    def __init__(self):
        self.key=None
        self.rows=()
        self.live=''
        self.status='等待攻略'
        self.retry=False
    def tick(self,page,t):
        key=key_for(page.url)
        if not key:return '',None
        if self.key!=key or self.retry:
            self.__init__()
            page.evaluate(FETCH,[f'{key[0]}-{key[1]}',*key])
            self.key=key
        d=page.evaluate(POLL,f'{key[0]}-{key[1]}')
        if not d:
            self.retry=True
            self.rows=()
            return '',None
        self.status=d['status']
        if d['rows']:self.rows=clean(d['rows'])
        text=d.get('live','')
        idx=bisect.bisect_right(self.rows,(t,math.inf,''))
        cue=None
        for i in range(idx-1,max(-1,idx-5),-1):
            a,b,line=self.rows[i]
            if a<=t<b and not text:text=line
            if cue is None and t<b+1.5:
                cue=direction(line)
                if cue is None and i>0 and a-self.rows[i-1][1]<.5 and self.rows[i-1][2].endswith('小地图'):
                    cue=direction('小地图'+line)
        now=direction(text)
        return text,now if now is not None else cue
