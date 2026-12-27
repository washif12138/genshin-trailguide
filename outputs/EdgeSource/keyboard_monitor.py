"""Low-level Windows keyboard monitor, following BetterGI's KeyboardMonitor path."""
import ctypes as c
from ctypes import wintypes as w
import win32gui as win
from gamekeys import game_window

u=c.WinDLL('user32',use_last_error=True)
LRESULT=c.c_ssize_t
ULONG_PTR=c.c_size_t
PROC=c.WINFUNCTYPE(LRESULT,c.c_int,w.WPARAM,w.LPARAM)
class KBD(c.Structure):
    _fields_=[('vkCode',w.DWORD),('scanCode',w.DWORD),('flags',w.DWORD),
              ('time',w.DWORD),('extra',ULONG_PTR)]
u.SetWindowsHookExW.argtypes=(c.c_int,PROC,w.HINSTANCE,w.DWORD)
u.SetWindowsHookExW.restype=w.HHOOK
u.CallNextHookEx.argtypes=(w.HHOOK,c.c_int,w.WPARAM,w.LPARAM)
u.CallNextHookEx.restype=LRESULT
u.UnhookWindowsHookEx.argtypes=(w.HHOOK,)
k=c.WinDLL('kernel32',use_last_error=True)
k.GetModuleHandleW.argtypes=(w.LPCWSTR,)
k.GetModuleHandleW.restype=w.HMODULE
class KeyboardMonitor:
    def __init__(self,callback):
        self.callback=callback
        self.handle=None
        self.down=set()
        self.proc=PROC(self.dispatch)
    def enable(self,on):
        on=bool(on)
        if on==bool(self.handle):return 0
        self.down.clear()
        if on:
            self.handle=u.SetWindowsHookExW(13,self.proc,k.GetModuleHandleW(None),0)
            return 0 if self.handle else c.get_last_error() or -1
        h,self.handle=self.handle,None
        return 0 if u.UnhookWindowsHookEx(h) else c.get_last_error() or -1
    def dispatch(self,code,message,param):
        try:
            if code>=0 and message in (0x100,0x104,0x101,0x105):
                data=c.cast(param,c.POINTER(KBD)).contents
                key=int(data.vkCode)
                if data.flags&0x10:return u.CallNextHookEx(self.handle,code,message,param)
                down=message in (0x100,0x104)
                if key in (37,38,39,40):
                    if not down:self.down.discard(key)
                    elif key not in self.down:
                        self.down.add(key)
                        if game_window(win.GetForegroundWindow()):
                            self.callback(key)
        except Exception:
            pass
        return u.CallNextHookEx(self.handle,code,message,param)
    def close(self):
        if self.handle:self.enable(False)
        self.proc=None
