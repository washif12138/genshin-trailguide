import cv2 as cv,numpy as np
from core import Matcher,Policy
def test_match():
    m=Matcher()
    rng=np.random.default_rng(35)
    a=cv.GaussianBlur(rng.integers(0,255,(320,420,3),dtype=np.uint8),(7,7),1.8)
    g=a[:256,:256]
    for x,y in [(0,0),(48,20),(76,0)]:
        v=cv.resize(a[y:y+256,x:x+256],(174,174))
        v=cv.imdecode(cv.imencode('.jpg',v,[cv.IMWRITE_JPEG_QUALITY,78])[1],1)
        z=m.match(g,v)
        print(z)
        assert z and abs(z[0]-x)<3 and abs(z[1]-y)<3
    assert m.match(g,np.zeros_like(g)) is None
def test_sync():
    for paused,owned,x,action in [(1,0,0,None),(1,1,0,'resume'),(0,0,55,'pause'),(0,0,31,'slow'),(1,1,25,None)]:
        p=Policy()
        out=[p.check((x,0,12),i*.25,paused,owned,False)[1] for i in range(7)]
        assert action in out and all(c in (None,action) for c in out)
        assert p.check(None,2,paused,owned,False)==(False,None)
