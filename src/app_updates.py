"""Public GitHub releases, verified staging and match-boundary application updates."""
from dataclasses import dataclass, asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit, quote, urljoin
from contextlib import contextmanager
import uuid
from xml.etree import ElementTree

REPOSITORY = 'vmansus/Hearthstone-HearthBeat-Bot'
API = 'https://api.github.com/repos/' + REPOSITORY
CHECK_INTERVAL = 6 * 60 * 60
MAX_DOWNLOAD = 1024 * 1024 * 1024
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)([1-9]\d*))?')


def version_key(value):
    match = VERSION.fullmatch(value)
    if not match:
        raise ValueError('Invalid update version')
    major, minor, patch, stage, number = match.groups()
    return (int(major), int(minor), int(patch),
            {'alpha': 0, 'beta': 1, 'rc': 2, None: 3}[stage], int(number or 0))


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verify_prepared_gui(application, directory, version):
    """Probe the new GUI on a separate Windows desktop before stopping a Worker."""
    import ctypes
    import win32api
    import win32event
    import win32job
    import win32process
    from src.owned_processes import WorkerJob
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    report = directory / 'gui.json'
    report.unlink(missing_ok=True)
    name = 'HearthBeatVerify-update-' + uuid.uuid4().hex
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.CreateDesktopW.argtypes = [ctypes.c_wchar_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
    user32.CreateDesktopW.restype = ctypes.c_void_p
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    desktop = user32.CreateDesktopW(name, None, None, 0, 0x01FF, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    job = WorkerJob()
    process_handle = thread_handle = None
    try:
        env = os.environ.copy()
        env.update(EMBERARK_CHECK_DESKTOP=name, EMBERARK_DATA_DIR=str(directory/'data'),
            EMBERARK_CONFIG_PATH=str(directory/'data/ui_config.json'), PYINSTALLER_RESET_ENVIRONMENT='1')
        startup = win32process.STARTUPINFO()
        startup.lpDesktop = name
        command = subprocess.list2cmdline([str(Path(application)/'EmberArk.exe'), '--desktop-check', str(report)])
        process_handle, thread_handle, _, _ = win32process.CreateProcess(None,command,None,None,False,
            subprocess.CREATE_NO_WINDOW|0x4,env,str(application),startup)
        win32job.AssignProcessToJobObject(job.handle, process_handle)
        win32process.ResumeThread(thread_handle)
        if win32event.WaitForSingleObject(process_handle,90000) != 0:
            raise TimeoutError('新版界面自检超时，未替换当前程序')
        if win32process.GetExitCodeProcess(process_handle) != 0:
            raise RuntimeError('新版界面自检失败，未替换当前程序')
        result = json.loads(report.read_text(encoding='utf8'))
        if result.get('version') != version or result.get('verification_desktop_bound') is not True:
            raise ValueError('新版界面验证身份不匹配')
    finally:
        job.close()
        if thread_handle is not None:win32api.CloseHandle(thread_handle)
        if process_handle is not None:win32api.CloseHandle(process_handle)
        user32.CloseDesktop(desktop)


def allowed_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme == 'https' and parsed.port in (None, 443)
            and not parsed.username and not parsed.password
            and parsed.hostname in ('api.github.com', 'github.com',
                'release-assets.githubusercontent.com', 'objects.githubusercontent.com'))


class GithubTransport:
    @contextmanager
    def open(self, url, byte_range=None):
        import requests
        with requests.Session() as session:
            for _ in range(6):
                if not allowed_url(url):raise ValueError('Untrusted update URL or redirect')
                headers={'User-Agent':'HearthBeat-Updater',
                    'Accept':'application/vnd.github+json' if url.startswith(API) else '*/*'}
                if byte_range:
                    start,length,total=byte_range
                    headers.update(Range=f'bytes={start}-{start+length-1}', **{'Accept-Encoding':'identity'})
                response=session.get(url,headers=headers,allow_redirects=False,stream=True,timeout=(10,30))
                try:
                    if response.status_code in (301,302,303,307,308):
                        url=urljoin(url,response.headers['Location'])
                        continue
                    response.raise_for_status()
                    if byte_range and (response.status_code!=206
                            or response.headers.get('Content-Range')!=f'bytes {start}-{start+length-1}/{total}'
                            or response.headers.get('Content-Encoding','identity')!='identity'
                            or response.headers.get('Content-Length') not in (None,str(length))):
                        raise ValueError('服务器未提供准确的增量范围，回退整包更新')
                    response.raw.decode_content=True
                    yield response.raw
                    return
                finally:response.close()
            raise ValueError('Too many update redirects')

    def range_open(self,url,start,length,total):
        if any(type(v) is not int for v in (start,length,total)) or start<0 or length<=0 or start+length>total:
            raise ValueError('Invalid download range')
        return self.open(url,(start,length,total))

    def json(self, url, limit=1024 * 1024):
        with self.open(url) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError('Update metadata exceeded size limit')
        return json.loads(raw)


@dataclass(frozen=True)
class UpdateRelease:
    version: str
    commit: str
    exe: dict
    manifest: dict
    page: str


def release_asset(release, name):
    matches = [a for a in release.get('assets', []) if a.get('name') == name]
    if len(matches) != 1:
        raise ValueError('Missing or duplicated release asset: ' + name)
    asset = matches[0]
    expected_url = ('https://github.com/' + REPOSITORY + '/releases/download/'
                    + quote(release['tag_name'], safe='') + '/' + quote(name, safe=''))
    if (asset.get('browser_download_url') != expected_url or asset.get('state') != 'uploaded'
            or type(asset.get('size')) is not int or not 0 < asset['size'] <= MAX_DOWNLOAD
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', asset.get('digest', ''))):
        raise ValueError('Invalid release asset metadata: ' + name)
    return asset


def select_release(releases, current, include_prereleases):
    candidates = []
    for release in releases:
        if release.get('draft') or (release.get('prerelease') and not include_prereleases):
            continue
        tag = release.get('tag_name', '')
        try:
            version = tag.removeprefix('v')
            key = version_key(version)
            if tag != 'v' + version or key <= version_key(current):
                continue
            if not include_prereleases and '-' in version:
                continue
            commit = release.get('target_commitish', '')
            if not re.fullmatch('[0-9a-f]{40}', commit):
                continue
            exe = release_asset(release, 'HearthBeat-Bot-' + version + '.exe')
            manifest = release_asset(release, 'release-manifest.json')
            page = 'https://github.com/' + REPOSITORY + '/releases/tag/' + tag
            candidates.append((key, UpdateRelease(version, commit, exe, manifest, page)))
        except (ValueError, TypeError):
            continue
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


class UpdateService:
    def __init__(self, data, current, transport=None, current_application=None):
        self.data, self.current = Path(data).resolve(), current
        self.transport = transport or GithubTransport()
        self.application = (Path(current_application).resolve() if current_application else
            Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else None)

    def check(self, include_prereleases):
        try:
            releases = self.transport.json(API + '/releases?per_page=100')
        except OSError:
            self.last_source='release_feed'
            return self.check_feed(include_prereleases)
        self.last_source='github_api'
        if not isinstance(releases, list):
            raise ValueError('Invalid release listing')
        return select_release(releases, self.current, include_prereleases)

    def check_feed(self, include_prereleases):
        # Public release feeds/assets do not consume anonymous REST API quota.
        with self.transport.open('https://github.com/'+REPOSITORY+'/releases.atom') as response:
            raw=response.read(1024*1024+1)
        if len(raw)>1024*1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('Invalid release feed')
        versions=set()
        prefix='https://github.com/'+REPOSITORY+'/releases/tag/v'
        for link in ElementTree.fromstring(raw).iter('{http://www.w3.org/2005/Atom}link'):
            href=link.get('href','')
            if not href.startswith(prefix):continue
            version=href[len(prefix):]
            try:
                if version_key(version)>version_key(self.current) and (include_prereleases or '-' not in version):versions.add(version)
            except ValueError:continue
        for version in sorted(versions,key=version_key,reverse=True):
            base='https://github.com/'+REPOSITORY+'/releases/download/v'+version+'/'
            with self.transport.open(base+'release-manifest.json') as response:
                raw=response.read(1024*1024+1)
            if len(raw)>1024*1024:raise ValueError('Update manifest exceeded size limit')
            manifest=json.loads(raw)
            name='HearthBeat-Bot-'+version+'.exe'
            size=manifest.get('sizes',{}).get(name)
            value=manifest.get('files',{}).get(name,'')
            if (manifest.get('repository')!=REPOSITORY or manifest.get('version')!=version
                    or manifest.get('schema')!=1 or not re.fullmatch('[0-9a-f]{40}',manifest.get('commit',''))
                    or not re.fullmatch(r'\d+',str(manifest.get('run_id','')))):
                raise ValueError('Unbound release feed manifest')
            if type(size) is not int or not 0<size<=MAX_DOWNLOAD or not re.fullmatch('[0-9a-f]{64}',value):
                continue # Versions predating the updater lack bounded-size manifests.
            def asset(filename,length,digest):
                return dict(name=filename,size=length,state='uploaded',digest='sha256:'+digest,browser_download_url=base+filename)
            return UpdateRelease(version,manifest['commit'],asset(name,size,value),
                asset('release-manifest.json',len(raw),hashlib.sha256(raw).hexdigest()),prefix+version)
        return None

    def read_manifest(self,release):
        version_key(release.version)
        if release.exe.get('name') != 'HearthBeat-Bot-' + release.version + '.exe':
            raise ValueError('Unexpected update executable name')
        metadata = release.manifest
        with self.transport.open(metadata['browser_download_url']) as response:
            raw = response.read(1024 * 1024 + 1)
        if (len(raw) != metadata['size'] or len(raw) > 1024 * 1024
                or hashlib.sha256(raw).hexdigest() != metadata['digest'][7:]):
            raise ValueError('Update manifest checksum mismatch')
        manifest = json.loads(raw)
        asset = release.exe
        if (manifest.get('repository') != REPOSITORY or manifest.get('version') != release.version
                or manifest.get('commit') != release.commit or manifest.get('schema') != 1
                or not re.fullmatch(r'\d+', str(manifest.get('run_id', '')))
                or manifest.get('files', {}).get(asset['name']) != asset['digest'][7:]):
            raise ValueError('Update is not bound to the published workflow commit')
        return manifest

    def download(self, release, progress=lambda value: None):
        manifest=self.read_manifest(release)
        root = self.data / 'updates/downloads' / release.version
        root.mkdir(parents=True, exist_ok=True)
        asset=release.exe
        destination = root / asset['name']
        if destination.is_file() and sha256(destination) == asset['digest'][7:]:
            progress(100)
            return destination
        if shutil.disk_usage(root).free < asset['size'] * 3:
            raise OSError('更新所需磁盘空间不足')
        temporary = root / (asset['name'] + '.' + uuid.uuid4().hex + '.part')
        try:
            size = 0
            with self.transport.open(asset['browser_download_url']) as response, temporary.open('xb') as output:
                for chunk in iter(lambda: response.read(1024 * 1024), b''):
                    size += len(chunk)
                    if size > asset['size']:
                        raise ValueError('Update exceeded declared size')
                    output.write(chunk)
                    progress(size * 100 // asset['size'])
            if size != asset['size'] or sha256(temporary) != asset['digest'][7:]:
                raise ValueError('Update EXE checksum mismatch')
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        atomic_json(root / 'release-manifest.json', manifest)
        return destination

    def prepare(self, release, progress=lambda value: None, notify=lambda value:None):
        manifest=self.read_manifest(release)
        if self.application is not None and 'update-manifest.json' in manifest.get('files',{}):
            try:
                notify('正在比较文件并准备增量更新；当前对局继续运行')
                return self.prepare_files(release,manifest,progress)
            except Exception as error:
                notify('增量更新未通过校验或下载失败，自动回退整包：'+str(error))
        return self.prepare_full(release,progress)

    def prepare_files(self,release,manifest,progress):
        from src.update_files import MAX_INDEX, validate_index, assemble
        base='https://github.com/'+REPOSITORY+'/releases/download/v'+release.version+'/'
        def asset(name,limit):
            size=manifest.get('sizes',{}).get(name)
            checksum=manifest.get('files',{}).get(name,'')
            if type(size) is not int or not 0<size<=limit or not re.fullmatch('[0-9a-f]{64}',checksum):
                raise ValueError('Invalid file update asset: '+name)
            return size,checksum
        size,checksum=asset('update-manifest.json',MAX_INDEX)
        payload_size,payload_hash=asset('update-files.zip',MAX_DOWNLOAD)
        with self.transport.open(base+'update-manifest.json') as stream:raw=stream.read(size+1)
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=checksum:raise ValueError('File index checksum mismatch')
        index=validate_index(json.loads(raw))
        if (index['version']!=release.version or index['payload_size']!=payload_size
                or index['payload_sha256']!=payload_hash):raise ValueError('File index does not match the published release')
        root=self.data/'updates/downloads'/release.version;root.mkdir(parents=True,exist_ok=True)
        index_path=root/'update-manifest.json'
        temporary=index_path.with_name(index_path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            temporary.write_bytes(raw);os.replace(temporary,index_path)
        finally:temporary.unlink(missing_ok=True)
        from contextlib import ExitStack
        from src.update_files import verified_delta
        version_key(self.current)
        name='update-from-'+self.current+'.zip'
        with ExitStack() as stack:
            patch=None
            cached=self.data/'packages'/(release.version+'-delta-'+checksum[:12])
            if cached.exists():
                pass  # assemble verifies the entire staged tree before reuse
            elif name in manifest['files']:
                size,expected=asset(name,MAX_DOWNLOAD)
                patch=stack.enter_context(verified_delta(
                    lambda:self.transport.open(base+name),size,expected,progress))
            elif any(k.startswith('update-from-') for k in manifest['files']):
                raise ValueError('当前版本没有对应的差分包')
            def ranges(start,length):
                return self.transport.range_open(base+'update-files.zip',start,length,payload_size)
            pending,final,stats=stack.enter_context(assemble(
                self.data,index,checksum,self.application,ranges,progress,patch=patch))
            verify_prepared_gui(pending/'EmberArk',root/'verification-files',release.version)
            if pending!=final:os.rename(pending,final)
            staged=dict(mode='files',version=release.version,application=str(final/'EmberArk'),
                manifest=str(index_path),digest=checksum,commit=release.commit,transfer=stats)
            atomic_json(self.data/'updates/staged.json',staged)
            return staged

    def prepare_full(self, release, progress=lambda value: None):
        exe = self.download(release, progress)
        report = exe.parent / ('bootstrap-' + uuid.uuid4().hex + '.json')
        environment = os.environ.copy()
        environment['EMBERARK_DATA_DIR'] = str(self.data)
        environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        try:
            subprocess.run([str(exe), '--bootstrap-check', str(report)], env=environment,
                cwd=exe.parent, check=True, timeout=180,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            prepared = json.loads(report.read_text(encoding='utf8'))
            application = Path(prepared['application']).resolve()
            packages = (self.data / 'packages').resolve()
            if (prepared.get('verified') is not True or prepared.get('version') != release.version
                    or Path(prepared.get('data', '')).resolve() != self.data
                    or not application.is_relative_to(packages) or application.name != 'EmberArk'
                    or not (application / 'EmberArk.exe').is_file()):
                raise ValueError('Update preparation did not produce the expected application')
            verify_prepared_gui(application, exe.parent / 'verification', release.version)
            staged = dict(version=release.version, application=str(application), launcher=str(exe),
                          digest=release.exe['digest'][7:], commit=release.commit, mode='full')
            atomic_json(self.data / 'updates/staged.json', staged)
            return staged
        finally:
            report.unlink(missing_ok=True)


def validate_staged(data, staged):
    if staged.get('mode')=='files':
        from src.update_files import validate_staged_files
        return validate_staged_files(data,staged)
    if staged.get('mode','full')!='full':raise ValueError('Unknown update mode')
    data = Path(data).resolve()
    version_key(staged['version'])
    expected = data / 'updates/downloads' / staged['version'] / ('HearthBeat-Bot-' + staged['version'] + '.exe')
    launcher = Path(staged['launcher']).resolve()
    application = Path(staged['application']).resolve()
    if (launcher != expected or not application.is_relative_to(data / 'packages')
            or application.name != 'EmberArk' or not (application / 'EmberArk.exe').is_file()
            or not re.fullmatch('[0-9a-f]{64}', staged.get('digest', ''))
            or sha256(launcher) != staged['digest']):
        raise ValueError('Staged update is missing or has changed')
    return staged


def handoff_payload(staged, old_pid, old_created, old_application, resume, game_pid, game_executable, schedule_key):
    return dict(token=uuid.uuid4().hex, staged=staged, old_pid=old_pid, old_created=old_created,
        old_application=str(old_application), resume=bool(resume), game_pid=game_pid,
        game_executable=str(game_executable), schedule_key=str(schedule_key) if schedule_key is not None else None, created_at=time.time())


def wait_for_handoff(data, token, application, version, timeout=45):
    import psutil
    packet = json.loads((Path(data) / 'updates/handoff.json').read_text(encoding='utf8'))
    if (not re.fullmatch('[0-9a-f]{32}', token) or packet.get('token') != token
            or not 0 <= time.time() - packet.get('created_at', 0) < 180
            or packet['staged']['version'] != version
            or Path(packet['staged']['application']).resolve() != Path(application).resolve()):
        raise ValueError('Invalid update handoff')
    validate_staged(data, packet['staged'])
    deadline = time.monotonic() + timeout
    while True:
        try:
            process = psutil.Process(packet['old_pid'])
            same = abs(process.create_time() - packet['old_created']) < .01
        except psutil.NoSuchProcess:
            same = False
        if not same:
            return packet
        if time.monotonic() >= deadline:
            raise TimeoutError('旧控制窗口尚未退出；未启动重复 Worker')
        time.sleep(.1)
