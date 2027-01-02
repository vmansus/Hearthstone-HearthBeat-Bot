"""Hosted CI: reconstruct the actual runtime, load OCR, and hand off its frozen GUI."""
from tools.build_delta import build_delta
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess

from src.app_updates import REPOSITORY, UpdateRelease, UpdateService, sha256, validate_staged
from src.update_files import verify_tree
from src.owned_processes import WorkerJob


def verify_incremental_update(root,data,exe,application,version,artifacts):
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':
        return None
    data=Path(data).resolve();application=Path(application).resolve();artifacts=Path(artifacts)
    raw=(artifacts/'update-manifest.json').read_bytes();index=json.loads(raw)
    payload=artifacts/'update-files.zip'
    if sha256(payload)!=index['payload_sha256']:raise ValueError('CI incremental payload differs from audited runtime')
    # Build an older baseline without copying its large immutable libraries/models.
    # The changed GUI is a separate file; links are read-only test fixtures only.
    baseline=data/'incremental-baseline/EmberArk';baseline.mkdir(parents=True,exist_ok=False)
    for entry in index['files']:
        relative=Path(*entry['path'].split('/')[1:]);target=baseline/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        if str(relative) in ('EmberArk.exe','EmberArkWorker.exe'):target.write_bytes(b'previous-gui')
        else:
            try:os.link(application/relative,target)
            except OSError:shutil.copy2(application/relative,target)
    (baseline/'obsolete.txt').write_text('Must not be copied to new version',encoding='utf8')
    base='https://github.com/'+REPOSITORY+'/releases/download/v'+version+'/'
    exe_name='HearthBeat-Bot-'+version+'.exe'
    manifest=dict(schema=1,repository=REPOSITORY,version=version,commit='a'*40,run_id='123',
        files={exe_name:sha256(exe),'update-manifest.json':hashlib.sha256(raw).hexdigest(),
            'update-files.zip':index['payload_sha256']},
        sizes={'update-manifest.json':len(raw),'update-files.zip':payload.stat().st_size})
    import tempfile
    old=json.loads(raw)
    old['version']='0.3.0-rc9'
    for entry in old['files']:
        if entry['path'] in ('EmberArk/EmberArk.exe','EmberArk/EmberArkWorker.exe'):
            entry['sha256']=hashlib.sha256(b'previous-gui').hexdigest()
    with tempfile.TemporaryDirectory(dir=data) as directory:
        # Keep the synthetic test patch outside the publication directory.
        patch=build_delta(artifacts,old,index,output=Path(directory))
        body=patch.read_bytes()
        manifest['files'][patch.name]=sha256(patch)
        manifest['sizes'][patch.name]=len(body)
    outer=json.dumps(manifest).encode()
    def asset(name,content):return dict(name=name,size=len(content),digest='sha256:'+hashlib.sha256(content).hexdigest(),browser_download_url=base+name)
    release=UpdateRelease(version,'a'*40,dict(name=exe_name,size=Path(exe).stat().st_size,
        digest='sha256:'+manifest['files'][exe_name],browser_download_url=base+exe_name),
        asset('release-manifest.json',outer),'')
    class LocalRanges:
        def __init__(self):self.requested=[];self.corrupt=False
        def open(self,url):
            if url==base+'release-manifest.json':return io.BytesIO(outer)
            if url==base+'update-manifest.json':return io.BytesIO(raw)
            if url==base+patch.name:
                self.requested.append(url)
                return io.BytesIO(b'bad' if self.corrupt else body)
            raise AssertionError('Unexpected full asset request')
        def range_open(self,*args):
            raise AssertionError('Unexpected per-file request')
    transport=LocalRanges()
    service=UpdateService(data,'0.3.0-rc9',transport,current_application=baseline)
    # The full frozen-handoff probe has already cached this exact EXE. Inject
    # corruption and run the real full bootstrap/probe fallback, without another
    # network download or changing the source application's files.
    cached=data/'updates/downloads'/version/exe_name
    if not cached.is_file() or sha256(cached)!=release.exe['digest'][7:]:
        raise AssertionError('Verified full fallback package was not cached')
    transport.corrupt=True;notices=[]
    fallback=service.prepare(release,notify=notices.append)
    if fallback.get('mode')!='full' or not any('回退整包' in notice for notice in notices):
        raise AssertionError('Corrupt delta did not take the real full-package fallback')
    if list((data/'packages').glob('.delta-staging-*')):raise AssertionError('Failed delta left partial files')
    transport.corrupt=False;transport.requested.clear()
    staged=service.prepare(release)
    if transport.requested!=[base+patch.name]:raise AssertionError('Expected a single patch transfer')
    stats=staged['transfer']
    if (stats['downloaded_files']!=2 or stats['reused_files']!=len(index['files'])-2
            or stats['downloaded_bytes']>=payload.stat().st_size):raise AssertionError('Incremental transfer accounting failed')
    if not any(e['path'].startswith('EmberArk/ocr_models/') for e in index['files']):raise AssertionError('No OCR models to reuse')
    if (baseline/'EmberArk.exe').read_bytes()!=b'previous-gui':raise AssertionError('Running baseline was modified')
    rebuilt=Path(staged['application'])
    if (rebuilt/'obsolete.txt').exists():raise AssertionError('Obsolete baseline file leaked into update')
    verify_tree(rebuilt.parent,index);validate_staged(data,staged)
    environment=os.environ.copy();environment.update(EMBERARK_DATA_DIR=str(data/'incremental-self-check'),
        EMBERARK_CONFIG_PATH=str(data/'incremental-self-check/ui_config.json'),PYINSTALLER_RESET_ENVIRONMENT='1')
    job=WorkerJob()
    try:
        process=job.spawn([str(rebuilt/'EmberArk.exe'),'--self-check'],cwd=rebuilt,env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if process.wait(timeout=100):raise RuntimeError('Reconstructed runtime self-check failed')
    finally:job.close()
    checks=json.loads((rebuilt/'desktop-self-check.json').read_text(encoding='utf8'))
    if any(v!='ok' for v in checks['checks'].values()):raise RuntimeError('Reused OCR/runtime dependencies failed')
    from verify_update_handoff import verify_update_handoff
    legacy=(data/'updates/active.json').read_bytes()
    if not verify_update_handoff(root,data,exe,rebuilt,version,staged):raise RuntimeError('Incremental controller handoff was not tested')
    if (data/'updates/active.json').read_bytes()!=legacy:raise AssertionError('Legacy bootstrap bridge was overwritten')
    if json.loads((data/'updates/active-files.json').read_text())['digest']!=staged['digest']:
        raise AssertionError('Incremental activation pointer missing')
    return dict(stats,full_fallback_checked=True)
