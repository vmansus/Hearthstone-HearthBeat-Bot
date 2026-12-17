"""Keep only a newly launched, exact-path client from activating during startup."""
from pathlib import Path
from threading import Event,Thread
import time
import json

FOCUS_SOURCE=r'''
let installed=false,blocked=0;const listeners=[],replaced=[],callbacks=[],windows=[];
const focusAbi=Process.arch==='ia32'?'stdcall':'default';
function install(m){
 if(installed||m.name.toLowerCase()!=='user32.dll')return;installed=true;
 for(const name of ['SetForegroundWindow','BringWindowToTop','SetActiveWindow']){
  const address=m.findExportByName(name);if(address===null)continue;
  const pointerResult=name==='SetActiveWindow';
  const cb=new NativeCallback(h=>{blocked++;return pointerResult?ptr(0):0;},pointerResult?'pointer':'int',['pointer'],focusAbi);
  callbacks.push(cb);Interceptor.replace(address,cb);replaced.push(address);
 }
 for(const name of ['ShowWindow','ShowWindowAsync']){
  const address=m.findExportByName(name);if(address!==null)listeners.push(Interceptor.attach(address,{onEnter(a){if([1,3,5,9,10].includes(a[1].toInt32())){a[1]=ptr(4);blocked++;}}}));
 }
 const position=m.findExportByName('SetWindowPos');
 if(position!==null)listeners.push(Interceptor.attach(position,{onEnter(a){a[6]=ptr(a[6].toUInt32()|0x10);}}));
 for(const name of ['CreateWindowExW','CreateWindowExA']){
  const address=m.findExportByName(name);if(address===null)continue;
  listeners.push(Interceptor.attach(address,{onEnter(a){this.changed=(a[3].toUInt32()&0x40000000)===0&&(a[0].toUInt32()&0x08000000)===0;if(this.changed)a[0]=ptr(a[0].toUInt32()|0x08000000);},onLeave(h){if(this.changed&&!h.isNull())windows.push(h);}}));
 }
}
const observer=Process.attachModuleObserver({onAdded:install});
rpc.exports={status(){return {armed:true,installed,blocked,windows:windows.length};},release(){
 const m=Process.findModuleByName('user32.dll');
 if(m!==null){
  const get=new NativeFunction(m.findExportByName('GetWindowLongPtrW')||m.getExportByName('GetWindowLongW'),'pointer',['pointer','int'],focusAbi);
  const set=new NativeFunction(m.findExportByName('SetWindowLongPtrW')||m.getExportByName('SetWindowLongW'),'pointer',['pointer','int','pointer'],focusAbi);
  const valid=new NativeFunction(m.getExportByName('IsWindow'),'int',['pointer'],focusAbi);
  for(const h of windows)if(valid(h))set(h,-20,ptr(get(h,-20).toUInt32()&~0x08000000));
 }
 observer.detach();for(const l of listeners)l.detach();for(const a of replaced)Interceptor.revert(a);
 return {blocked,windows:windows.length};
}};
const lifetime={};const releaseOnUnload=rpc.exports.release;
Script.bindWeak(lifetime,()=>{try{releaseOnUnload();}catch(_){}});
'''


