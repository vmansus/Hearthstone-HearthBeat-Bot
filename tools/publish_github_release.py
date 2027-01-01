"""Publish only exact verified artifacts built by the trusted main workflow."""
import argparse,http.client,json,os,re,subprocess,time
from pathlib import Path
from urllib.parse import quote
try:
    from .finalize_ci_release import digest
    from .check_change_policy import version_key
except ImportError:
    from finalize_ci_release import digest
    from check_change_policy import version_key


def call(*args,input=None,check=True):
    result=subprocess.run(['gh',*args],input=input,text=True,capture_output=True,check=False)
    if check and result.returncode:raise RuntimeError(result.stderr.strip() or 'GitHub operation failed.')
    return result


def api(endpoint,method='GET',body=None):
    args=['api','--method',method,endpoint]
    if body is not None:args+=['--input','-']
    result=call(*args,input=json.dumps(body) if body is not None else None)
    return json.loads(result.stdout) if result.stdout.strip() else None


def upload_asset(repository,release_id,path):
    """Stream only the verified file to GitHub's numeric release endpoint."""
    connection=http.client.HTTPSConnection('uploads.github.com',timeout=120)
    endpoint='/repos/'+quote(repository,safe='/')+'/releases/'+str(int(release_id))+'/assets?name='+quote(path.name,safe='')
    try:
        connection.putrequest('POST',endpoint)
        connection.putheader('Authorization','Bearer '+os.environ['GH_TOKEN'])
        connection.putheader('Accept','application/vnd.github+json')
        connection.putheader('User-Agent','HearthBeat-GitHub-Release')
        connection.putheader('Content-Type','application/octet-stream')
        connection.putheader('Content-Length',str(path.stat().st_size))
        connection.endheaders()
        with path.open('rb') as source:
            for chunk in iter(lambda:source.read(1024*1024),b''):connection.send(chunk)
        response=connection.getresponse();body=response.read()
        if response.status!=201:raise RuntimeError('GitHub asset upload failed: HTTP '+str(response.status))
        return json.loads(body)
    finally:connection.close()


def publish(directory):
    manifest=json.loads((directory/'release-manifest.json').read_text(encoding='utf8'))
    repository=os.environ['GITHUB_REPOSITORY'];sha=os.environ['GITHUB_SHA'];version=manifest['version'];version_key(version)
    if os.environ.get('GITHUB_REF')!='refs/heads/main' or os.environ.get('GITHUB_EVENT_NAME')!='push':raise ValueError('Automatic publication is restricted to main push workflows.')
    if (manifest['commit']!=sha or manifest['repository']!=repository or not re.fullmatch('[0-9a-f]{40}',sha)
            or manifest.get('run_id')!=os.environ.get('GITHUB_RUN_ID')):raise ValueError('Artifact provenance does not match this workflow.')
    expected=dict(manifest['files']);expected['release-manifest.json']=digest(directory/'release-manifest.json')
    listed={}
    for line in (directory/'SHA256SUMS.txt').read_text(encoding='utf8').splitlines():
        value,name=line.split('  ',1)
        if name in listed or not re.fullmatch('[0-9a-f]{64}',value):raise ValueError('Invalid checksum inventory.')
        listed[name]=value
    if listed!=expected:raise ValueError('Checksums do not describe the exact manifest inventory.')
    expected['SHA256SUMS.txt']=digest(directory/'SHA256SUMS.txt')
    for name,sha256 in manifest['files'].items():
        if Path(name).name!=name or digest(directory/name)!=sha256:raise ValueError('Artifact hash mismatch: '+name)
    tag='v'+version
    releases=api('repos/'+repository+'/releases?per_page=100')
    title='HearthBeat Bot '+version
    existing=next((r for r in releases if r['tag_name']==tag or (r.get('draft') and r.get('name')==title)),None)
    if existing and existing['target_commitish']!=sha:raise ValueError('Version already exists for another commit; never overwrite a release.')
    notes='''**Use it at your own risk.** Experimental automation may cause account penalties, incorrect actions, losses or crashes. This project is not affiliated with Blizzard, NetEase or the recommendation provider.

**本地 AI 仅支持标准模式。** 使用标准套牌，先在休闲中测试。安装 .NET 10 Runtime x64 后，在「自动对战 → 决策来源」选择「本地 AI」，保存并重新启动自动任务。无需炉石盒子或独立显卡。狂野排位请使用炉石盒子。

Download the Windows x64 EXE. Hearthstone is required. Choose Hearthstone Box (install separately) or experimental Standard-only local AI (.NET 10 x64 Runtime required). CPU inference, model weights and OCR are included. Read the README before use.

RC10+ supports verified file-level incremental updates: only changed compressed files are downloaded; unchanged runtimes and OCR models are reused locally. Validation failures fall back to the full package. Application waits for the current match to finish. RC8/RC9 need one full in-app upgrade to obtain the incremental updater.

Built and verified entirely by GitHub Actions from commit `{sha}`. Unit tests, native ABI checks, payload privacy gates, isolated UI checks and packaged OCR loading passed. These checks do not establish correct live gameplay on every client version. The EXE is not Authenticode-signed. See SHA256SUMS.txt and the build provenance attestation.
'''.format(sha=sha)
    if existing is None:
        # The list/tag indexes may lag draft creation. The returned ID is the
        # authority for uploads and publication, including temporary draft tags.
        existing=api('repos/'+repository+'/releases','POST',dict(tag_name=tag,target_commitish=sha,
            name=title,body=notes,draft=True,prerelease='-' in version))
    if existing['draft']:
        uploaded={a['name']:a for a in existing['assets']}
        for name,value in expected.items():
            if name in uploaded:
                if uploaded[name].get('digest')!='sha256:'+value:raise ValueError('Existing draft asset differs; do not overwrite it.')
            else:
                asset=upload_asset(repository,existing['id'],directory/name)
                if asset.get('digest')!='sha256:'+value:raise ValueError('Uploaded asset hash mismatch: '+name)
    for attempt in range(6):
        release=api('repos/'+repository+'/releases/'+str(existing['id']))
        uploaded={a['name']:a for a in release['assets']}
        if set(uploaded)==set(expected):break
        if attempt<5:time.sleep(2)
    if set(uploaded)!=set(expected):raise ValueError('Release asset inventory mismatch.')
    for name,value in expected.items():
        if uploaded[name].get('digest')!='sha256:'+value:raise ValueError('Uploaded asset hash mismatch: '+name)
    if release['draft']:
        release=api('repos/'+repository+'/releases/'+str(existing['id']),'PATCH',dict(tag_name=tag,target_commitish=sha,draft=False,prerelease='-' in version,make_latest='legacy'))
    print(release['html_url'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);publish(parser.parse_args().directory)
