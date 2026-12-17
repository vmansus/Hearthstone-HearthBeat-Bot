import json,shutil,subprocess,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from src.background_launch import GuardedClientLaunch,PARENT_SOURCE

class BackgroundLaunchTests(unittest.TestCase):
    def setup_device(self):
        d=Mock();parents={};child=Mock();order=[]
        focus=Mock();focus.exports_sync.status.return_value={'armed':True};focus.exports_sync.release.return_value={'blocked':2}
        focus.load.side_effect=lambda:order.append('guard');child.create_script.return_value=focus
        for pid in (10,20):
            session=Mock();script=Mock();callbacks={}
            script.on.side_effect=lambda key,cb,c=callbacks:c.update({key:cb})
            script.exports_sync.status.return_value={'hooks':2}
            script.exports_sync.resume.side_effect=lambda pid:order.append('resume')
            session.create_script.return_value=script;parents[pid]=(session,script,callbacks)
        d.attach.side_effect=lambda pid:parents[pid][0] if pid in parents else child
        return d,parents,focus,order
    def test_exact_client_is_guarded_before_owned_suspension_is_released(self):
        d,p,s,order=self.setup_device()
        def invoke():p[10][2]['message']({'type':'send','payload':{'event':'target-created','pid':30}},None)
        with patch('frida.get_local_device',return_value=d):g=GuardedClientLaunch('C:/game/Hearthstone.exe',10,20,invoke)
        self.assertEqual(order,['resume','guard']);p[10][1].exports_sync.confirm.assert_called_once_with(30);self.assertEqual(g.pid,30);self.assertEqual(g.close()['blocked'],2)
        for session,script,_ in p.values():session.disable_child_gating.assert_not_called();script.exports_sync.release.assert_called_once()
    def test_failed_guard_kills_only_its_new_client_and_never_resumes_it(self):
        d,p,s,order=self.setup_device();s.exports_sync.status.return_value={'armed':False}
        def invoke():p[10][2]['message']({'type':'send','payload':{'event':'target-created','pid':30}},None)
        with patch('frida.get_local_device',return_value=d):
            with self.assertRaises(RuntimeError):GuardedClientLaunch('C:/game/Hearthstone.exe',10,20,invoke)
        p[10][1].exports_sync.abort.assert_called_once_with(30);p[10][1].exports_sync.confirm.assert_not_called();d.kill.assert_not_called()
    def test_creation_failure_does_not_launch_an_unguarded_client(self):
        d,p,s,order=self.setup_device()
        def invoke():p[20][2]['message']({'type':'send','payload':{'event':'launch-error','pid':30,'error':'duplicate_thread_handle_failed'}},None)
        with patch('frida.get_local_device',return_value=d):
            with self.assertRaises(RuntimeError):GuardedClientLaunch('C:/game/Hearthstone.exe',10,20,invoke)
        self.assertNotIn('resume',order);p[20][1].exports_sync.abort.assert_called_once_with(30);d.kill.assert_not_called()
    @unittest.skipUnless(shutil.which('node'),'Node is needed for JS predicate verification')
    def test_windows_launch_filter_matches_exact_installation(self):
        prefix=PARENT_SOURCE.split('function install(m)')[0].replace('TARGET_PATH',json.dumps('C:/game/Hearthstone.exe')).replace('TARGET_FOLDER',json.dumps('C:/game'))
        probe=r'''
const p=value=>({isNull:()=>value===null,readUtf16String:n=>n?value.slice(0,n):value});
function check(app,cmd,cwd){const a=[p(app),p(cmd),0,0,0,0,0,p(cwd)];return matches(a,{app:0,cmd:1,cwd:7});}
if(!check('C:/GAME/Hearthstone.exe','',null))throw Error('case insensitive exact path');
if(!check(null,'"C:/game/Hearthstone.exe" -launch -uid hs_beta',null))throw Error('quoted executable');
if(check('C:/other/Hearthstone.exe','',null))throw Error('wrong installation');
if(check(null,'"C:/game/Hearthstone.exe.other"',null))throw Error('prefix collision');
'''
        run=subprocess.run(['node','-e',"globalThis.Process={arch:'x64'};"+prefix+probe],capture_output=True,text=True)
        self.assertEqual(run.returncode,0,run.stderr)