PARENT_SOURCE=r'''
const target=TARGET_PATH.toLowerCase(),folder=TARGET_FOLDER.toLowerCase();
const listeners=[],seen=new Set(),busy=new Set(),paused=new Map(),replacements=[],callbacks=[];
let targetPid=0,hooks=0,blocked=0,blockAny=true;
const abi=Process.arch==='ia32'?'stdcall':'default';
function fn(m,n,r,a){return new NativeFunction(m.getExportByName(n),r,a,abi);}
function text(p,n){try{return p.isNull()?'':(n?p.readUtf16String(n):p.readUtf16String()).toLowerCase();}catch(_){return '';}}
function matches(a,s){const app=text(a[s.app]),cmd=text(a[s.cmd],target.length+2);return app===target||cmd.startsWith('"'+target+'"')||cmd.startsWith(target+' ')||(app==='hearthstone.exe'&&text(a[s.cwd])===folder);}
function install(m){
 if(!['kernel32.dll','kernelbase.dll','advapi32.dll','user32.dll'].includes(m.name.toLowerCase()))return;
 const k=Process.findModuleByName('kernel32.dll');if(k===null)return;
 const current=fn(k,'GetCurrentProcess','pointer',[]),duplicate=fn(k,'DuplicateHandle','int',['pointer','pointer','pointer','pointer','uint','int','uint']),suspend=fn(k,'SuspendThread','uint',['pointer']);
 for(const s of [{name:'CreateProcessW',app:0,cmd:1,flags:5,cwd:7,si:8,pi:9},{name:'CreateProcessAsUserW',app:1,cmd:2,flags:6,cwd:8,si:9,pi:10},{name:'CreateProcessWithTokenW',app:2,cmd:3,flags:4,cwd:6,si:7,pi:8},{name:'CreateProcessWithLogonW',app:4,cmd:5,flags:6,cwd:8,si:9,pi:10}]){
  const address=m.findExportByName(s.name);if(address===null||seen.has(address.toString()))continue;seen.add(address.toString());hooks++;
  listeners.push(Interceptor.attach(address,{onEnter(a){
   this.tid=Process.getCurrentThreadId();this.ours=!busy.has(this.tid)&&matches(a,s);if(!this.ours)return;
   busy.add(this.tid);this.pi=a[s.pi];this.wasSuspended=(a[s.flags].toUInt32()&4)!==0;a[s.flags]=ptr(a[s.flags].toUInt32()|4);
   this.si=a[s.si];this.flagOffset=Process.pointerSize===8?60:44;this.showOffset=this.flagOffset+4;
   this.oldFlags=this.si.add(this.flagOffset).readU32();this.oldShow=this.si.add(this.showOffset).readU16();
   this.si.add(this.flagOffset).writeU32(this.oldFlags|1);this.si.add(this.showOffset).writeU16(4);
  },onLeave(result){
   if(!this.ours)return;busy.delete(this.tid);this.si.add(this.flagOffset).writeU32(this.oldFlags);this.si.add(this.showOffset).writeU16(this.oldShow);if(result.toInt32()===0)return;
   const pid=this.pi.add(2*Process.pointerSize).readU32(),thread=this.pi.add(Process.pointerSize).readPointer(),out=Memory.alloc(Process.pointerSize),processOut=Memory.alloc(Process.pointerSize);
   if(this.wasSuspended)suspend(thread);
   if(!duplicate(current(),thread,current(),out,0,0,2)||!duplicate(current(),this.pi.readPointer(),current(),processOut,0,0,2)){
    fn(k,'TerminateProcess','int',['pointer','uint'])(this.pi.readPointer(),1);
    send({event:'launch-error',error:'duplicate_launch_handle_failed',pid});return;
   }
   targetPid=pid;paused.set(pid,{thread:out.readPointer(),process:processOut.readPointer(),resumed:false});send({event:'target-created',pid});
  }}));
 }
 if(m.name.toLowerCase()==='user32.dll'){
  const owner=fn(m,'GetWindowThreadProcessId','uint',['pointer','pointer']);
  for(const name of ['SetForegroundWindow','BringWindowToTop','SetActiveWindow']){
   const address=m.findExportByName(name);if(address===null)continue;
   const ret=name==='SetActiveWindow'?'pointer':'int',original=new NativeFunction(address,ret,['pointer'],abi);
   const callback=new NativeCallback(h=>{const p=Memory.alloc(4);p.writeU32(0);owner(h,p);if(targetPid!==0&&p.readU32()===targetPid){blocked++;return ret==='pointer'?ptr(0):0;}return original(h);},ret,['pointer'],abi);
   callbacks.push(callback);Interceptor.replace(address,callback);replacements.push(address);
  }
  const permit=m.findExportByName('AllowSetForegroundWindow');
  if(permit!==null){
   const original=new NativeFunction(permit,'int',['uint'],abi);
   const callback=new NativeCallback(pid=>{if((targetPid!==0&&pid===targetPid)||(blockAny&&pid===0xffffffff)){blocked++;return 0;}return original(pid);},'int',['uint'],abi);
   callbacks.push(callback);Interceptor.replace(permit,callback);replacements.push(permit);
  }
 }
}
const observer=Process.attachModuleObserver({onAdded:install});
rpc.exports={status(){return {hooks};},settarget(pid){targetPid=pid;},guardready(){blockAny=false;},confirm(pid){
 const h=paused.get(pid);if(h===undefined)return;const k=Process.getModuleByName('kernel32.dll');
 fn(k,'CloseHandle','int',['pointer'])(h.thread);fn(k,'CloseHandle','int',['pointer'])(h.process);paused.delete(pid);
},abort(pid){
 const h=paused.get(pid);if(h===undefined)return;const k=Process.getModuleByName('kernel32.dll');
 fn(k,'TerminateProcess','int',['pointer','uint'])(h.process,1);fn(k,'CloseHandle','int',['pointer'])(h.thread);fn(k,'CloseHandle','int',['pointer'])(h.process);paused.delete(pid);
},resume(pid){
 const h=paused.get(pid);if(h===undefined)throw new Error('unknown_owned_launch');
 const k=Process.getModuleByName('kernel32.dll');if(!h.resumed){fn(k,'ResumeThread','uint',['pointer'])(h.thread);h.resumed=true;}
},release(){
 observer.detach();for(const l of listeners)l.detach();for(const a of replacements)Interceptor.revert(a);
 const k=Process.getModuleByName('kernel32.dll');
 for(const [pid,h] of paused){
  fn(k,'TerminateProcess','int',['pointer','uint'])(h.process,1);
  fn(k,'CloseHandle','int',['pointer'])(h.thread);fn(k,'CloseHandle','int',['pointer'])(h.process);
 }paused.clear();return {blocked};
}};
const lifetime={};const releaseOnUnload=rpc.exports.release;
Script.bindWeak(lifetime,()=>{try{releaseOnUnload();}catch(_){}});
'''


