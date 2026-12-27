from main import KeywordPause, Transfer
def test_transfer():
 t=Transfer()
 assert not t.observe('现在传送到锚点',10,False)
 assert not t.observe('传送到',14.99,False)
 assert t.observe('',15,False)
 t.hold()
 assert not t.observe('',17,True)
 assert not any(t.ready(v) for v in [False,True,True,False,True,True])
 assert t.ready(True)
def test_user_pause():
 t=Transfer()
 t.observe('传送到',0,False)
 assert not t.observe('',3,True)
 assert not t.observe('',6,False)
def test_teleport_point():
 for line in ('前方传送点','传 送 点','传送到这个传送点','传送點'):
  t=Transfer()
  assert not t.observe(line,11,False)
  assert not t.observe(line,15.99,False)
  assert t.observe(line,16,False)
  t.hold()
  assert not t.observe(line,22,True)
  assert not t.observe(line,23,False)


def test_keyword_pause_holds_until_manual_resume():
 p=KeywordPause()
 assert p.observe('字幕：镇守此门',False)
 p.hold()
 assert p.held
 assert not p.observe('字幕：镇守此门',True)
 p.resume()
 assert not p.observe('字幕：镇守此门',False)
 assert not p.observe('继续前进',False)
 assert p.observe('镇守下一处',False)
