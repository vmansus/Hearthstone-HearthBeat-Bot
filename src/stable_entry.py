"""A durable per-user entry point, independent of downloads and version caches."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import uuid

from src.update_files import digest, relative_path, validate_staged_files, MAX_FILE, MAX_INDEX

ENTRY_NAME='HearthBeat-Bot.exe'
ENTRY_MEMBER='EmberArk/entry/'+ENTRY_NAME
HASH=re.compile('[0-9a-f]{64}')


def version_key(value):
    match=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)(\d+))?',value)
    if not match:raise ValueError('Invalid installed version')
    a,b,c,stage,n=match.groups()
    return int(a),int(b),int(c),{'alpha':0,'beta':1,'rc':2,None:3}[stage],int(n or 0)


def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def bounded_json(path,limit=MAX_INDEX):
    if path.stat().st_size>limit:raise ValueError('Installed entry metadata exceeded size limit')
    value=json.loads(path.read_text(encoding='utf8'))
    if not isinstance(value,dict):raise ValueError('Installed entry metadata must be an object')
    return value


def validate_payload(data,record,verify_files=True):
    data=Path(data).resolve();version=record['version'];version_key(version)
    manifest=Path(record['manifest']).resolve()
    if not manifest.is_relative_to(data/'packages') or manifest.name!='entry-payload.json':
        raise ValueError('Invalid installed payload location')
    if not HASH.fullmatch(record.get('digest','')) or digest(manifest)!=record['digest']:
        raise ValueError('Installed payload manifest changed')
    info=bounded_json(manifest)
    if info.get('version')!=version or not HASH.fullmatch(info.get('sha256','')):
        raise ValueError('Installed payload identity mismatch')
    root=data/'packages'/(version+'-'+info['sha256'][:12])
    if manifest!=root/'entry-payload.json' or Path(record['application']).resolve()!=root/'EmberArk':
        raise ValueError('Installed payload escaped its version cache')
    files=info.get('files')
    if not isinstance(files,dict) or not 1<=len(files)<=20000:raise ValueError('Invalid installed file inventory')
    required={'EmberArk/EmberArk.exe','EmberArk/EmberArkWorker.exe','EmberArk/cards.json',ENTRY_MEMBER}
    if not required.issubset(files):raise ValueError('Installed entry payload is incomplete')
    names=set();total=0
    for name,value in files.items():
        relative=relative_path(name);key=name.casefold()
        if key in names or not HASH.fullmatch(value):raise ValueError('Invalid installed file identity')
        names.add(key)
        if verify_files:
            path=root.joinpath(*relative.parts).resolve()
            if not path.is_relative_to(root) or not path.is_file():raise ValueError('Installed runtime file is missing')
            size=path.stat().st_size;total+=size
            if size>MAX_FILE or total>8*MAX_FILE or digest(path)!=value:raise ValueError('Installed runtime file changed')
    return record


def validate_record(data,record,verify_files=True):
    data=Path(data).resolve();version=record['version'];version_key(version)
    mode=record.get('mode','full')
    if mode=='payload':return validate_payload(data,record,verify_files)
    if mode=='files':return validate_staged_files(data,record,verify_files=verify_files)
    if mode!='full':raise ValueError('Unknown installed runtime kind')
    expected=data/'updates/downloads'/version/('HearthBeat-Bot-'+version+'.exe')
    app=Path(record['application']).resolve()
    if (Path(record['launcher']).resolve()!=expected or not HASH.fullmatch(record.get('digest',''))
            or digest(expected)!=record['digest'] or not app.is_relative_to(data/'packages')
            or app.name!='EmberArk' or not (app/'EmberArk.exe').is_file()):
        raise ValueError('Installed full runtime changed')
    return record


def select_runtime(data,verify_files=True):
    data=Path(data).resolve();records=[]
    for name,priority in (('entry/current.json',2),('updates/active-files.json',3),('updates/active.json',1)):
        try:
            record=bounded_json(data/name,16384)
            records.append((version_key(record['version']),priority,record))
        except (OSError,ValueError,TypeError,KeyError):continue
    for _,_,record in sorted(records,key=lambda row:(row[0],row[1]),reverse=True):
        try:return validate_record(data,record,verify_files)
        except (OSError,ValueError,TypeError,KeyError):continue
    raise ValueError('未找到可校验的已安装版本。请重新运行 GitHub 下载的完整发行包修复；配置和战绩仍保留。')


def register_payload(data,application,raw,activate=True):
    data=Path(data).resolve();app=Path(application).resolve();info=json.loads(raw)
    if not app.is_relative_to(data/'packages') or app.name!='EmberArk':raise ValueError('Invalid payload registration path')
    manifest=app.parent/'entry-payload.json'
    temporary=manifest.with_name(manifest.name+'.'+uuid.uuid4().hex+'.tmp')
    try:temporary.write_bytes(raw);os.replace(temporary,manifest)
    finally:temporary.unlink(missing_ok=True)
    record=dict(mode='payload',version=info['version'],application=str(app),manifest=str(manifest),digest=hashlib.sha256(raw).hexdigest())
    validate_payload(data,record)
    try:previous=select_runtime(data,verify_files=False)
    except ValueError:previous=None
    if activate and (previous is None or version_key(previous['version'])<=version_key(record['version'])):
        atomic_json(data/'entry/current.json',record)
    return record


def verification_shortcuts():
    """Only explicitly isolated verification desktops redirect shortcut files."""
    root=os.environ.get('EMBERARK_ENTRY_CHECK_ROOT')
    if root and os.environ.get('EMBERARK_CHECK_DESKTOP','').startswith('HearthBeatVerify-'):
        base=Path(root).resolve()
        return base/'desktop',base/'programs'
    return None


def install_shortcuts(data,shortcut_dirs=None):
    import pythoncom
    import win32com.client
    data=Path(data).resolve();target=data/ENTRY_NAME;paths=[]
    pythoncom.CoInitialize()
    try:
        shell=win32com.client.Dispatch('WScript.Shell')
        roots=shortcut_dirs or (Path(shell.SpecialFolders('Desktop')),Path(shell.SpecialFolders('Programs')))
        for root in roots:
            root=Path(root);root.mkdir(parents=True,exist_ok=True);path=root/'HearthBeat Bot.lnk'
            shortcut=shell.CreateShortcut(str(path))
            if path.exists() and (Path(shortcut.TargetPath).resolve()!=target or shortcut.Arguments):
                backup=data/'entry/shortcut-backups'/(uuid.uuid4().hex+'-'+path.name)
                backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,backup)
            shortcut.TargetPath=str(target);shortcut.Arguments='';shortcut.WorkingDirectory=str(data)
            shortcut.WindowStyle=1
            shortcut.IconLocation=str(target)+',0';shortcut.Description='HearthBeat Bot - installed version'
            shortcut.Save()
            saved=shell.CreateShortcut(str(path))
            if Path(saved.TargetPath).resolve()!=target or saved.Arguments:raise ValueError('Shortcut target verification failed')
            paths.append(str(path))
    finally:pythoncom.CoUninitialize()
    return paths


def ensure_entry(application,data,shortcut_dirs=None,repair_shortcuts=False):
    """Copy only the small packaged launcher; never replace a runtime or Worker."""
    data=Path(data).resolve();app=Path(application).resolve()
    if not app.is_relative_to(data/'packages') or app.name!='EmberArk':raise ValueError('Invalid entry installation source')
    record=select_runtime(data,verify_files=False)
    selected=Path(record['application']).resolve()
    source=selected/'entry'/ENTRY_NAME
    if not source.is_file():raise ValueError('请运行 RC12 或更高版本的发行包初始化固定启动器')
    if record.get('mode')=='files':
        index=bounded_json(Path(record['manifest']))
        expected=next(e['sha256'] for e in index['files'] if e['path']==ENTRY_MEMBER)
    elif record.get('mode')=='payload':expected=bounded_json(Path(record['manifest']))['files'][ENTRY_MEMBER]
    else:expected=bounded_json(selected.parent/'entry-payload.json')['files'][ENTRY_MEMBER]
    if digest(source)!=expected:raise ValueError('Packaged fixed launcher checksum mismatch')
    target=data/ENTRY_NAME
    if target.is_symlink() or target.resolve()!=data/ENTRY_NAME:raise ValueError('Fixed entry path is redirected')
    data.mkdir(parents=True,exist_ok=True)
    if not target.exists() or digest(target)!=expected:
        if target.exists():
            previous=digest(target);backup=data/'entry/launcher-backups'/(previous[:16]+'.exe')
            backup.parent.mkdir(parents=True,exist_ok=True)
            if not backup.exists():
                try:os.link(target,backup)
                except OSError:shutil.copy2(target,backup)
        temporary=data/(ENTRY_NAME+'.'+uuid.uuid4().hex+'.tmp')
        try:
            shutil.copy2(source,temporary)
            if digest(temporary)!=expected:raise ValueError('Fixed launcher copy checksum mismatch')
            # Windows may briefly keep the previous launcher mapped. Never
            # remove it first or terminate it to get around the file lock.
            for attempt in range(10):
                try:os.replace(temporary,target);break
                except PermissionError:
                    if attempt==9:raise
                    time.sleep(.2)
        finally:temporary.unlink(missing_ok=True)
    try:previous=bounded_json(data/'entry/installed.json',16384)
    except (OSError,ValueError):previous={}
    if repair_shortcuts or not previous.get('shortcuts_initialized'):
        shortcuts=install_shortcuts(data,shortcut_dirs)
    else:shortcuts=previous.get('shortcuts',[])
    atomic_json(data/'entry/installed.json',dict(schema=1,product='EmberArk',sha256=expected,
        shortcuts_initialized=True,shortcuts=shortcuts))
    return dict(launcher=str(target),shortcuts=shortcuts,version=record['version'])


def data_directory(source):
    override=os.environ.get('EMBERARK_DATA_DIR')
    if override:return Path(override).resolve()
    source=Path(source).resolve()
    try:
        marker=bounded_json(source.parent/'entry/installed.json',16384)
        if source.name==ENTRY_NAME and marker.get('schema')==1 and marker.get('product')=='EmberArk' and digest(source)==marker.get('sha256'):
            return source.parent
    except (OSError,ValueError,TypeError):pass
    return (Path(os.environ.get('LOCALAPPDATA',Path.home()))/'EmberArk').resolve()


def request_existing(data):
    """Use the controller's existing show request without creating another one."""
    import psutil
    data=Path(data)
    try:
        record=bounded_json(data/'desktop-instance.json',16384)
        process=psutil.Process(record['pid'])
        if abs(process.create_time()-record['created'])>.01 or process.name().casefold()!='emberark.exe':return False
        atomic_json(data/'desktop-show-request.json',dict(pid=record['pid'],created=record['created'],at=time.time(),nonce=uuid.uuid4().hex))
        return True
    except (OSError,ValueError,KeyError,TypeError,psutil.Error):return False
