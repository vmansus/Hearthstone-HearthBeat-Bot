"""Subscribe at Mono's native boundary, without patching managed JIT code."""


BRIDGE = r'''
const targetMainThread = __MAIN_THREAD_ID__;
let mainThreadCallbacks=0, bridgeRunning=false;
const mainThreadGate=Memory.alloc(4);mainThreadGate.writeU32(0);
let mainThreadNativeModule=null,mainThreadForward=null;
function armMainThreadCallback(){mainThreadGate.writeU32(1);}
function disarmMainThreadCallback(){mainThreadGate.writeU32(0);}
function mainThreadStatus(){return {transport:'mono_runtime_invoke',dispatch:'native-demand',main_thread_id:targetMainThread,callbacks:mainThreadCallbacks,armed:mainThreadGate.readU32()===1};}
function installMainThreadCallback(callback){
 mainThreadForward=new NativeCallback(()=>{
  disarmMainThreadCallback();
  if(bridgeRunning)return;
  mainThreadCallbacks++;bridgeRunning=true;
  try{callback();}finally{bridgeRunning=false;}
 },'void',[]);
 // An idle subscription never enters JS, even on a hot native boundary.
 // Only the one verified window thread can consume a queued request.
 // Mutable state is external: CModule's own data mapping is read-only.
 mainThreadNativeModule=new CModule(`
 extern volatile unsigned int armed;
 extern unsigned int current_thread_id(void);
 extern void dispatch(void);
 void on_leave(void *context){
  if(armed==0)return;
  if(current_thread_id()!=${targetMainThread})return;
  armed=0;dispatch();
 }`,{armed:mainThreadGate,
 current_thread_id:Process.getModuleByName('kernel32.dll').getExportByName('GetCurrentThreadId'),
 dispatch:mainThreadForward});
 return Interceptor.attach(mono.getExportByName('mono_runtime_invoke'),{onLeave:mainThreadNativeModule.on_leave});
}
'''


def main_thread_id(pid):
    import win32gui
    import win32process
    threads=set()
    def collect(hwnd,_):
        thread,owner=win32process.GetWindowThreadProcessId(hwnd)
        if owner==int(pid) and win32gui.GetClassName(hwnd)=='UnityWndClass':
            threads.add(thread)
    win32gui.EnumWindows(collect,None)
    if len(threads)!=1 or not next(iter(threads),0):
        raise RuntimeError('client_main_thread_unavailable:Unity window owner is not unique')
    return next(iter(threads))


def bind_main_thread_source(source,pid):
    thread=main_thread_id(pid)
    return BRIDGE.replace('__MAIN_THREAD_ID__',str(thread))+source
