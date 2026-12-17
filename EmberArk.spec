# -*- mode: python ; coding: utf-8 -*-
"""Build a native desktop EXE and its hidden console worker in one folder."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all


project = Path(SPECPATH)
site_packages = project / ".venv" / "Lib" / "site-packages"
datas = [(str(path), 'external_click/' + path.relative_to(site_packages / 'click').parent.as_posix())
         for path in (site_packages / 'click').rglob('*')
         if path.is_file() and '__pycache__' not in path.parts and path.suffix not in ('.pyc', '.pyo')]
binaries = []
hiddenimports = [
    "main", "FSM_action", "src.message_input_worker", "pythoncom",
    "win32com", "win32com.client", "windows_capture", "win32job", "win32event",
    "src.box_component_collector", "frida", "_frida",
]
for package in ("paddle", "paddleocr", "windows_capture", "frida"):
    package_data, package_binaries, package_hidden = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [str(project / "desktop_app.py")],
    pathex=[str(project)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "IPython", "matplotlib.tests"],
    noarchive=False,
)
pyz = PYZ(a.pure)

gui = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="EmberArk",
    icon=str(project / 'assets' / 'hearthbeat.ico'),
    console=False,
    uac_admin=True,
)
worker = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="EmberArkWorker",
    icon=str(project / 'assets' / 'hearthbeat.ico'),
    console=True,
)

coll = COLLECT(
    gui, worker, a.binaries, a.datas,
    strip=False,
    upx=False,
    name="EmberArk",
)
