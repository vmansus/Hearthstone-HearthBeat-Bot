"""Validate a source publication tree without launching or accessing the game."""
import re
from pathlib import Path
from export_source import source_files


def main():
    root = Path(__file__).resolve().parents[1]
    files = sorted(set(source_files()))
    failures = []
    secret = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{30,}')
    for path in files:
        if not path.is_file():
            failures.append('missing: ' + str(path.relative_to(root)))
            continue
        if path.suffix.lower() in ('.dll', '.exe', '.sqlite3', '.log'):
            failures.append('binary/runtime material: ' + str(path.relative_to(root)))
        if path.suffix.lower() not in ('.ico', '.png'):
            content = path.read_text(encoding='utf8')
            if secret.search(content):
                failures.append('credential pattern: ' + str(path.relative_to(root)))
    if failures:
        raise SystemExit('\n'.join(failures))
    print(f'Source manifest checked: {len(files)} files; no missing entries or matched credential patterns.')
    print('This pattern check does not certify that all sensitive information has been removed.')


if __name__ == '__main__':
    main()