class GuardedClientLaunch:
    def __init__(self, executable, launcher_pid, agent_pid, invoke, *, timeout=35):
        import frida
        self.device=frida.get_local_device();self.parents=[];self.session=None;self.script=None
        self.pid=None;self.error=None;self.done=Event();self.executable=Path(executable).resolve()
        self.parent_ids={int(launcher_pid),int(agent_pid)}
        def created(message,data,parent_script):
            payload=message.get('payload',{})
            if message.get('type')!='send' or payload.get('event') not in ('target-created','launch-error'):return
            pid=payload['pid']
            try:
                if payload['event']=='launch-error':raise RuntimeError(payload['error'])
                if self.pid is not None:raise RuntimeError('More than one matching client was launched')
                self.pid=pid
                for _,script in self.parents:script.exports_sync.settarget(pid)
                parent_script.exports_sync.resume(pid)
                self.session=self.device.attach(pid)
                self.script=self.session.create_script(FOCUS_SOURCE);self.script.load()
                if self.script.exports_sync.status().get('armed') is not True:raise RuntimeError('Startup focus guard not armed')
                parent_script.exports_sync.confirm(pid)
                for _,script in self.parents:script.exports_sync.guardready()
                self.done.set()
            except Exception as error:
                self.error=error
                try:parent_script.exports_sync.abort(pid)
                except Exception:pass
                self.done.set()
        try:
            for pid in self.parent_ids:
                session=self.device.attach(pid)
                source=PARENT_SOURCE.replace('TARGET_PATH',json.dumps(str(self.executable))).replace('TARGET_FOLDER',json.dumps(str(self.executable.parent)))
                script=session.create_script(source)
                # Frida RPC must never run on its message-dispatch thread.
                script.on('message',lambda message,data,s=script:Thread(target=created,args=(message,data,s),daemon=True,name='guard-new-client').start())
                script.load();self.parents.append((session,script))
                if script.exports_sync.status().get('hooks',0)<=0:raise RuntimeError('No guarded Windows launch API available')
            invoke()
            if not self.done.wait(timeout):raise TimeoutError('未捕获到指定路径的新客户端；没有解除后台启动保护')
            if self.error is not None:raise self.error
        except Exception:
            self.close();raise

    def _release_parents(self):
        for session,script in self.parents:
            try:script.exports_sync.release()
            except Exception:pass
            try:session.detach()
            except Exception:pass
        self.parents=[]

    def close(self):
        self._release_parents()
        result={}
        if self.script is not None:
            try:result=self.script.exports_sync.release()
            except Exception:pass
            self.script=None
        if self.session is not None:
            try:self.session.detach()
            except Exception:pass
            self.session=None
        return result
