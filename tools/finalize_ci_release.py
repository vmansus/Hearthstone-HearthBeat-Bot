"""Produce a public, commit-bound manifest from a verified GitHub build."""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path
try:
    from .check_change_policy import source_version
except ImportError:
    from check_change_policy import source_version


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    sha=os.environ['GITHUB_SHA'];repository=os.environ['GITHUB_REPOSITORY']
    actual=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    if not re.fullmatch('[0-9a-f]{40}',sha) or sha!=actual:raise ValueError('Build does not match the workflow commit.')
    version=source_version((root/'src/app_identity.py').read_text(encoding='utf8'))
    if args.directory.name!=version:raise ValueError('Unexpected output version directory.')
    verification=json.loads((root/'build-local-release/verification/verification.json').read_text(encoding='utf8'))
    audit=json.loads((root/'build-local-release/publication-audit.json').read_text(encoding='utf8'))
    if verification.get('state')!='passed' or verification.get('version')!=version or audit.get('state')!='passed':raise ValueError('Release gates did not pass.')
    if not audit.get('payload_checked') or not audit.get('launcher_checked'):raise ValueError('Incomplete privacy audit.')
    public_checks={key:verification[key] for key in ('state','version','single_file_only','foreground_unchanged','sidebar_scales','dependencies','no_game_started','update_handoff_checked','incremental_update_checked','stable_entry_checked')}
    if public_checks['update_handoff_checked'] is not True:raise ValueError('Frozen controller update handoff was not verified.')
    if public_checks['incremental_update_checked'] is not True:raise ValueError('File update reconstruction and handoff were not verified.')
    if public_checks['stable_entry_checked'] is not True:raise ValueError('Stable entry installation and relaunch were not verified.')
    public_checks['incremental_transfer']=verification['incremental_transfer']
    (args.directory/'verification.json').write_text(json.dumps(public_checks,indent=2)+'\n',encoding='utf8')
    (args.directory/'publication-audit.json').write_text(json.dumps(audit,indent=2)+'\n',encoding='utf8')
    files={p.name:digest(p) for p in sorted(args.directory.iterdir()) if p.suffix in ('.exe','.zip') or p.name in ('verification.json','publication-audit.json','update-manifest.json')}
    if list(name for name in files if name.endswith('.exe'))!=['HearthBeat-Bot-'+version+'.exe']:raise ValueError('Expected exactly one downloadable EXE.')
    manifest=dict(schema=1,version=version,commit=sha,repository=repository,run_id=os.environ['GITHUB_RUN_ID'],files=files,
        sizes={name:(args.directory/name).stat().st_size for name in files})
    (args.directory/'release-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
    hashes={**files,'release-manifest.json':digest(args.directory/'release-manifest.json')}
    (args.directory/'SHA256SUMS.txt').write_text(''.join(value+'  '+name+'\n' for name,value in sorted(hashes.items())),encoding='utf8')
    # Only intended public outputs are uploaded by the workflow.
    for p in list(args.directory.iterdir()):
        if p.name not in hashes and p.name!='SHA256SUMS.txt':p.unlink()
    print('Verified CI release manifest: '+version+' / '+sha)
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf8') as output:output.write('version='+version+'\n')


if __name__=='__main__':main()
