import json
import os
import shutil
import subprocess
import unittest
from unittest.mock import patch

from src.main_thread_bridge import BRIDGE,main_thread_id
from src.client_ui_reader import SOURCE


class NativeBridgeTests(unittest.TestCase):
    def test_window_binding_ignores_other_clients_and_secondary_windows(self):
        def enumerate_windows(callback,_):
            for hwnd in (1,2,3):callback(hwnd,None)
        with patch('win32gui.EnumWindows',side_effect=enumerate_windows), \
                patch('win32process.GetWindowThreadProcessId',side_effect=lambda hwnd:(hwnd*10,44 if hwnd<3 else 99)), \
                patch('win32gui.GetClassName',side_effect=lambda hwnd:'UnityWndClass' if hwnd!=2 else 'Other'):
            self.assertEqual(main_thread_id(44),10)

    def test_ambiguous_window_threads_fail_without_selecting_an_arbitrary_thread(self):
        def enumerate_windows(callback,_):
            callback(1,None);callback(2,None)
        with patch('win32gui.EnumWindows',side_effect=enumerate_windows), \
                patch('win32process.GetWindowThreadProcessId',side_effect=lambda hwnd:(hwnd*10,44)), \
                patch('win32gui.GetClassName',return_value='UnityWndClass'):
            with self.assertRaisesRegex(RuntimeError,'not unique'):main_thread_id(44)

    def test_readers_do_not_compile_or_patch_managed_update_methods(self):
        from src.client_rank_reader import SOURCE as rank
        from src.client_account_reader import SOURCE as account
        for source in (SOURCE,rank,account,BRIDGE):
            self.assertNotIn('mono_compile_method',source)
            self.assertNotIn("utf('Update')",source)
        self.assertIn("mono.getExportByName('mono_runtime_invoke')",BRIDGE)

    def test_actual_javascript_queue_expiry_thread_affinity_and_recursion(self):
        node=shutil.which('node')
        if not node:
            if os.environ.get('GITHUB_ACTIONS')=='true':self.fail('Node is required for hosted bridge verification')
            self.skipTest('Node not installed')
        # Execute the actual packaged queue and bridge against a small Mono /
        # Frida API double. No process attachment, native code or game input.
        program=r'''
const assert=require('node:assert/strict'),vm=require('node:vm');
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
let hooks,thread=77,calls=0,timers=[],reenter=false,failInvoke=false,missingImage=false,attaches=0,detaches=0;
const zero={isNull:()=>true};
const text=s=>({isNull:()=>false,readUtf8String:()=>s});
const memory=()=>({value:zero,n:0,writeU32(v){this.n=v;},readU32(){return this.n;},writePointer(v){this.value=v;},readPointer(){return this.value;},isNull:()=>false});
const ctx={console,Process:{id:44,getCurrentThreadId:()=>thread,getModuleByName:()=>({getExportByName:n=>n})},
    Interceptor:{attach(address,value){assert.equal(address,'mono_runtime_invoke');hooks=value;}},
    Memory:{alloc:memory,allocUtf8String:text},ptr:()=>zero,rpc:{exports:{}},
    setTimeout:callback=>{timers.push(callback);return timers.length;},
    NativeCallback:function(fn){return fn;},
    CModule:function(source,symbols){return {on_leave(){if(symbols.armed.readU32()!==1||thread!==77)return;symbols.armed.writeU32(0);symbols.dispatch();}};},
    NativeFunction:function(name){return (...args)=>{
        if(name==='mono_compile_method')throw Error('JIT compilation forbidden');
        if(name==='mono_thread_attach')attaches++;
        if(name==='mono_thread_detach')detaches++;
        if(name==='mono_assembly_foreach'){if(!missingImage)args[0](memory());return;}
        if(name==='mono_image_get_name')return text('Assembly-CSharp');
        if(name==='mono_runtime_invoke'){
            calls++;if(reenter)hooks.onLeave();if(failInvoke)throw Error('query failed');
            return text(JSON.stringify({read_only:true,scene:'HUB'}));
        }
        if(name==='mono_string_to_utf8')return args[0];
        return memory();
    }}
};
vm.createContext(ctx);vm.runInContext(input,ctx);
assert.equal(attaches,1);assert.equal(detaches,1);
// A bootstrap exception must release its Mono thread before script unload.
missingImage=true;const failedContext=Object.assign({},ctx,{rpc:{exports:{}}});
vm.createContext(failedContext);
assert.throws(()=>vm.runInContext(input,failedContext),/game_assembly_missing/);
assert.equal(attaches,2);assert.equal(detaches,2);missingImage=false;

(async()=>{
    let expired=ctx.rpc.exports.snapshot();
    thread=88;hooks.onLeave();assert.equal(calls,0);
    timers.shift()();await assert.rejects(expired,/ui_main_thread_timeout/);
    thread=77;hooks.onLeave();assert.equal(calls,0,'expired action must never be executed later');
    let first=ctx.rpc.exports.snapshot();
    await assert.rejects(ctx.rpc.exports.snapshot(),/ui_snapshot_busy/);
    reenter=true;hooks.onLeave();assert.equal((await first).thread_id,77);assert.equal(calls,1);
    hooks.onLeave();assert.equal(calls,1,'one request must not be replayed');
    failInvoke=true;let failed=ctx.rpc.exports.snapshot();hooks.onLeave();await assert.rejects(failed,/query failed/);
    failInvoke=false;let next=ctx.rpc.exports.snapshot();hooks.onLeave();assert.equal((await next).scene,'HUB');
    for(const expire of timers)expire();hooks.onLeave();assert.equal(calls,3);
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
        source=BRIDGE.replace('__MAIN_THREAD_ID__','77')+SOURCE.replace('DLL_PATH',json.dumps('test.dll'))
        completed=subprocess.run([node,'-e',program],input=json.dumps(source),text=True,
            capture_output=True,timeout=15)
        self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)
