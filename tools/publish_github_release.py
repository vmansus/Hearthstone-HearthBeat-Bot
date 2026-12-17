"""Publish only exact verified artifacts built by the trusted main workflow."""
import argparse,json,os,re,subprocess,tempfile
from pathlib import Path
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
    existing=next((r for r in releases if r['tag_name']==tag),None)
    if existing and existing['target_commitish']!=sha:raise ValueError('Version already exists for another commit; never overwrite a release.')
    notes='''**Use it at your own risk.** Experimental automation may cause account penalties, incorrect actions, losses or crashes. This project is not affiliated with Blizzard, NetEase or the recommendation provider.

Download the single Windows x64 EXE. Python, project components and OCR models are included. Hearthstone and the box recommendation source must be installed separately. Read README and the support status before use.

Built and verified entirely by GitHub Actions from commit `{sha}`. Unit tests, native ABI checks, payload privacy gates, isolated UI checks and packaged OCR loading passed. These checks do not establish correct live gameplay on every client version. The EXE is not Authenticode-signed. See SHA256SUMS.txt and the build provenance attestation.
'''.format(sha=sha)
    if existing is None:
        with tempfile.TemporaryDirectory() as temp:
            note=Path(temp)/'notes.md';note.write_text(notes,encoding='utf8')
            args=['release','create',tag,'--repo',repository,'--target',sha,'--title','HearthBeat Bot '+version,'--draft','--notes-file',str(note)]
            if '-' in version:args+=['--prerelease']
            call(*args)
        existing=next(r for r in api('repos/'+repository+'/releases?per_page=100') if r['tag_name']==tag)
    if existing['draft']:
        uploaded={a['name']:a for a in existing['assets']}
        for name,value in expected.items():
            if name in uploaded:
                if uploaded[name].get('digest')!='sha256:'+value:raise ValueError('Existing draft asset differs; do not overwrite it.')
            else:call('release','upload',tag,str(directory/name),'--repo',repository)
    release=api('repos/'+repository+'/releases/'+str(existing['id']))
    uploaded={a['name']:a for a in release['assets']}
    if set(uploaded)!=set(expected):raise ValueError('Release asset inventory mismatch.')
    for name,value in expected.items():
        if uploaded[name].get('digest')!='sha256:'+value:raise ValueError('Uploaded asset hash mismatch: '+name)
    if release['draft']:
        release=api('repos/'+repository+'/releases/'+str(existing['id']),'PATCH',dict(tag_name=tag,target_commitish=sha,draft=False,prerelease='-' in version,make_latest='legacy'))
    print(release['html_url'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);publish(parser.parse_args().directory)
