"""Verify reusable project components against their source build fingerprint."""
import argparse,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
NAMES=('EmberArk.UiRead.v060.dll','EmberArk.SessionTools.v31.dll','EmberArk.InputBridge.v5.dll')


def fingerprint():
    root=ROOT/'src/native_ui'
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*'))
            if p.suffix in ('.cs','.csproj','.props') and not {'obj','bin'}.intersection(p.relative_to(root).parts)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);parser.add_argument('--write-manifest',action='store_true');args=parser.parse_args()
    components={name:hashlib.sha256((args.directory/name).read_bytes()).hexdigest() for name in NAMES}
    value=dict(source=fingerprint(),binaries=components)
    path=args.directory/'components-manifest.json'
    if args.write_manifest:path.write_text(json.dumps(value,indent=2),encoding='utf8')
    elif json.loads(path.read_text(encoding='utf8'))!=value:raise ValueError('Recompile the changed native source or supply its matching components.')
    print('Native components verified.')


if __name__=='__main__':main()
