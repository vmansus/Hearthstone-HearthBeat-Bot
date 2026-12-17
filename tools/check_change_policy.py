"""Validate reviewable branches, Conventional Commits and increasing versions."""
import ast,json,os,re,subprocess

COMMIT=re.compile(r'^(feat|fix|refactor|perf|test|docs|build|ci|chore|revert)(\([a-z0-9_. /-]+\))?!?: [^\r\n]{5,100}$')
BRANCH=re.compile(r'^(codex|feat|fix|refactor|perf|test|docs|build|ci|chore|dependabot)/[a-z0-9][a-z0-9._/-]*$')
VERSION=re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)([1-9]\d*))?$')


def version_key(value):
    match=VERSION.fullmatch(value)
    if not match:raise ValueError('Version must be X.Y.Z or X.Y.Z-rcN/alphaN/betaN.')
    major,minor,patch,stage,number=match.groups()
    return (int(major),int(minor),int(patch),{'alpha':0,'beta':1,'rc':2,None:3}[stage],int(number or 0))


def source_version(source):
    for node in ast.parse(source).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='PRODUCT_VERSION' for t in node.targets):
            value=ast.literal_eval(node.value);version_key(value);return value
    raise ValueError('PRODUCT_VERSION missing.')


def validate_pr(branch,title,messages,base_version,head_version):
    if not BRANCH.fullmatch(branch):raise ValueError('Use a named development branch, such as codex/description or fix/description.')
    if not COMMIT.fullmatch(title):raise ValueError('PR title must use Conventional Commits, e.g. fix(ui): preserve sidebar text.')
    for message in messages:
        if not COMMIT.fullmatch(message.splitlines()[0]):raise ValueError('Every new commit must use Conventional Commits; squash local fixups before pushing.')
    if version_key(head_version)<=version_key(base_version):raise ValueError('Every main merge releases a new version: increase PRODUCT_VERSION in this PR.')


def git(*args):return subprocess.check_output(['git',*args],text=True,encoding='utf8').strip()


def main():
    event=json.loads(open(os.environ['GITHUB_EVENT_PATH'],encoding='utf8').read())
    kind=os.environ['GITHUB_EVENT_NAME']
    if kind=='pull_request':
        pr=event['pull_request'];base=pr['base']['sha'];head=pr['head']['sha']
        messages=git('log','--format=%s','--no-merges',base+'..'+head).splitlines()
        base_version=source_version(git('show',base+':src/app_identity.py'))
        head_version=source_version(git('show',head+':src/app_identity.py'))
        validate_pr(pr['head']['ref'],pr['title'],messages,base_version,head_version)
    elif kind=='push':
        if os.environ.get('GITHUB_REF')!='refs/heads/main':raise ValueError('Release pushes must target main.')
        if not COMMIT.fullmatch(git('log','-1','--format=%s')):raise ValueError('Main commit title must be a Conventional Commit.')
        current=source_version(git('show','HEAD:src/app_identity.py'))
        previous=source_version(git('show','HEAD^:src/app_identity.py'))
        if version_key(current)<=version_key(previous):raise ValueError('Main version did not increase.')
    else:
        source_version(git('show','HEAD:src/app_identity.py'))
    print('Branch, commit and version policy passed.')


if __name__=='__main__':main()
