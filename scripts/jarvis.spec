# -*- mode: python ; coding: utf-8 -*-
"""
Reproducible PyInstaller onedir specification for JARVIS v1.

NOTE ON WINDOWS APPLICATION CONTROL (WinError 4551):
Unsigned PyInstaller .exe binaries can be blocked by Windows Smart App Control / WDAC.
On locked Windows laptops, prefer `scripts/install_desktop_shortcut.ps1` (launches via
`.venv\Scripts\pythonw.exe -m jarvis.main --gui`) or sign `dist/JARVIS/JARVIS.exe`
before distribution.
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

project_root = Path(SPECPATH).resolve().parent
src_root = project_root / "src"

datas = [
    (str(project_root / "config" / "*.yaml"), "config"),
    (str(src_root / "jarvis" / "web" / "static"), "jarvis/web/static"),
    (str(src_root / "jarvis" / "native_app" / "qml"), "jarvis/native_app/qml"),
]
datas += collect_data_files("openwakeword")

icon_candidate = project_root / "data" / "jarvis_orb.ico"
icon_arg = str(icon_candidate) if icon_candidate.exists() else None

a = Analysis(
    [str(src_root / "jarvis" / "main.py")],
    pathex=[str(src_root)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "jarvis.main",
        "jarvis.cli",
        "jarvis.native_app",
        "jarvis.web",
        "jarvis.tray",
        "jarvis.rag",
        "jarvis.onboarding",
        "PySide6",
        "uvicorn",
        "starlette",
        "pypdf",
        "pycaw",
        "comtypes",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JARVIS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_arg,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="JARVIS",
)
