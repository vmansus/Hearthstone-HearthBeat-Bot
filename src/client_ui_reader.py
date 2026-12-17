"""Read visible choice geometry on Unity's thread; never invoke game inputs."""
import json
from pathlib import Path
import threading
import time

SOURCE=r'''
const mono=Process.getModuleByName('mono-2.0-bdwgc.dll');
const api=(n,r,a)=>new NativeFunction(mono.getExportByName(n),r,a);
const domain=api('mono_get_root_domain','pointer',[])();
const attached=api('mono_thread_attach','pointer',['pointer'])(domain);
const find=api('mono_class_from_name','pointer',['pointer','pointer','pointer']);
const method=api('mono_class_get_method_from_name','pointer',['pointer','pointer','int']);
const utf=s=>Memory.allocUtf8String(s);
let image;
const getImage=api('mono_assembly_get_image','pointer',['pointer']);
const imageName=api('mono_image_get_name','pointer',['pointer']);
const visit=new NativeCallback(a=>{const i=getImage(a);if(imageName(i).readUtf8String()==='Assembly-CSharp')image=i;},'void',['pointer','pointer']);
api('mono_assembly_foreach','void',['pointer','pointer'])(visit,ptr(0));
if(!image)throw new Error('game_assembly_missing');
const update=method(find(image,utf(''),utf('InputManager')),utf('Update'),0);
if(update.isNull())throw new Error('main_thread_update_missing');
const code=api('mono_compile_method','pointer',['pointer'])(update);
const load=api('mono_domain_assembly_open','pointer',['pointer','pointer']);
const invoke=api('mono_runtime_invoke','pointer',['pointer','pointer','pointer','pointer']);
const toUtf8=api('mono_string_to_utf8','pointer',['pointer']);
const free=api('mono_free','void',['pointer']);
let take=null,collection=null,pending=null,busy=false;
Interceptor.attach(code,{onLeave(){
 if(!pending||busy)return;
 const request=pending;pending=null;busy=true;
 try{
  if(request.kind==='collection'){
   if(collection===null){
    const assembly=load(domain,utf(DLL_PATH));
    if(assembly.isNull())throw new Error('ui_reader_assembly_load_failed');
    collection=method(find(getImage(assembly),utf('EmberArk.UiRead'),utf('ReadOnlySnapshot')),utf('CollectionCounts'),1);
    if(collection.isNull())throw new Error('collection_query_missing');
   }
   const arg=api('mono_string_new','pointer',['pointer','pointer'])(domain,utf(request.ids));
   const args=Memory.alloc(Process.pointerSize);args.writePointer(arg);
   const error=Memory.alloc(Process.pointerSize);error.writePointer(ptr(0));
   const value=invoke(collection,ptr(0),args,error);
   if(!error.readPointer().isNull()||value.isNull())throw new Error('collection_query_failed');
   const data=toUtf8(value);let result;
   try{result=JSON.parse(data.readUtf8String());}finally{free(data);}
   result.game_pid=Process.id;result.thread_id=Process.getCurrentThreadId();request.resolve(result);return;
  }
  if(take===null){
   const assembly=load(domain,utf(DLL_PATH));
   if(assembly.isNull())throw new Error('ui_reader_assembly_load_failed');
   take=method(find(getImage(assembly),utf('EmberArk.UiRead'),utf('ReadOnlySnapshot')),utf('Take'),0);
   if(take.isNull())throw new Error('ui_snapshot_method_missing');
  }
  const exception=Memory.alloc(Process.pointerSize);exception.writePointer(ptr(0));
  const value=invoke(take,ptr(0),ptr(0),exception);
  if(!exception.readPointer().isNull()||value.isNull())throw new Error('ui_read_invoke_failed');
  const data=toUtf8(value);let result;
  try{result=JSON.parse(data.readUtf8String());}finally{free(data);}
  result.game_pid=Process.id;result.thread_id=Process.getCurrentThreadId();
  request.resolve(result);
 }catch(error){request.reject(new Error(String(error)));}
 finally{busy=false;}
}});
api('mono_thread_detach','void',['pointer'])(attached);
rpc.exports={snapshot(){return new Promise((resolve,reject)=>{
 if(pending){reject(new Error('ui_snapshot_busy'));return;}
 const request={resolve,reject};pending=request;
 setTimeout(()=>{if(pending===request){pending=null;reject(new Error('ui_main_thread_timeout'));}},1500);
});},collectioncounts(ids){return new Promise((resolve,reject)=>{
 if(pending){reject(new Error('ui_snapshot_busy'));return;}
 const task={resolve,reject,kind:'collection',ids};pending=task;
 setTimeout(()=>{if(pending===task){pending=null;reject(new Error('ui_main_thread_timeout'));}},1500);
});}};
'''


