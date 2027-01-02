"""Start only the installed, signed NetEase Box using the controller's own rights."""
import os
from pathlib import Path
import subprocess
import time

from src.startup_dependencies import StartupDependencyError, component_box_pid, box_processes


def signed_box():
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion",
                        0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        base = Path(winreg.QueryValueEx(key, "ProgramFilesDir (x86)")[0]).resolve()
    path = base / "Netease" / "HSA" / "HSAng.exe"
    if not path.is_file() or path.resolve() != path:
        raise StartupDependencyError("未找到默认安装的网易炉石盒子，请先手动启动")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    check = (
        "$s=Get-AuthenticodeSignature -LiteralPath $env:HB_BOX_FILE; "
        "if($s.Status -ne 'Valid' -or "
        "$s.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'NetEase (Hangzhou) Network Co., Ltd')"
        "{exit 1}; exit 0"
    )
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                             "$ErrorActionPreference='Stop'; " + check],
                            env=dict(os.environ, HB_BOX_FILE=str(path), PSModulePath=str(shell.parent / "Modules")),
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=20,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise StartupDependencyError("无法确认网易炉石盒子签名，请先手动启动")
    return path


def launch(path):
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    try:
        return subprocess.Popen([str(path)], cwd=path.parent, startupinfo=startup,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError as error:
        if getattr(error, "winerror", None) == 740:
            raise StartupDependencyError("盒子需要管理员权限，请在电脑上先启动盒子") from error
        raise


def ensure_box(cancelled):
    if box_processes():
        return component_box_pid()
    path = signed_box()
    if cancelled():
        raise StartupDependencyError("已取消启动盒子")
    if box_processes():
        return component_box_pid()
    child = launch(path)
    stable = 0
    for _ in range(60):
        if cancelled():
            raise StartupDependencyError("已取消等待盒子")
        if child.poll() is not None:
            raise StartupDependencyError("盒子启动后已退出，请检查电脑端")
        boxes = box_processes()
        if boxes and boxes != [child.pid]:
            raise StartupDependencyError("盒子进程已变化，未切换推荐来源")
        stable = stable + 1 if boxes else 0
        if stable >= 6:
            return child.pid
        time.sleep(.5)
    raise StartupDependencyError("等待盒子启动超时")
