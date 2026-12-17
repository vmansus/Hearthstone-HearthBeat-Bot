# -*- mode: python ; coding: utf-8 -*-
"""A single downloadable EXE containing a verified, self-extracting payload."""
import os
from pathlib import Path
root=Path(SPECPATH)
payload=Path(os.environ['EMBERARK_PAYLOAD_DIR'])
name=os.environ.get('EMBERARK_RELEASE_NAME','EmberArk')
a=Analysis([str(root/'release_launcher.py')],pathex=[str(root)],
    binaries=[],datas=[(str(payload/'payload.zip'),'.'),(str(payload/'payload-info.json'),'.')],
    hiddenimports=[],hookspath=[],hooksconfig={},runtime_hooks=[],
    excludes=['numpy','paddle','paddleocr','cv2','frida','tkinter','pytest'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,a.binaries,a.datas,[],name=name,debug=False,
    strip=False,upx=False,console=False,uac_admin=True,icon=str(root/'assets/hearthbeat.ico'))
