"""Fail closed on private paths/material in curated sources and release payloads.

Reports contain relative file names and finding categories, never matched secrets.
This automated check is evidence for review, not a guarantee of zero disclosure.
"""
import argparse
import io
import json
import marshal
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SECRET = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{30,})')
PROFILE = re.compile(rb'(?i)[a-z]:[\\/]+users[\\/]+(?!public(?:[\\/]|$)|default(?:[\\/]|$)|all users(?:[\\/]|$))[a-z0-9_. -]+[\\/]')
FORBIDDEN = {'telegram.dat', 'telegram.new', 'ui_config.json', 'config.json', '.env', 'credentials.json',
             'assembly-csharp.dll', 'unityengine.coremodule.dll', 'csystem.dll',
             'hs.dll', 'interception.dll', 'inject-util.exe'}


def private_markers():
    home = Path.home()
    if (os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted'
            and home.name.casefold() in {'runneradmin','runner'}):
        # This generic hosted-runner identity also occurs in public wheel build
        # metadata. PROFILE still blocks every non-reviewed user path; only
        # exact original wheel hashes can use the upstream metadata exception.
        return []
    values = {str(home), home.as_posix(), os.environ.get('USERPROFILE', '')}
    # Exclude generic service-user names; still check their complete profile path.
    if len(home.name) >= 4 and home.name.lower() not in {'user', 'runner', 'default', 'public'}:
        values.add(home.name)
    return [value for value in values if value]


def inspect_bytes(data, markers):
    findings = set()
    if SECRET.search(data):
        findings.add('credential-pattern')
    if PROFILE.search(data):
        findings.add('absolute-user-profile')
    folded = data.lower()
    for marker in markers:
        if any(marker.lower().encode(encoding) in folded for encoding in ('utf-8', 'utf-16le')):
            findings.add('builder-private-path-or-name')
    return sorted(findings)


def inspect_name(name):
    path = PurePosixPath(name)
    failures = []
    if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
        failures.append('unsafe-archive-name')
    public_ca = name == 'EmberArk/_internal/certifi/cacert.pem'
    if path.name.lower() in FORBIDDEN or (path.suffix.lower() in {'.log', '.jsonl', '.sqlite3', '.db', '.pdb', '.pem', '.key'} and not public_ca):
        failures.append('private-or-excluded-material')
    parts = path.parts[1:] if path.parts and path.parts[0] == 'EmberArk' else path.parts
    if (any(part.lower() in {'__pycache__', '.git'} for part in parts)
            or (parts and parts[0].lower() in {'runtime', 'logs'})):
        failures.append('private-or-generated-directory')
    return failures


def reviewed_upstream(data, label, categories):
    """Permit only hash-verified, unchanged public wheel build metadata.

    Builder-private markers and credential matches can never be excepted.
    """
    import hashlib
    if 'absolute-user-profile' not in categories:return categories
    manifest = ROOT/'tools/publication-upstream-metadata.json'
    if not manifest.is_file():return categories
    entries = json.loads(manifest.read_text(encoding='utf8'))['files']
    key = 'PYZ/' + label.split('!PYZ/',1)[1] if '!PYZ/' in label else label
    entry = entries.get(key)
    if entry and entry['sha256'] == hashlib.sha256(data).hexdigest():
        return [category for category in categories if category != 'absolute-user-profile']
    return categories


def audit_sources(markers):
    from export_source import source_files
    findings = []
    files = sorted(set(source_files()))
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        for category in inspect_name(name) + inspect_bytes(path.read_bytes(), markers):
            findings.append({'file': name, 'category': category})
    return files, findings


def audit_frozen(path, markers, label):
    from PyInstaller.archive.readers import CArchiveReader
    reader = CArchiveReader(str(path))
    findings = []
    for name, entry in reader.toc.items():
        if name.lower().endswith('.pyz'):
            archive = reader.open_embedded_archive(name)
            for module in archive.toc:
                code = archive.extract(module)
                if code is None:
                    continue
                data = marshal.dumps(code)
                name = label + '!PYZ/' + module
                for category in reviewed_upstream(data, name, inspect_bytes(data, markers)):
                    findings.append({'file': name, 'category': category})
        elif entry[-1] == 's':
            for category in inspect_bytes(reader.extract(name), markers):
                findings.append({'file': label + '!' + name, 'category': category})
    return findings


def audit_payload(path, markers):
    findings = []
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(prefix='publication-audit-') as directory:
        for entry in archive.infolist():
            name = entry.filename
            data = archive.read(entry)
            for category in inspect_name(name) + reviewed_upstream(data, name, inspect_bytes(data, markers)):
                findings.append({'file': name, 'category': category})
            if name.endswith(('/EmberArk.exe', '/EmberArkWorker.exe', '/entry/HearthBeat-Bot.exe')):
                target = Path(directory) / PurePosixPath(name).name
                target.write_bytes(data)
                findings.extend(audit_frozen(target, markers, name))
            if name.endswith('.zip'):
                with zipfile.ZipFile(io.BytesIO(data)) as nested:
                    for member in nested.infolist():
                        for category in inspect_bytes(nested.read(member), markers):
                            findings.append({'file': name + '!' + member.filename, 'category': category})
    return findings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--payload', type=Path)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    markers = private_markers()
    files, findings = audit_sources(markers)
    if args.payload:
        findings.extend(audit_payload(args.payload, markers))
    if args.exe:
        findings.extend(audit_frozen(args.exe, markers, args.exe.name))
    report = dict(state='failed' if findings else 'passed', source_files=len(files),
                  payload_checked=bool(args.payload), launcher_checked=bool(args.exe), findings=findings)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())
