"""Low-memory local build using an existing, verified Python dependency bundle.

Only project Python modules and application entry scripts are rebuilt. Dependency
code is streamed one module at a time; no OCR libraries are imported. Unmodified
runtime files are hard-linked into a separate output directory on the same drive.
Use build_emberark.ps1 for a fresh dependency build on another computer.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter,ZlibArchiveWriter

ROOT=Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0,str(ROOT))


class StreamingCode:
    def __init__(self, previous, local):
        self.previous,self.local=previous,local

    def __getitem__(self,name):
        path=self.local.get(name)
        if path is not None:return compile(path.read_text(encoding='utf8'),str(path),'exec')
        return self.previous.extract(name)


class PreservedArchive(CArchiveWriter):
    def _write_entry(self,stream,entry):
        name,source,compress,kind=entry
        if isinstance(source,bytes):
            return self._write_blob(stream,source,name,kind,compress=compress)
        return super()._write_entry(stream,entry)


def local_modules():
    from tools.export_source import source_files
    result={}
    for path in source_files():
        if path.suffix!='.py' or path.relative_to(ROOT).parts[0] in ('tests','tools'):continue
        parts=list(path.relative_to(ROOT).with_suffix('').parts)
        if parts[-1]=='__init__':parts.pop()
        result['.'.join(parts)]=path
    return result


def rebuild_executable(base,destination,pyz,temporary):
    archive=CArchiveReader(str(base))
    entries=[]
    for name,value in archive.toc.items():
        kind=value[-1];compress=bool(value[-2])
        if kind=='z':entries.append((name,str(pyz),False,kind))
        elif name=='desktop_app':entries.append((name,str(ROOT/'desktop_app.py'),compress,'s'))
        else:entries.append((name,archive.extract(name),compress,kind))
    entries.extend((option,'',False,'o') for option in archive.options)
    package=temporary/(destination.stem+'.pkg')
    PreservedArchive(str(package),entries,'python312.dll')
    with base.open('rb') as source,destination.open('wb') as output:
        output.write(source.read(archive._start_offset))
    # Resources must be changed before appending CArchive; Windows' resource
    # updater is allowed to discard overlays during a resource update.
    from PyInstaller.utils.win32.icon import CopyIcons
    from PyInstaller import config
    config.CONF['workpath']=str(temporary)
    CopyIcons(str(destination),[str(ROOT/'assets/hearthbeat.ico')])
    with destination.open('ab') as output,package.open('rb') as source:
        shutil.copyfileobj(source,output,1024*1024)
    check=CArchiveReader(str(destination)).open_embedded_archive('PYZ.pyz')
    if 'src.statistics_panel' not in check.toc:raise ValueError('New modules missing from packaged archive')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base',type=Path,default=ROOT/'dist/HSLegendArriver')
    parser.add_argument('--output',type=Path,default=ROOT/'dist-emberark/EmberArk')
    args=parser.parse_args()
    base=args.base.resolve();output=args.output.resolve()
    output.relative_to(ROOT)
    if output==base:raise ValueError('Incremental output must be separate from running deployment')
    output.mkdir(parents=True,exist_ok=True)
    import psutil
    process=psutil.Process()
    process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    allowed=process.cpu_affinity()
    if len(allowed)>2:process.cpu_affinity(allowed[-2:])
    previous=CArchiveReader(str(base/'EmberArkWorker.exe')).open_embedded_archive('PYZ.pyz')
    local=local_modules()
    entries={}
    for name,value in previous.toc.items():
        kind=value[0]
        if kind not in (0,1,3):raise ValueError('Unsupported PYZ item '+str(kind))
        entries[name]=(name,None if kind==3 else ('__init__.py' if kind==1 else 'module.py'),'PYMODULE')
    for name,path in local.items():entries[name]=(name,str(path),'PYMODULE')
    for name in list(entries):
        parts=name.split('.')
        for count in range(1,len(parts)):
            parent='.'.join(parts[:count])
            entries.setdefault(parent,(parent,None,'PYMODULE'))
    print(f'Building {len(local)} project modules using {len(previous.toc)} existing dependency modules',flush=True)
    with tempfile.TemporaryDirectory(prefix='emberark-build-') as directory:
        temporary=Path(directory);pyz=temporary/'PYZ.pyz'
        ZlibArchiveWriter(str(pyz),list(entries.values()),StreamingCode(previous,local))
        for name in ('EmberArk','EmberArkWorker'):
            original='EmberArk'+('Worker' if name.endswith('Worker') else '')+'.exe'
            rebuild_executable(base/original,output/(name+'.exe'),pyz,temporary)
    count=0
    for path in (base/'_internal').rglob('*'):
        if not path.is_file():continue
        target=output/path.relative_to(base)
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():
            if not os.path.samefile(path,target):raise ValueError('Existing runtime file is not the selected dependency bundle: '+str(target))
        else:os.link(path,target)
        count+=1
    for name in ('cards.json','README.md','LICENSE','THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT/name,output/name)
    shutil.copytree(ROOT/'assets',output/'assets',dirs_exist_ok=True)
    if (ROOT/'ui').is_dir():shutil.copytree(ROOT/'ui',output/'ui',dirs_exist_ok=True)
    shutil.copytree(base/'native',output/'native',dirs_exist_ok=True)
    config=json.loads((base/'ui_config.json').read_text(encoding='utf8'))
    config['message_native_dir']='native'
    (output/'ui_config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    from src.app_identity import PRODUCT_VERSION
    manifest={'built_at':time.time(),'product':'EmberArk','version':PRODUCT_VERSION,'runtime_files':count,
        'project_modules':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in local.items()},
        'local_build':True,'dependency_bundle_reused':True}
    (output/'build-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    print('Built: '+str(output/'EmberArk.exe'),flush=True)


if __name__=='__main__':main()
