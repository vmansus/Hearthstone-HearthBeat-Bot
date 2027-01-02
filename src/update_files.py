"""Verified file-level updates; existing application directories are read-only."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import uuid
import zlib

MAX_FILE = 1024**3
MAX_TOTAL = 8*1024**3
MAX_INDEX = 8*1024**2
HEX = re.compile('[0-9a-f]{64}')
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(?:alpha|beta|rc)[1-9]\d*)?')


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def relative_path(name):
    if not isinstance(name,str) or any(c in name for c in '\\:<>"|?*') or any(ord(c)<32 for c in name):
        raise ValueError('Unsafe update path')
    path=PurePosixPath(name)
    if path.is_absolute() or path.as_posix()!=name or len(path.parts)<2 or path.parts[0]!='EmberArk':
        raise ValueError('Update path must be inside the application')
    reserved={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    for part in path.parts:
        if part in ('.','..') or part.endswith(('.', ' ')) or len(part)>255 or part.split('.')[0].upper() in reserved:
            raise ValueError('Unsafe Windows update path')
    if path.parts[1].casefold() in ('runtime','logs','ui_config.json','statistics.sqlite3'):
        raise ValueError('User data may not be part of a runtime update')
    return path


def validate_index(index):
    if (not isinstance(index,dict) or index.get('schema')!=1
            or not VERSION.fullmatch(index.get('version',''))
            or not HEX.fullmatch(index.get('payload_sha256',''))
            or type(index.get('payload_size')) is not int or not 0<index['payload_size']<=MAX_FILE
            or not isinstance(index.get('files'),list) or not 1<=len(index['files'])<=20000):
        raise ValueError('Invalid file update manifest')
    names=set();ranges=[];total=0
    for entry in index['files']:
        name=relative_path(entry.get('path'))
        key=str(name).casefold()
        if key in names:raise ValueError('Duplicate or case-colliding update file')
        names.add(key)
        if not HEX.fullmatch(entry.get('sha256','')):raise ValueError('Invalid file hash')
        size,offset,compressed=entry.get('size'),entry.get('offset'),entry.get('compressed_size')
        if (any(type(v) is not int for v in (size,offset,compressed)) or not 0<=size<=MAX_FILE
                or offset<0 or compressed<0 or offset+compressed>index['payload_size']
                or type(entry.get('method')) is not int or entry['method'] not in (0,8)
                or (entry['method']==0 and compressed!=size)):
            raise ValueError('Invalid update file size/range')
        if compressed:ranges.append((offset,offset+compressed))
        total+=size
    if total>MAX_TOTAL:raise ValueError('Update runtime exceeded size limit')
    for name in names:
        if any(str(parent).casefold() in names for parent in PurePosixPath(name).parents):
            raise ValueError('File/directory update collision')
    ranges.sort()
    if any(a[1]>b[0] for a,b in zip(ranges,ranges[1:])):raise ValueError('Overlapping update ranges')
    required={'EmberArk/EmberArk.exe','EmberArk/EmberArkWorker.exe','EmberArk/cards.json'}
    if not required.issubset({entry['path'] for entry in index['files']}):raise ValueError('Incomplete application manifest')
    return index


def matches(path, entry):
    try:return path.is_file() and path.stat().st_size==entry['size'] and digest(path)==entry['sha256']
    except OSError:return False


def verify_tree(root,index):
    root=Path(root).resolve()
    for entry in validate_index(index)['files']:
        path=root.joinpath(*relative_path(entry['path']).parts).resolve()
        if not path.is_relative_to(root) or not matches(path,entry):
            raise ValueError('Runtime file validation failed: '+entry['path'])
    return True


def write_download(stream,entry,target):
    """Decode one exact compressed ZIP member, with bounded output and no extraction paths."""
    decoder=zlib.decompressobj(-15) if entry['method']==8 else None
    checksum=hashlib.sha256();received=written=0
    temporary=target.with_name(target.name+'.'+uuid.uuid4().hex+'.part')
    try:
        with temporary.open('xb') as output:
            for chunk in iter(lambda:stream.read(1024*1024),b''):
                received+=len(chunk)
                if received>entry['compressed_size']:raise ValueError('Update range exceeded declared size')
                pending=chunk
                while pending:
                    data=decoder.decompress(pending,min(1024*1024,entry['size']+1-written)) if decoder else pending
                    pending=decoder.unconsumed_tail if decoder else b''
                    written+=len(data)
                    if written>entry['size']:raise ValueError('Inflated update file exceeded size limit')
                    checksum.update(data);output.write(data)
            if decoder and (not decoder.eof or decoder.unused_data):raise ValueError('Invalid or incomplete compressed file')
        if received!=entry['compressed_size'] or written!=entry['size'] or checksum.hexdigest()!=entry['sha256']:
            raise ValueError('Downloaded update file checksum mismatch: '+entry['path'])
        os.replace(temporary,target)
    finally:temporary.unlink(missing_ok=True)
    return received


@contextmanager
def verified_delta(opener, size, checksum, progress):
    """Download the only payload once, bound it to its release before extracting."""
    import tempfile
    import zipfile

    if type(size) is not int or not 0 < size <= MAX_FILE or not HEX.fullmatch(checksum):
        raise ValueError("Invalid delta metadata")
    with tempfile.TemporaryFile() as output:
        received = 0
        actual = hashlib.sha256()
        with opener() as response:
            for chunk in iter(lambda: response.read(512 * 1024), b""):
                received += len(chunk)
                if received > size:
                    raise ValueError("Oversized delta")
                output.write(chunk)
                actual.update(chunk)
                progress(received * 85 // size)
        if received != size or actual.hexdigest() != checksum:
            raise ValueError("Delta checksum mismatch")
        output.seek(0)
        with zipfile.ZipFile(output) as archive:
            yield archive


def patch_members(archive,index):
    by_name={entry["path"]:entry for entry in index["files"]}
    names=set()
    for item in archive.infolist():
        entry=by_name.get(item.filename)
        if (not entry or item.filename in names or item.file_size!=entry["size"]
                or item.compress_type not in (0,8) or item.flag_bits & 1):
            raise ValueError("Unexpected delta member")
        names.add(item.filename)
    return names


@contextmanager
def assemble(data,index,index_digest,current_application,range_reader,progress=lambda value:None,*,patch=None):
    """Yield a verified temporary cache; caller may probe it before committing it."""
    validate_index(index)
    if not HEX.fullmatch(index_digest):raise ValueError('Invalid index hash')
    packages=Path(data).resolve()/'packages';packages.mkdir(parents=True,exist_ok=True)
    final=packages/(index['version']+'-delta-'+index_digest[:12])
    stats=dict(mode='files',reused_files=0,reused_bytes=0,downloaded_files=0,downloaded_bytes=0)
    if final.exists():
        verify_tree(final,index)
        stats.update(reused_files=len(index['files']),reused_bytes=sum(e['size'] for e in index['files']))
        yield final,final,stats
        return
    source=Path(current_application).resolve()
    if not source.is_dir():raise ValueError('No existing runtime is available for file reuse')
    if shutil.disk_usage(packages).free < sum(e['size'] for e in index['files'])+64*1024**2:
        raise OSError('增量准备所需磁盘空间不足')
    legacy_download=None
    members=patch_members(patch,index) if patch is not None else set()
    if patch is not None:
        stats['downloaded_bytes']=patch.fp.seek(0,2)
    temporary=packages/('.delta-staging-'+uuid.uuid4().hex)
    temporary.mkdir(exist_ok=False)
    try:
        for number,entry in enumerate(index['files'],1):
            relative=relative_path(entry['path'])
            target=temporary.joinpath(*relative.parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            if not target.resolve().is_relative_to(temporary.resolve()):raise ValueError('Update path escaped staging')
            old=source.joinpath(*relative.parts[1:])
            if matches(old,entry):
                # Copies isolate the running version even if a library/model is
                # unexpectedly modified by the new version later.
                shutil.copy2(old,target)
                stats['reused_files']+=1;stats['reused_bytes']+=entry['size']
            elif patch is not None:
                if entry['path'] not in members:
                    raise ValueError('Missing or damaged base file')
                with patch.open(entry['path']) as stream:
                    write_download(stream,dict(entry,method=0,compressed_size=entry['size']),target)
                stats['downloaded_files']+=1
            elif entry['compressed_size']:
                # Legacy releases have no patch. A single changed file can
                # still use one range. Never loop over a list of requests.
                if legacy_download is not None:
                    raise ValueError('旧版发行包缺少批量差分文件')
                legacy_download=entry,target
            else:
                target.write_bytes(b'')
                if not matches(target,entry):raise ValueError('Invalid empty update member')
            progress(85+number*14//len(index['files']) if patch is not None else number*90//len(index['files']))
        if legacy_download is not None:
            entry,target=legacy_download
            with range_reader(entry['offset'],entry['compressed_size']) as stream:
                stats['downloaded_bytes']=write_download(stream,entry,target)
            stats['downloaded_files']=1
        verify_tree(temporary,index)
        progress(100)
        yield temporary,final,stats
    finally:
        if temporary.exists():
            # Delete only this newly-created cache, never the source or user data.
            if temporary.resolve().parent!=packages.resolve() or not temporary.name.startswith('.delta-staging-'):
                raise ValueError('Unsafe update staging cleanup')
            shutil.rmtree(temporary)


def validate_staged_files(data,staged,verify_files=True):
    data=Path(data).resolve();version=staged.get('version','');value=staged.get('digest','')
    if not VERSION.fullmatch(version) or not HEX.fullmatch(value):raise ValueError('Invalid file update identity')
    manifest=data/'updates/downloads'/version/'update-manifest.json'
    if (Path(staged.get('manifest','')).resolve()!=manifest or manifest.stat().st_size>MAX_INDEX
            or digest(manifest)!=value):
        raise ValueError('File update manifest is missing or changed')
    raw=manifest.read_bytes()
    if len(raw)>MAX_INDEX:raise ValueError('Oversized file update manifest')
    index=validate_index(json.loads(raw))
    root=data/'packages'/(version+'-delta-'+value[:12])
    if index['version']!=version or Path(staged['application']).resolve()!=root/'EmberArk':
        raise ValueError('File update application identity mismatch')
    if verify_files:verify_tree(root,index)
    return staged
