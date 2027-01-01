"""Validate the actual downloadable file in an isolated user-data directory."""
import argparse,ctypes,json,os,shutil,subprocess,sys,time,traceback
import win32api,win32event,win32job,win32process
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.owned_processes import WorkerJob
parser=argparse.ArgumentParser();parser.add_argument('--exe',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--version',required=True);args=parser.parse_args()
BASE=args.output.resolve()
DOWNLOAD=BASE/'download'/args.version;REPORTS=BASE/'reports';DATA=BASE/'user-data'
REPORT=BASE/'verification.json'
def save(**values):REPORT.write_text(json.dumps(dict(at=time.time(),**values),ensure_ascii=False,indent=2),encoding='utf8')
try:
 REPORTS.mkdir(parents=True,exist_ok=True)
 DOWNLOAD.mkdir(parents=True,exist_ok=True)
 exe=DOWNLOAD/args.exe.name
 if exe.resolve()!=args.exe.resolve():shutil.copy2(args.exe,exe)
 env=os.environ.copy();system_root=os.environ.get('SystemRoot',r'C:\Windows');env['EMBERARK_DATA_DIR']=str(DATA);env['PATH']=os.pathsep.join([str(Path(system_root)/'System32'),system_root])
 env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
 def run(args,label,timeout=100):
  save(state=label)
  job=WorkerJob()
  desktop=None
  try:
   startup=None
   if label.startswith('checking_frozen_desktop'):
    user32=ctypes.WinDLL('user32',use_last_error=True)
    user32.CreateDesktopW.argtypes=[ctypes.c_wchar_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
    user32.CreateDesktopW.restype=ctypes.c_void_p
    user32.CloseDesktop.argtypes=[ctypes.c_void_p]
    name='HearthBeatVerify-'+str(os.getpid())
    env['EMBERARK_CHECK_DESKTOP']=name
    desktop=user32.CreateDesktopW(name,None,None,0,0x01FF,None)
    if not desktop:raise ctypes.WinError(ctypes.get_last_error())
    startup=subprocess.STARTUPINFO();startup.lpDesktop=name
   with (REPORTS/(label+'.log')).open('w',encoding='utf8') as output:
    if desktop:
     # subprocess.STARTUPINFO does not marshal dynamically assigned lpDesktop.
     # Set the real native field before any frozen-runtime initialization.
     native_startup=win32process.STARTUPINFO();native_startup.lpDesktop=name
     process_handle=thread_handle=None
     try:
      process_handle,thread_handle,_,_=win32process.CreateProcess(None,subprocess.list2cmdline([str(exe),*args]),None,None,False,subprocess.CREATE_NO_WINDOW|0x4,env,str(DOWNLOAD),native_startup)
      win32job.AssignProcessToJobObject(job.handle,process_handle)
      win32process.ResumeThread(thread_handle)
      if win32event.WaitForSingleObject(process_handle,int(timeout*1000))!=0:raise TimeoutError(label+' timed out')
      result=win32process.GetExitCodeProcess(process_handle)
      output.write('Native desktop probe exit: '+str(result)+'\n')
     finally:
      if thread_handle is not None:win32api.CloseHandle(thread_handle)
      if process_handle is not None:win32api.CloseHandle(process_handle)
    else:
     process=job.spawn([str(exe),*args],cwd=DOWNLOAD,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
     result=process.wait(timeout=timeout)
    if result:raise RuntimeError(label+' exited with '+str(result))
  finally:
   job.close()
   if desktop:user32.CloseDesktop(desktop)
 run(['--bootstrap-check',str(REPORTS/'bootstrap.json')],'extracting_and_verifying')
 bootstrap=json.loads((REPORTS/'bootstrap.json').read_text(encoding='utf8'))
 if Path(bootstrap['data']).resolve()!=DATA.resolve():raise RuntimeError('User-data isolation failed')
 env.update(EMBERARK_CHECK_DESKTOP='HearthBeatVerify-entry-install-'+str(os.getpid()),EMBERARK_ENTRY_CHECK_ROOT=str(BASE/'entry-shortcuts'))
 run(['--entry-install-check',str(REPORTS/'entry-install.json')],'checking_fixed_entry_install')
 run(['--desktop-check',str(REPORTS/'desktop.json')],'checking_frozen_desktop')
 desktop=json.loads((REPORTS/'desktop.json').read_text(encoding='utf8'))
 if desktop['version']!=args.version or not desktop['title'].startswith('HearthBeat Bot'):raise RuntimeError('Wrong product version/name')
 if desktop['log_level']!='INFO' or len(desktop['queue_modes'])!=3 or desktop['username_input_present']:raise RuntimeError('Release defaults failed')
 if desktop.get('update_check_enabled') is not True or desktop.get('update_auto_enabled') is not False or not {'程序更新','远程控制'}.issubset(desktop['tabs']):raise RuntimeError('Built-in updater defaults or packaged imports failed')
 if set(desktop.get('account_values',{}))!={'gold','pass_level','gold_note','pass_level_note'}:raise RuntimeError('Account progress panel missing from packaged desktop')
 interaction=desktop.get('natural_interaction',{})
 if interaction.get('natural_emote_max_per_game')!=5 or interaction.get('natural_emote_interval_seconds')!=30 or interaction.get('reply_enabled') is not False or interaction.get('scroll_available') is not True:raise RuntimeError('Packaged interaction settings/defaults failed')
 if not desktop.get('brand_fits'):raise RuntimeError('Sidebar brand was clipped')
 if not desktop.get('verification_desktop_bound') or desktop.get('foreground_owned_by_probe'):
  raise RuntimeError('Probe desktop isolation failed')
 for scale in (1.0,1.5,2.0):
  scale_report=REPORTS/('desktop-scale-'+str(scale)+'.json')
  run(['--desktop-check',str(scale_report),'--ui-scale',str(scale)],'checking_frozen_desktop_scale_'+str(scale))
  scaled=json.loads(scale_report.read_text(encoding='utf8'))
  if not scaled.get('brand_fits'):raise RuntimeError('Sidebar brand clipped at Tk scale '+str(scale))
  if not scaled.get('verification_desktop_bound') or scaled.get('foreground_owned_by_probe'):
   raise RuntimeError('Scaled probe desktop isolation failed')
 run(['--self-check'],'checking_packaged_dependencies_and_ocr',timeout=100)
 checks=json.loads((Path(bootstrap['application'])/'desktop-self-check.json').read_text(encoding='utf8'))
 if any(value!='ok' for value in checks['checks'].values()):raise RuntimeError('Packaged dependency self-check failed: '+json.dumps(checks['checks']))
 if sorted(p.name for p in DOWNLOAD.iterdir())!=[exe.name]:raise RuntimeError('Download test directory contained a sidecar file')
 from verify_update_handoff import verify_update_handoff
 handoff_checked=verify_update_handoff(ROOT,DATA,exe,bootstrap['application'],args.version)
 from verify_incremental_update import verify_incremental_update
 incremental=verify_incremental_update(ROOT,DATA,exe,bootstrap['application'],args.version,args.exe.parent)
 from verify_stable_entry import verify_stable_entry
 entry_checked=verify_stable_entry(DATA,exe,args.version)
 save(state='passed',stable_entry_checked=entry_checked,incremental_update_checked=incremental is not None,incremental_transfer=incremental,version=desktop['version'],title=desktop['title'],single_file_only=True,foreground_unchanged=True,sidebar_scales=[1.0,1.5,2.0],dependencies=checks['checks'],data=str(DATA),application=bootstrap['application'],no_game_started=True,update_handoff_checked=handoff_checked)
except Exception as exc:
 save(state='failed',error=str(exc),traceback=traceback.format_exc())
 raise SystemExit(1)
