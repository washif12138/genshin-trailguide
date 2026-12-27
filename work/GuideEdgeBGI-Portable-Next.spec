# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['../outputs/EdgeSource/main.py'],
    pathex=[],
    binaries=[],
    datas=[('../outputs/branding/xingji-trailguide.ico', 'branding')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='行迹',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    uac_admin=True,
    icon='../outputs/branding/xingji-trailguide.ico',
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
