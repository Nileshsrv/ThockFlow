# -*- mode: python ; coding: utf-8 -*-
import os

block_cipher = None

added_datas = [
    ("assets", "assets"),
    ("ui", "ui"),
]

a = Analysis(
    ["app/main.py"],
    pathex=["app"],
    binaries=[],
    datas=added_datas,
    hiddenimports=["pystray._win32", "PIL._tkinter_finder"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "numpy"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# 1. One-file portable executable: dist/ThockFlow.exe
exe_onefile = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="ThockFlow",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX breaks .NET/WebView2 DLLs (startup crashes, AV false positives) and slows launch
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icon.ico",
    version="version_info.txt",
)

# 2. One-folder distribution for Inno Setup installer: dist/ThockFlow/ThockFlow.exe
exe_onedir = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ThockFlow",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX breaks .NET/WebView2 DLLs (startup crashes, AV false positives) and slows launch
    console=False,
    icon="assets/icon.ico",
    version="version_info.txt",
)

coll = COLLECT(
    exe_onedir,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,  # UPX breaks .NET/WebView2 DLLs (startup crashes, AV false positives) and slows launch
    upx_exclude=[],
    name="ThockFlow-Portable",
)
