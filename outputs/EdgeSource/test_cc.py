from captions import *
def test_key():
    assert key_for('https://www.bilibili.com/video/BV13B4j6iEio/?p=2')==('BV13B4j6iEio',2)
    assert not key_for('https://example.org/video/BV13B4j6iEio/')
def test_cc():
    rows=clean([[4,5,'小地图十点钟'],[1.125,3,'小地图右上角'],[3,2,'xx']])
    assert '00:00:01,125 --> 00:00:03,000' in srt(rows)
    class Page:
        url='https://www.bilibili.com/video/BV13B4j6iEio/?p=2'
        data=rows
        def evaluate(self,fn,arg):
            if fn==POLL:return dict(status='测试',rows=self.data,live='')
    p=Page()
    cc=Captions()
    assert cc.tick(p,4.25)[1]==300
    assert cc.tick(p,2)[1]==45
    assert cc.tick(p,7)==('',None)
    p.data=[]
    p.url=p.url.replace('p=2','p=3')
    assert cc.tick(p,2)==('',None) and not cc.rows
def test_directions():
    assert direction('小地图的西南方向')==225
    assert direction('朝小地图十二点钟方向')==0
    assert direction('小地图3点方向')==90
    assert direction('不要往小地图右侧去') is None
    assert direction('继续向左') is None
