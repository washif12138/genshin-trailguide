import numpy as np
from hud import Trail

def test_consumes_only_path_passed_by_player():
    trail=Trail()
    trail.points=[(1,30.,0.),(2,60.,0.),(3,90.,0.)]
    trail.last=np.zeros((180,180,3),dtype=np.uint8)
    trail.matcher.match=lambda game,old:(-20.,0.,20)
    path=trail.step(np.zeros((180,180,3),dtype=np.uint8),(70.,0.,12),4)
    assert [p[1] for p in path]==[40.,70.]

def test_far_path_remains_visible_without_player_progress():
    trail=Trail()
    trail.points=[(1,70.,0.),(2,110.,0.)]
    trail.last=np.zeros((180,180,3),dtype=np.uint8)
    trail.matcher.match=lambda game,old:(0.,0.,20)
    path=trail.step(np.zeros((180,180,3),dtype=np.uint8),(120.,0.,12),3)
    assert [p[1] for p in path]==[70.,110.,115.,120.]


def test_video_route_jump_is_interpolated_and_stationary_player_does_not_consume():
    trail=Trail()
    trail.matcher.match=lambda game,old:(0.,0.,20)
    game=np.zeros((180,180,3),dtype=np.uint8)
    trail.step(game,(80.,0.,12),1)
    trail.step(game,(40.,0.,12),2)
    path=trail.step(game,(-10.,0.,12),3)
    assert path[0][1] == 80.
    assert path[-1][1] == -10.
    assert len(path) > 3
