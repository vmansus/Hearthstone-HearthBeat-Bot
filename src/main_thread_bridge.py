"""Subscribe at Mono's native boundary, without patching managed JIT code."""


BRIDGE = r'''
const targetMainThread = __MAIN_THREAD_ID__;
let mainThreadCallbacks=0, bridgeRunning=false;
function mainThreadStatus(){return {transport:'mono_runtime_invoke',main_thread_id:targetMainThread,callbacks:mainThreadCallbacks};}
function installMainThreadCallback(callback){
 return Interceptor.attach(mono.getExportByName('mono_runtime_invoke'),{onLeave(){
  // The Unity window owner is selected by the host, never the first thread
  // which happens to call Mono (it could be a loading or network thread).
  if(Process.getCurrentThreadId()!==targetMainThread||bridgeRunning)return;
  mainThreadCallbacks++;bridgeRunning=true;
  try{callback();}finally{bridgeRunning=false;}
 }});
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
