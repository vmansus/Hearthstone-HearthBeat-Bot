"""One desktop controller per Windows user/session, across install directories."""
import getpass,hashlib,json,os,time,uuid
from pathlib import Path
import win32api,win32event
import psutil


class DesktopInstance:
    def __init__(self, key=None, directory=None):
        name=hashlib.sha256((key or getpass.getuser().casefold()).encode()).hexdigest()[:20]
        self.handle=win32event.CreateMutex(None,False,'Local\\EmberArk.Desktop.'+name)
        self.owner=win32api.GetLastError()!=183
        from src.app_paths import user_data_dir
        self.root=Path(directory) if directory else user_data_dir()
        self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'desktop-instance.json'
        self.request=self.root/'desktop-show-request.json'
        self.pid=os.getpid();self.created=psutil.Process(self.pid).create_time()
        if self.owner:
            self.path.write_text(json.dumps(dict(pid=self.pid,created=self.created)),encoding='utf8')

    def request_show(self):
        record=json.loads(self.path.read_text(encoding='utf8'))
        process=psutil.Process(record['pid'])
        if process.create_time()!=record['created'] or process.name().casefold() not in ('emberark.exe','python.exe','pythonw.exe'):
            raise OSError('Existing desktop identity could not be confirmed')
        temporary=self.request.with_suffix('.'+str(os.getpid())+'.tmp')
        temporary.write_text(json.dumps(dict(pid=record['pid'],created=record['created'],nonce=uuid.uuid4().hex,at=time.time())),encoding='utf8')
        temporary.replace(self.request)

    def consume_show(self):
        try:
            request=json.loads(self.request.read_text(encoding='utf8'))
            if request.get('pid')!=self.pid or request.get('created')!=self.created:return False
            self.request.unlink(missing_ok=True)
            return time.time()-request.get('at',0)<30
        except (OSError,ValueError):return False

    def close(self):
        if self.handle is not None:
            handle,self.handle=self.handle,None
            if self.owner:
                try:
                    if json.loads(self.path.read_text(encoding='utf8')).get('pid')==self.pid:self.path.unlink(missing_ok=True)
                except (OSError,ValueError):pass
            win32api.CloseHandle(handle)
