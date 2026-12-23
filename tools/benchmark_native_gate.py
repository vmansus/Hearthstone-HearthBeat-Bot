"""Measure the production gate in a disposable owned host, never a game PID."""
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.main_thread_bridge import BRIDGE


def owned_host_probe(iterations=10000):
    import frida,psutil
    # A native function and a second thread exercise the actual CModule gate.
    # No installed game, DLLs, mouse, window or user's Worker is accessed.
    setup=r'''
const count=Memory.alloc(4);count.writeU32(0);
const kernel=Process.getModuleByName('kernel32.dll');
const fixture=new CModule(`
 extern volatile unsigned int count;
 extern void* create_thread(void*,unsigned long long,unsigned int(*)(void*),void*,unsigned int,unsigned int*);
 extern unsigned int wait_thread(void*,unsigned int);
 extern int close_thread(void*);
 struct Work {unsigned int n;void(*tick)(void);};
 void tick(void){count++;}
 void run(unsigned int n,void(*tick)(void)){while(n--)tick();}
 unsigned int other(void*data){struct Work*w=data;run(w->n,w->tick);return 0;}
 int run_other(unsigned int n,void(*tick)(void)){
  struct Work w;w.n=n;w.tick=tick;
  void*thread=create_thread(0,0,other,&w,0,0);
  if(!thread)return 0;wait_thread(thread,0xffffffff);close_thread(thread);return 1;
 }`,{count,create_thread:kernel.getExportByName('CreateThread'),
 wait_thread:kernel.getExportByName('WaitForSingleObject'),close_thread:kernel.getExportByName('CloseHandle')});
const mono={getExportByName:()=>fixture.tick};
const run=new NativeFunction(fixture.run,'void',['uint','pointer'],{traps:'all'});
const other=new NativeFunction(fixture.run_other,'int',['uint','pointer'],{traps:'all'});
'''
    factory='function newGate(){\n'+BRIDGE.replace('__MAIN_THREAD_ID__','Process.getCurrentThreadId()')+'''
return {install:installMainThreadCallback,arm:armMainThreadCallback,disarm:disarmMainThreadCallback,
status:mainThreadStatus,keep:()=>[mainThreadNativeModule,mainThreadForward]};}
'''
    exercise=r'''
rpc.exports={probe(n){
 const gate=newGate();let delivered=0;
 const hook=gate.install(()=>{delivered++;run(1,fixture.tick);});
 Interceptor.flush();run(n,fixture.tick);
 if(delivered!==0)throw Error('idle gate entered JS');
 gate.arm();if(other(n,fixture.tick)!==1)throw Error('fixture thread failed');
 if(delivered!==0||!gate.status().armed)throw Error('wrong thread consumed request');
 run(n,fixture.tick);if(delivered!==1)throw Error('request was lost or repeated');
 gate.arm();gate.disarm();run(n,fixture.tick);
 if(delivered!==1)throw Error('expired request executed');
 gate.arm();run(n,fixture.tick);if(delivered!==2)throw Error('next request did not recover');
 hook.detach();Interceptor.flush();
 const results=[];
 for(const mode of ['legacy-js','native-demand']){
  const hooks=[],keepers=[];let js=0;
  for(let i=0;i<4;i++){
   if(mode==='legacy-js')hooks.push(Interceptor.attach(fixture.tick,{onLeave(){if(Process.getCurrentThreadId()===target)js++;}}));
   else{const g=newGate();keepers.push(g);hooks.push(g.install(()=>{js++;}));}
  }
  Interceptor.flush();run(100,fixture.tick);js=0;const samples=[];
  for(let i=0;i<3;i++){const start=Date.now();run(n,fixture.tick);samples.push(Date.now()-start);}
  for(const h of hooks)h.detach();Interceptor.flush();
  results.push({mode,listeners:4,iterations:n,repeats:3,ms:samples,js_callbacks:js});
 }
 return {idle_js_callbacks:0,wrong_thread_callbacks:0,delivered_requests:delivered,
 expired_requests_executed:0,game_accessed:false,results};
}};
'''
    source=setup+'\nconst target=Process.getCurrentThreadId();\n'+factory+exercise
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],
        creationflags=subprocess.CREATE_NO_WINDOW)
    session=None
    try:
        psutil.Process(child.pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        session=frida.attach(child.pid);script=session.create_script(source);script.load()
        return script.exports_sync.probe(iterations)
    finally:
        if session:session.detach()
        child.terminate();child.wait(timeout=5)


if __name__=='__main__':
    print(json.dumps(owned_host_probe(),indent=2))