class ClientUiUnavailable(RuntimeError):
    pass


def load_main_thread_script(session, source):
    """Fall back only before any RPC/input when the update hook cannot load."""
    candidates=[source]
    if "utf('SceneMgr')" in source:
        candidates.append(source.replace("utf('SceneMgr')","utf('OverlayUI')"))
    errors=[]
    for candidate in candidates:
        script=session.create_script(candidate)
        messages=[]
        script.on('message',lambda message,data:messages.append(message))
        try:
            script.load()
            if 'snapshot' in script.list_exports_sync():return script
            raise ClientUiUnavailable('subscription_init:'+str(messages))
        except Exception as error:
            errors.append(str(error))
            try:script.unload()
            except Exception:pass
    raise ClientUiUnavailable('main_thread_subscription_failed: '+'; '.join(errors))


class ClientUiReader:
    def __init__(self,pid,executable,dll_path):
        self.pid=int(pid);self.executable=Path(executable).resolve()
        self.dll_path=Path(dll_path).resolve()
        self.session=None;self.script=None;self.lock=threading.Lock()
        self.cached=None;self.cached_at=0

    def snapshot(self,max_age=.08):
        import frida,psutil
        with self.lock:
            if self.cached is not None and time.monotonic()-self.cached_at<max_age:return self.cached
            actual=Path(psutil.Process(self.pid).exe()).resolve()
            if actual!=self.executable or actual.name.casefold()!='hearthstone.exe':
                raise ClientUiUnavailable('client_binding_mismatch')
            if self.script is None:
                if not self.dll_path.is_file():raise ClientUiUnavailable('ui_reader_dll_missing')
                self.session=frida.attach(self.pid)
                try:
                    self.script=self.session.create_script(SOURCE.replace('DLL_PATH',json.dumps(str(self.dll_path))))
                    self.script.load()
                except Exception:
                    self.close();raise
            began=time.monotonic()
            try:
                value=self.script.exports_sync.snapshot()
            except Exception as exc:
                self.close()
                raise ClientUiUnavailable('ui_transport:'+str(exc)) from exc
            if value.get('error'):
                self.last_error=value
                raise ClientUiUnavailable(value['error']+' [query='+str(value.get('error_query') or 'unknown')+']\n'+str(value.get('error_stack') or ''))
            if value.get('game_pid')!=self.pid or value.get('read_only') is not True:
                raise ClientUiUnavailable('ui_snapshot_binding_mismatch')
            value['received_monotonic']=time.monotonic()
            value['read_elapsed_ms']=round((time.monotonic()-began)*1000,1)
            self.cached=value;self.cached_at=time.monotonic()
            return value

    def collection_counts(self,card_ids):
        import re
        ids=list(dict.fromkeys(card_ids))
        if len(ids)>256 or any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_]+',v) for v in ids):
            raise ValueError('invalid_collection_card_ids')
        self.snapshot(.2)
        with self.lock:
            if self.script is None:raise ClientUiUnavailable('ui_reader_not_ready')
            result=self.script.exports_sync.collectioncounts(','.join(ids))
            if result.get('game_pid')!=self.pid or result.get('read_only') is not True or result.get('operation')!='collection_counts':
                raise ClientUiUnavailable('collection_response_mismatch')
            if result.get('error'):raise ClientUiUnavailable(result['error'])
            return result['counts']

    def close(self):
        session,self.session=self.session,None;self.script=None
        self.cached=None;self.cached_at=0
        if session is not None:session.detach()
