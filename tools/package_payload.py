"""Build a clean runtime payload; exclude local settings and external game DLLs."""
import argparse,hashlib,importlib.metadata,json,re,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
COMPONENTS=('EmberArk.InputBridge.v5.dll','EmberArk.SessionTools.v34.dll','EmberArk.UiRead.v062.dll')


def sha256(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def license_inventory(directory):
    inventory=[]
    for package in importlib.metadata.distributions():
        name=package.metadata.get('Name','unknown');inventory.append(dict(name=name,version=package.version,
            license=package.metadata.get('License-Expression') or package.metadata.get('License') or 'unspecified'))
        safe=re.sub(r'[^a-zA-Z0-9_.-]','_',name)
        for index,relative in enumerate(package.files or ()):
            if not relative.name.upper().startswith(('LICENSE','COPYING','NOTICE')):continue
            path=Path(package.locate_file(relative))
            if not path.is_file() or path.stat().st_size>2*1024*1024:continue
            target=directory/safe/(str(index)+'-'+relative.name)
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(path.read_bytes())
    (directory/'inventory.json').write_text(json.dumps(sorted(inventory,key=lambda x:x['name'].lower()),ensure_ascii=False,indent=2),encoding='utf8')


def package(app,native,models,output,version):
    output.mkdir(parents=True,exist_ok=True)
    licenses=output/'third-party-licenses';licenses.mkdir(exist_ok=True);license_inventory(licenses)
    files={}
    def add(path,name):
        if not path.is_file():raise FileNotFoundError(path)
        if path.name.casefold() in {'assembly-csharp.dll','unityengine.coremodule.dll','csystem.dll','hs.dll','interception.dll','inject-util.exe'}:
            raise ValueError('External game/legacy component may not be bundled: '+path.name)
        if name in files:raise ValueError('Duplicate payload path: '+name)
        files[name]=path
    for name in ('EmberArk.exe','EmberArkWorker.exe'):add(app/name,'EmberArk/'+name)
    for path in (app/'_internal').rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix.lower() not in ('.pyc','.pyo','.pdb'):
            add(path,'EmberArk/'+path.relative_to(app).as_posix())
    add(app/'entry/HearthBeat-Bot.exe','EmberArk/entry/HearthBeat-Bot.exe')
    for name in COMPONENTS:add(native/name,'EmberArk/ui/'+name)
    for name in ('cards.json','LICENSE','THIRD_PARTY_NOTICES.md'):add(ROOT/name,'EmberArk/'+name)
    for name in ('hearthbeat.svg','hearthbeat.ico','hearthbeat.png'):
        add(ROOT/'assets'/name,'EmberArk/assets/'+name)
    for path in licenses.rglob('*'):
        if path.is_file():add(path,'EmberArk/third-party-licenses/'+path.relative_to(licenses).as_posix())
    for folder in ('det_ch_ppocrv4','rec_ch_ppocrv4','cls_ch_mobile_v2'):
        if not (models/folder/'inference.pdmodel').is_file():raise FileNotFoundError('Missing OCR model: '+folder)
        for path in (models/folder).rglob('*'):
            if path.is_file():add(path,'EmberArk/ocr_models/paddleocr/'+path.relative_to(models).as_posix())
    manifest={}
    with zipfile.ZipFile(output/'payload.zip','w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as archive:
        for name,path in sorted(files.items()):
            archive.write(path,name);manifest[name]=sha256(path)
    info=dict(version=version,sha256=sha256(output/'payload.zip'),files=manifest)
    (output/'payload-info.json').write_text(json.dumps(info,indent=2),encoding='utf8')
    print(json.dumps(dict(files=len(files),payload_bytes=(output/'payload.zip').stat().st_size,sha256=info['sha256'])))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--app',type=Path,required=True);parser.add_argument('--components',type=Path,required=True)
    parser.add_argument('--models',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--version',required=True)
    args=parser.parse_args();package(args.app.resolve(),args.components.resolve(),args.models.resolve(),args.output.resolve(),args.version)
