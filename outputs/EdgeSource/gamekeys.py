"""Windows 前台游戏识别。"""
import ctypes as c
from ctypes import wintypes as W
import time
import win32gui as win
import win32process
import win32api
import win32security
import os

def privilege(hwnd=None):
    try:
        pid=win32process.GetWindowThreadProcessId(hwnd)[1] if hwnd else os.getpid()
        process=win32api.OpenProcess(0x1000,False,pid)
        try:
            token=win32security.OpenProcessToken(process,8)
            try:
                elevated=win32security.GetTokenInformation(token,win32security.TokenElevation)
                return '管理员' if elevated else '普通'
            finally:
                token.Close()
        finally:
            process.Close()
    except win32api.error:
        return '权限未知'

kernel=c.WinDLL('kernel32',use_last_error=True)
kernel.OpenProcess.argtypes=(W.DWORD,W.BOOL,W.DWORD)
kernel.OpenProcess.restype=W.HANDLE
kernel.CloseHandle.argtypes=(W.HANDLE,)
kernel.QueryFullProcessImageNameW.argtypes=(W.HANDLE,W.DWORD,W.LPWSTR,c.POINTER(W.DWORD))
titles=('原神','Genshin Impact','原神·云原神')
games={'yuanshen.exe','genshinimpact.exe','genshin impact cloud game.exe','genshin impact cloud.exe'}

def game_window(hwnd):
    if not hwnd:return False
    try:
        if win.GetWindowText(hwnd).strip() in titles:return True
        pid=win32process.GetWindowThreadProcessId(hwnd)[1]
        return by_name(pid)
    except Exception:return False

_cache=(0,0,False)
def by_name(pid):
    global _cache
    now=time.monotonic()
    if _cache[0]==pid and now-_cache[1]<1:return _cache[2]
    handle=kernel.OpenProcess(0x1000,False,pid) # 只查询可执行文件名
    ok=False
    if handle:
        try:
            buf=c.create_unicode_buffer(1024)
            length=W.DWORD(len(buf))
            if kernel.QueryFullProcessImageNameW(handle,0,buf,c.byref(length)):
                ok=os.path.basename(buf.value).casefold() in games
        finally:kernel.CloseHandle(handle)
    _cache=pid,now,ok
    return ok
