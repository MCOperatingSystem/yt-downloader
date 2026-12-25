# -*- mode: python -*-
# PyInstaller: YT Downloader for Windows, one folder. Built by build.ps1.
import os
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

root = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
src = os.path.join(root, "src")
sys.path.insert(0, src)
hidden, datas, binaries = [], [(os.path.join(root, "VERSION"), ".")], []
hidden += collect_submodules("yt_downloader")
datas.append((os.path.join(root, "tools"), "tools"))
# the whole standard library: yt-dlp is downloaded later and may need any of it
for m in sys.stdlib_module_names - {"antigravity", "this", "idlelib", "lib2to3", "tkinter", "turtle", "turtledemo", "test"}:
    try:
        hidden += collect_submodules(m)
    except Exception:
        pass

a = Analysis([os.path.join(root, "src/yt-downloader")], pathex=[src], hiddenimports=hidden,
             datas=datas, binaries=binaries, excludes=["tkinter"],
             runtime_hooks=[os.path.join(SPECPATH, "runtime.py")])
pyz = PYZ(a.pure)
utf8 = [("X utf8_mode=1", None, "OPTION")]  # files are UTF-8, like on Linux
icon = os.path.join(root, "data", "icon.png")
icon = icon if os.path.exists(icon) else "NONE"
gui = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="YT Downloader", console=False, icon=icon)

coll = COLLECT(gui, a.binaries, a.datas, name="YT Downloader")
