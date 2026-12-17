"""Apply version-controlled repository controls using an admin's GitHub CLI."""
import argparse,json,subprocess
from pathlib import Path


def api(path,method='GET',body=None):
    args=['gh','api','--method',method,path]
    if body is not None:args+=['--input','-']
    result=subprocess.run(args,input=json.dumps(body) if body is not None else None,text=True,capture_output=True,check=True)
    return json.loads(result.stdout) if result.stdout.strip() else None


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--repo',required=True);args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    policy=json.loads((root/'.github/repository-settings.json').read_text(encoding='utf8'))
    base='repos/'+args.repo
    api(base,'PATCH',policy['repository'])
    api(base+'/branches/main/protection','PUT',policy['main_protection'])
    rules=api(base+'/rulesets');existing=next((r for r in rules if r['name']==policy['release_tags']['name']),None)
    api(base+'/rulesets'+('/'+str(existing['id']) if existing else ''),'PUT' if existing else 'POST',policy['release_tags'])
    api(base+'/actions/permissions','PUT',dict(enabled=True,allowed_actions='selected'))
    api(base+'/actions/permissions/selected-actions','PUT',dict(github_owned_allowed=True,verified_allowed=False,patterns_allowed=[]))
    api(base+'/actions/permissions/workflow','PUT',dict(default_workflow_permissions='read',can_approve_pull_request_reviews=False))
    api(base+'/environments/release','PUT',dict(deployment_branch_policy=dict(protected_branches=True,custom_branch_policies=False)))
    actual=api(base+'/branches/main/protection')
    contexts={check['context'] for check in actual['required_status_checks']['checks']}
    if contexts!={'policy','windows-tests','windows-build'} or not actual['enforce_admins']['enabled']:raise RuntimeError('Protection verification failed.')
    print('Configured main PR/check requirements, squash-only merges, immutable tags and main-only release environment.')


if __name__=='__main__':main()
