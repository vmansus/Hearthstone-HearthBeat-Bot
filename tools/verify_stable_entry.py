"""Hosted CI: installed entry survives download removal and repeated opening."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import time
import win32api
import win32event
import win32job
import win32process

from src.owned_processes import WorkerJob
from src.stable_entry import ENTRY_NAME,ensure_entry,select_runtime


def verify_stable_entry(data,download,version):
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':return False
    import psutil
    data=Path(data).resolve();download=Path(download).resolve()
    record=select_runtime(data);application=Path(record['application']).resolve()
    if record['version']!=version:raise RuntimeError('Entry selected a different release')
    check_root=data.parent/'entry-shortcuts'
    result=ensure_entry(application,data,(check_root/'desktop',check_root/'programs'))
    fixed=Path(result['launcher']);env=os.environ.copy()
    env.update(EMBERARK_DATA_DIR=str(data),EMBERARK_CONFIG_PATH=str(data/'ui_config.json'),PYINSTALLER_RESET_ENVIRONMENT='1')
    if download.parent!=(data.parent/'download'/version).resolve():raise ValueError('Only the isolated downloaded copy may be removed')
    download.unlink() # Official output and the full-fallback cache remain intact.
    job=WorkerJob();desktop=None;process_handles=[]
    user32=ctypes.WinDLL('user32',use_last_error=True)
    user32.CreateDesktopW.argtypes=[ctypes.c_wchar_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
    user32.CreateDesktopW.restype=ctypes.c_void_p;user32.CloseDesktop.argtypes=[ctypes.c_void_p]
    try:
        report=data/'entry-probe.json'
        probe=job.spawn([str(fixed),'--entry-check',str(report)],cwd=data,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        if probe.wait(timeout=90):raise RuntimeError('Fixed entry check failed after removing download')
        found=json.loads(report.read_text(encoding='utf8'))
        if found['version']!=version or Path(found['application']).resolve()!=application:
            raise RuntimeError('Fixed entry did not follow the activated incremental runtime')
        name='HearthBeatVerify-entry-'+str(os.getpid())
        desktop=user32.CreateDesktopW(name,None,None,0,0x01ff,None)
        if not desktop:raise ctypes.WinError(ctypes.get_last_error())
        env.update(EMBERARK_CHECK_DESKTOP=name,EMBERARK_ENTRY_CHECK_ROOT=str(check_root))
        startup=win32process.STARTUPINFO();startup.lpDesktop=name
        before=int(user32.GetForegroundWindow())
        def launch():
            handle,thread,_,_=win32process.CreateProcess(None,subprocess.list2cmdline([str(fixed)]),None,None,False,
                subprocess.CREATE_NO_WINDOW|0x4,env,str(data),startup)
            process_handles.extend([handle,thread]);win32job.AssignProcessToJobObject(job.handle,handle)
            win32process.ResumeThread(thread)
            if win32event.WaitForSingleObject(handle,90000)!=0 or win32process.GetExitCodeProcess(handle)!=0:
                raise RuntimeError('Installed fixed entry did not complete')
        launch()
        deadline=time.monotonic()+30;owner=None
        while time.monotonic()<deadline:
            try:
                candidate=json.loads((data/'desktop-instance.json').read_text(encoding='utf8'))
                process=psutil.Process(candidate['pid'])
                if abs(process.create_time()-candidate['created'])<.01 and Path(process.exe()).resolve()==application/'EmberArk.exe':
                    owner=candidate;break
            except (OSError,ValueError,KeyError,psutil.Error):pass
            time.sleep(.1)
        if owner is None:raise RuntimeError('Installed entry did not start the intended GUI')
        # The GUI must consume the second-open request, not merely create its
        # lease record and crash before its event loop starts.
        request=data/'desktop-show-request.json';request.unlink(missing_ok=True)
        launch();deadline=time.monotonic()+20
        while request.exists() and time.monotonic()<deadline:time.sleep(.1)
        current=json.loads((data/'desktop-instance.json').read_text(encoding='utf8'))
        if current['pid']!=owner['pid'] or request.exists():raise RuntimeError('Repeated entry did not reuse the existing controller')
        if any(child.name().casefold() in ('emberarkworker.exe','hearthstone.exe') for child in psutil.Process(owner['pid']).children(recursive=True)):
            raise RuntimeError('Paused entry verification unexpectedly started automation')
        if int(user32.GetForegroundWindow())!=before:raise RuntimeError('Entry verification changed foreground')
        return True
    finally:
        job.close()
        for handle in process_handles:win32api.CloseHandle(handle)
        if desktop:user32.CloseDesktop(desktop)
