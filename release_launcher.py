"""Single-download launcher; expands bundled application files into a stable cache."""
import ctypes,hashlib,json,os,re,shutil,subprocess,sys,time,traceback,zipfile
from pathlib import Path,PurePosixPath


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def expand_payload(archive,info,directory):
    """Only extract the exact signed-by-hash file list supplied by this build."""
    directory=Path(directory)
    if digest(archive)!=info['sha256']:raise ValueError('内置发布文件校验失败')
    with zipfile.ZipFile(archive) as bundle:
        members=bundle.namelist()
        if len(members)!=len(set(members)) or set(members)!=set(info['files']):raise ValueError('发布文件清单不一致')
        for name in members:
            path=PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:raise ValueError('无效的发布文件路径')
        directory.mkdir(parents=True,exist_ok=False)
        for name in members:
            target=directory.joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            with bundle.open(name) as source,target.open('wb') as output:shutil.copyfileobj(source,output,1024*1024)
            if digest(target)!=info['files'][name]:raise ValueError('运行文件校验失败：'+name)


def prepare_application(resources,data):
    info=json.loads((resources/'payload-info.json').read_text(encoding='utf8'))
    cache=data/'packages'/(info['version']+'-'+info['sha256'][:12])
    marker=cache/'ready.json'
    # Named lock serializes only expansion, not game or Worker execution.
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p];kernel.CreateMutexW.restype=ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
    kernel.ReleaseMutex.argtypes=[ctypes.c_void_p];kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.CreateMutexW(None,False,'Local\\EmberArk.Payload.'+info['sha256'][:24])
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    acquired=False
    try:
        result=kernel.WaitForSingleObject(handle,180000)
        if result not in (0,128):raise TimeoutError('首次展开文件仍在进行，请稍后重试')
        acquired=True
        ready=False
        try:ready=json.loads(marker.read_text(encoding='utf8')).get('sha256')==info['sha256']
        except (OSError,ValueError):pass
        app=cache/'EmberArk'
        critical=('EmberArk.exe','EmberArkWorker.exe','entry/HearthBeat-Bot.exe','ui/EmberArk.InputBridge.v5.dll','ui/EmberArk.SessionTools.v34.dll','ui/EmberArk.UiRead.v062.dll','cards.json')
        if not ready or not all((app/name).is_file() for name in critical):
            # Repair only this exact version/hash cache. Never remove user data.
            if cache.exists():
                if cache.resolve().parent!=(data/'packages').resolve():raise ValueError('无效的缓存目录')
                shutil.rmtree(cache)
            expand_payload(resources/'payload.zip',info,cache)
            marker.write_text(json.dumps(dict(sha256=info['sha256'])),encoding='utf8')
        return app,info
    finally:
        if acquired:kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def updated_launcher(resources, data):
    """An older shortcut follows a verified newer local download after upgrade."""
    def key(version):
        m=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)(\d+))?',version)
        if not m:raise ValueError('Invalid cached version')
        a,b,c,stage,n=m.groups()
        return (int(a),int(b),int(c),{'alpha':0,'beta':1,'rc':2,None:3}[stage],int(n or 0))
    current=json.loads((resources/'payload-info.json').read_text(encoding='utf8'))['version']
    candidates=[]
    for pointer in ('active.json','active-files.json'):
        try:
            active=json.loads((data/'updates'/pointer).read_text(encoding='utf8'))
            version=active['version']
            if key(version)<=key(current):continue
            if active.get('mode')=='files':
                from src.update_files import validate_staged_files
                validate_staged_files(data,active)
                target=Path(active['application'])/'EmberArk.exe'
            else:
                target=(data/'updates/downloads'/version/('HearthBeat-Bot-'+version+'.exe')).resolve()
                if Path(active['launcher']).resolve()!=target or digest(target)!=active['digest']:continue
            candidates.append((key(version),target))
        except (OSError,ValueError,KeyError,TypeError):continue
    return max(candidates,key=lambda candidate:candidate[0])[1] if candidates else None



def main(argv):
    resources=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
    data=Path(os.environ.get('EMBERARK_DATA_DIR') or (Path(os.environ.get('LOCALAPPDATA',Path.home()))/'EmberArk')).resolve()
    data.mkdir(parents=True,exist_ok=True)
    if not argv or argv==['--background']:
        newer=updated_launcher(resources,data)
        if newer is not None:
            environment=os.environ.copy();environment['PYINSTALLER_RESET_ENVIRONMENT']='1'
            environment['EMBERARK_DATA_DIR']=str(data);environment['EMBERARK_CONFIG_PATH']=str(data/'ui_config.json')
            subprocess.Popen([str(newer),*argv],cwd=newer.parent,env=environment,creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
    app,info=prepare_application(resources,data)
    from src.stable_entry import register_payload,ensure_entry,verification_shortcuts
    normal=not argv or argv==['--background']
    register_payload(data,app,(resources/'payload-info.json').read_bytes(),activate=normal or argv[:1]==['--entry-install-check'])
    env=os.environ.copy();env['EMBERARK_DATA_DIR']=str(data);env['EMBERARK_CONFIG_PATH']=str(data/'ui_config.json')
    env['PYINSTALLER_RESET_ENVIRONMENT']='1'
    if normal:
        try:ensure_entry(app,data,verification_shortcuts())
        except Exception:
            (data/'entry-install-error.log').write_text(traceback.format_exc(),encoding='utf8')
    if argv[:1]==['--entry-install-check']:
        if len(argv)!=2:raise ValueError('Invalid entry installation check arguments')
        result=ensure_entry(app,data,verification_shortcuts())
        Path(argv[1]).write_text(json.dumps(result),encoding='utf8')
        return 0
    if argv[:1]==['--bootstrap-check']:
        Path(argv[1]).write_text(json.dumps(dict(version=info['version'],application=str(app),data=str(data),file_count=len(info['files']),verified=True),ensure_ascii=False,indent=2),encoding='utf8')
        return 0
    startup=None
    if argv[:1]==['--desktop-check'] and env.get('EMBERARK_CHECK_DESKTOP'):
        name=env['EMBERARK_CHECK_DESKTOP']
        if not name.startswith('HearthBeatVerify-') or any(c in name for c in ('/','\\',':')):raise ValueError('Invalid verification desktop')
        startup=subprocess.STARTUPINFO();startup.lpDesktop=name
    process=subprocess.Popen([str(app/'EmberArk.exe'),*argv],cwd=app,env=env,creationflags=subprocess.CREATE_NO_WINDOW,startupinfo=startup)
    # Verification commands wait; normal launch hands ownership to the GUI.
    return process.wait() if argv[:1] in (['--desktop-check'],['--self-check']) else 0


if __name__=='__main__':
    try:raise SystemExit(main(sys.argv[1:]))
    except Exception:
        root=Path(os.environ.get('EMBERARK_DATA_DIR') or (Path(os.environ.get('LOCALAPPDATA',Path.home()))/'EmberArk'))
        root.mkdir(parents=True,exist_ok=True);log=root/'launcher-error.log';log.write_text(traceback.format_exc(),encoding='utf8')
        if sys.argv[1:2]!=['--entry-install-check']:
            ctypes.windll.user32.MessageBoxW(None,'启动失败。诊断日志：'+str(log),'HearthBeat Bot',0x10)
        raise SystemExit(1)
