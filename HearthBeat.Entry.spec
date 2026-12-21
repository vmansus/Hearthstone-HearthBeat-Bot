# -*- mode: python ; coding: utf-8 -*-
"""Small stable entry, shipped inside the full and file-update payloads."""
from pathlib import Path
root=Path(SPECPATH)
a=Analysis([str(root/'stable_launcher.py')],pathex=[str(root)],binaries=[],datas=[],
    hiddenimports=[],hookspath=[],hooksconfig={},runtime_hooks=[],
    excludes=['numpy','paddle','paddleocr','cv2','frida','tkinter','pytest','requests'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,a.binaries,a.datas,[],name='HearthBeat-Bot',debug=False,
    strip=False,upx=False,console=False,uac_admin=True,icon=str(root/'assets/hearthbeat.ico'))
