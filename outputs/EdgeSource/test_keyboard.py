import ctypes
from unittest.mock import patch
import keyboard_monitor as kb

def test_arrows():
    seen=[]
    monitor=kb.KeyboardMonitor(seen.append)
    def send(key,msg=0x100,flags=0):
        data=kb.KBD(vkCode=key,flags=flags)
        assert monitor.dispatch(0,msg,ctypes.addressof(data))==12
    with patch.object(kb.u,'CallNextHookEx',return_value=12), patch.object(kb,'game_window',return_value=False) as game:
        send(38)
        send(38,0x101)
        game.return_value=True
        send(38,flags=0x10)
        send(65)
        assert not seen
        for k in (37,38,39,40):
            send(k)
            send(k)
            send(k,0x101)
            send(k,0x104)
            send(k,0x105)
        assert seen==[37,37,38,38,39,39,40,40]
    monitor.close()
    monitor.close()
