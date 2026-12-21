"""Hosted-CI-only frozen GUI handoff probe. No game process or input is used."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import win32api
import win32job
import win32process

from src.owned_processes import WorkerJob
from src.app_updates import atomic_json, handoff_payload, sha256


def verify_update_handoff(root, data, exe, application, version, staged=None):
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted':
        return False
    import psutil
    data=Path(data).resolve();application=Path(application).resolve()
    launcher=data/'updates/downloads'/version/Path(exe).name
    launcher.parent.mkdir(parents=True,exist_ok=True)
    if not launcher.exists():
        try:os.link(exe,launcher)
        except OSError:shutil.copy2(exe,launcher)
    staged=staged or dict(version=version,application=str(application),launcher=str(launcher),digest=sha256(launcher))
    marker=data/'old-controller-ready.json';marker.unlink(missing_ok=True)
    complete=data/'updates/handoff-complete.json';complete.unlink(missing_ok=True)
    atomic_json(data/'ui_config.json',dict(daily_schedule_enabled=False,update_check_enabled=False,update_auto_enabled=False))
    environment=os.environ.copy()
    environment.update(EMBERARK_DATA_DIR=str(data),EMBERARK_CONFIG_PATH=str(data/'ui_config.json'),PYINSTALLER_RESET_ENVIRONMENT='1')
    # This stub holds the real controller lease until it exits normally.
    source=('import time,json;from pathlib import Path;from src.desktop_instance import DesktopInstance;'
        'lease=DesktopInstance();'
        'Path('+repr(str(marker))+').write_text(json.dumps({"owner":lease.owner}));'
        'time.sleep(5);lease.close()')
    job=WorkerJob();desktop=None;process_handle=thread_handle=None
    user32=ctypes.WinDLL('user32',use_last_error=True)
    user32.CreateDesktopW.argtypes=[ctypes.c_wchar_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p]
    user32.CreateDesktopW.restype=ctypes.c_void_p;user32.CloseDesktop.argtypes=[ctypes.c_void_p]
    try:
        old=job.spawn([sys.executable,'-c',source],cwd=root,env=environment,creationflags=subprocess.CREATE_NO_WINDOW)
        deadline=time.monotonic()+15
        while not marker.exists():
            if old.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Controller lease stub failed')
            time.sleep(.1)
        if not json.loads(marker.read_text())['owner']:raise RuntimeError('Probe refused an existing desktop controller')
        packet=handoff_payload(staged,old.pid,psutil.Process(old.pid).create_time(),application,False,None,'',None)
        packet['visible']=False
        atomic_json(data/'updates/handoff.json',packet)
        name='HearthBeatVerify-handoff-'+str(os.getpid())
        desktop=user32.CreateDesktopW(name,None,None,0,0x01FF,None)
        if not desktop:raise ctypes.WinError(ctypes.get_last_error())
        environment.update(EMBERARK_CHECK_DESKTOP=name,EMBERARK_ENTRY_CHECK_ROOT=str(data.parent/'entry-shortcuts'))
        startup=win32process.STARTUPINFO();startup.lpDesktop=name
        command=subprocess.list2cmdline([str(application/'EmberArk.exe'),'--update-handoff',packet['token']])
        before=int(user32.GetForegroundWindow())
        process_handle,thread_handle,new_pid,_=win32process.CreateProcess(None,command,None,None,False,
            subprocess.CREATE_NO_WINDOW|0x4,environment,str(application),startup)
        win32job.AssignProcessToJobObject(job.handle,process_handle);win32process.ResumeThread(thread_handle)
        deadline=time.monotonic()+60
        while not complete.exists():
            if time.monotonic()>deadline or not psutil.pid_exists(new_pid):raise RuntimeError('Frozen update handoff failed before acknowledgement')
            time.sleep(.1)
        receipt=json.loads(complete.read_text(encoding='utf8'))
        owner=json.loads((data/'desktop-instance.json').read_text(encoding='utf8'))
        if receipt['version']!=version or receipt['pid']!=new_pid or owner['pid']!=new_pid or old.poll() is None:
            raise RuntimeError('Controller ownership did not transfer exclusively')
        if int(user32.GetForegroundWindow())!=before:raise RuntimeError('Update handoff changed foreground')
        if any(p.name().casefold()=='emberarkworker.exe' for p in psutil.Process(new_pid).children(recursive=True)):
            raise RuntimeError('Paused update probe unexpectedly started a Worker')
        return True
    finally:
        job.close()
        if thread_handle is not None:win32api.CloseHandle(thread_handle)
        if process_handle is not None:win32api.CloseHandle(process_handle)
        if desktop:user32.CloseDesktop(desktop)
