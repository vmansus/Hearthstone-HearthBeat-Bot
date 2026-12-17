"""Read PE metadata only; verify that build contracts preserve the bound ABI."""
import argparse
import json
from pathlib import Path
import dnfile

ROOT=Path(__file__).resolve().parents[1]
CLIENT_ASSEMBLIES={'Assembly-CSharp','UnityEngine.CoreModule'}


def inspect_abi(path):
    pe=dnfile.dnPE(str(path))
    tables=pe.net.mdtables
    if not any(str(method.Name)=='Push' and method.Rva for method in tables.MethodDef):
        raise ValueError('InputBridge must contain project implementation code, not a reference-only assembly.')
    def type_name(table,index):
        row=getattr(tables,table).rows[index-1]
        name='.'.join(filter(None,(str(row.TypeNamespace),str(row.TypeName))))
        if table=='TypeRef' and row.ResolutionScope.table.name=='AssemblyRef':
            return str(row.ResolutionScope.row.Name)+'::'+name
        return name
    def signature(blob):
        offset=0
        def integer():
            nonlocal offset
            first=blob[offset];offset+=1
            if first<128:return first
            if first<192:
                value=((first&63)<<8)|blob[offset];offset+=1;return value
            value=((first&31)<<24)|int.from_bytes(blob[offset:offset+3],'big');offset+=3;return value
        def item():
            kind=integer()
            simple={1:'void',2:'bool',3:'char',4:'i1',5:'u1',6:'i2',7:'u2',8:'i4',9:'u4',10:'i8',11:'u8',12:'r4',13:'r8',14:'string',28:'object'}
            if kind in simple:return simple[kind]
            if kind in (15,16,29):return {15:'ptr',16:'ref',29:'array'}[kind]+'('+item()+')'
            if kind in (17,18):
                token=integer();table={0:'TypeDef',1:'TypeRef',2:'TypeSpec'}[token&3]
                return type_name(table,token>>2)
            raise ValueError('Unsupported signature kind: '+str(kind))
        flags=integer()
        if flags&16:raise ValueError('Generic ABI signature needs explicit review')
        count=integer();result=item();parameters=[item() for _ in range(count)]
        if offset!=len(blob):raise ValueError('Unparsed signature data')
        return dict(instance=bool(flags&32),returns=result,parameters=parameters)
    assemblies={str(r.Name):dict(version='.'.join(str(getattr(r,n)) for n in ('MajorVersion','MinorVersion','BuildNumber','RevisionNumber')),
        public_key_token=r.PublicKey.value.hex()) for r in tables.AssemblyRef if str(r.Name) in CLIENT_ASSEMBLIES}
    members=[]
    for row in tables.MemberRef:
        if row.Class.table.name!='TypeRef':continue
        owner=type_name('TypeRef',row.Class.row_index)
        if owner.split('::')[0] not in CLIENT_ASSEMBLIES:continue
        members.append(dict(owner=owner,name=str(row.Name),**signature(row.Signature.value)))
    interface=[]
    for row in tables.TypeDef:
        if str(row.TypeName)!='VirtualMouse':continue
        for member in row.MethodList:
            method=member.row
            if method.Flags.mdPublic and str(method.Name).startswith('Get'):
                interface.append(dict(name=str(method.Name),**signature(method.Signature.value)))
    pe.close()
    return dict(assemblies=assemblies,members=sorted(members,key=lambda x:(x['owner'],x['name'])),
                input_methods=sorted(interface,key=lambda x:x['name']))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('component',type=Path)
    args=parser.parse_args()
    expected=json.loads((ROOT/'src/native_ui/contracts/abi.json').read_text(encoding='utf8'))
    if inspect_abi(args.component)!=expected['abi']:raise SystemExit('InputBridge ABI differs from the reviewed client surface.')
    contract=(ROOT/'src/native_ui/contracts/Unity/Contract.cs').read_text(encoding='utf8')
    if 'Mouse0=323' not in contract:raise SystemExit('Mouse0 compile-time value differs from reviewed client surface.')
    print('Reference-contract ABI matches the reviewed installed-client build; no game assemblies loaded.')


if __name__=='__main__':main()
