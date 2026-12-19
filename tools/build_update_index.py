"""Publish a ranged ZIP index over the exact already-audited runtime payload."""
import argparse
import json
from pathlib import Path
import shutil
import struct
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.update_files import digest, validate_index


def build(payload,info_path,output):
    payload=Path(payload);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    info=json.loads(Path(info_path).read_text(encoding='utf8'))
    if digest(payload)!=info['sha256']:raise ValueError('Runtime payload hash mismatch')
    entries=[]
    with zipfile.ZipFile(payload) as archive,payload.open('rb') as source:
        members=archive.infolist()
        if len(members)!=len(info['files']) or {m.filename for m in members}!=set(info['files']):
            raise ValueError('Runtime payload inventory mismatch')
        for member in members:
            if member.flag_bits&1 or member.compress_type not in (0,8):raise ValueError('Unsupported runtime ZIP format')
            source.seek(member.header_offset)
            header=source.read(30)
            if len(header)!=30 or header[:4]!=b'PK\x03\x04':raise ValueError('Invalid ZIP local header')
            name_length,extra_length=struct.unpack_from('<HH',header,26)
            entries.append(dict(path=member.filename,sha256=info['files'][member.filename],
                size=member.file_size,compressed_size=member.compress_size,
                offset=member.header_offset+30+name_length+extra_length,method=member.compress_type))
    index=validate_index(dict(schema=1,version=info['version'],payload_sha256=info['sha256'],
        payload_size=payload.stat().st_size,files=entries))
    shutil.copy2(payload,output/'update-files.zip')
    (output/'update-manifest.json').write_text(json.dumps(index,separators=(',',':'))+'\n',encoding='utf8')
    return index


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('payload',type=Path);parser.add_argument('info',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();build(args.payload,args.info,args.output)
