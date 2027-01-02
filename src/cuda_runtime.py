"""Optional Windows CPython 3.12 CUDA overlay shared by versioned app installs."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

from src.app_paths import user_data_dir

NAME = "torch-2.7.1-cu128-cp312"
URL = "https://download-r2.pytorch.org/whl/cu128/torch-2.7.1%2Bcu128-cp312-cp312-win_amd64.whl"
SHA256 = "2bb8c05d48ba815b316879a18195d53a6472a03e297d971e916753f8e1053d30"
SIZE = 3273024349
REQUIRED = ("torch/lib/torch_cuda.dll", "torch/lib/c10_cuda.dll", "torch/__init__.py")


def gpu_name():
    """Check the first visible adapter. The actual model load remains authoritative."""
    if os.name != "nt" or os.getenv("HB_LOCAL_AI_DEVICE") == "cpu":
        return ""
    tool = Path(os.environ["SystemRoot"]) / "System32/nvidia-smi.exe"
    try:
        out = subprocess.check_output(
            [str(tool), "--query-gpu=name,driver_version,compute_cap", "--format=csv,noheader"],
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=6, stderr=subprocess.DEVNULL,
        ).decode(errors="replace")
        name, driver, capability = [s.strip() for s in out.splitlines()[0].split(",")]
        if int(driver.split(".")[0]) >= 570 and 7.0 <= float(capability) <= 12.0:
            return name
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return ""


def cache_root():
    return user_data_dir() / "accelerators"


def installed():
    path = cache_root() / NAME
    try:
        if (path / ".ready").read_text(encoding="ascii") == SHA256 and all(
            (path / file).stat().st_size > 0 for file in REQUIRED
        ):
            return path
    except (OSError, UnicodeError):
        pass
    return None


def _download(path, report):
    start = path.stat().st_size if path.exists() else 0
    if start == SIZE:
        return
    if start > SIZE:
        start = 0
    req = Request(URL, headers={"Range": f"bytes={start}-"} if start else {})
    with urlopen(req, timeout=45) as response:
        if response.status == 200:
            start = 0
        elif response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{SIZE-1}/{SIZE}":
            raise ValueError("下载范围异常")
        with path.open("ab" if start else "wb") as out:
            previous = -1
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                start += len(chunk)
                if start > SIZE:
                    raise ValueError("下载长度异常")
                out.write(chunk)
                percent = start * 100 // SIZE
                if percent != previous:
                    report(f"CUDA 下载 {percent}% · 本次可用 CPU")
                    previous = percent
    if start != SIZE:
        raise OSError("下载中断")


def prepare(report):
    root = cache_root()
    root.mkdir(parents=True, exist_ok=True)
    ready = installed()
    if ready:
        return ready
    # Windows releases the byte lock on process exit, including a crash.
    import msvcrt
    with (root / (NAME + ".lock")).open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        ready = installed()
        if ready:
            return ready
        return _install(root, report)


def _install(root, report):
    part = root / (NAME + ".part")
    additional = max(0, SIZE - (part.stat().st_size if part.exists() else 0))
    if shutil.disk_usage(root).free < additional + 7 * 1024**3:
        raise OSError("CUDA 可用空间不足")
    for attempt in range(3):
        try:
            _download(part, report)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    report("正在校验 CUDA 组件")
    with part.open("rb") as stream:
        valid = hashlib.file_digest(stream, "sha256").hexdigest() == SHA256
    if not valid:
        part.unlink(missing_ok=True)
        raise ValueError("CUDA 校验失败")
    report("正在安装 CUDA 组件")
    final = root / NAME
    for stale in root.glob(".install-" + NAME + "-*"):
        if stale.is_dir() and not stale.is_symlink() and stale.resolve().parent == root.resolve():
            shutil.rmtree(stale)
    with tempfile.TemporaryDirectory(dir=root, prefix=".install-" + NAME + "-") as tmp:
        stage = Path(tmp) / "lib"
        stage.mkdir()
        with zipfile.ZipFile(part) as archive:
            for info in archive.infolist():
                if not info.filename.startswith(("torch/", "torchgen/", "torch-2.7.1+cu128.dist-info/")):
                    continue
                if not (stage / info.filename).resolve().is_relative_to(stage.resolve()):
                    raise ValueError("CUDA 文件路径异常")
                archive.extract(info, stage)
        if not all((stage / file).stat().st_size > 0 for file in REQUIRED):
            raise ValueError("CUDA 组件不完整")
        (stage / ".ready").write_text(SHA256, encoding="ascii")
        if final.exists():
            if installed():
                return final
            final.rename(Path(tmp) / "damaged")
        stage.rename(final)
    part.unlink(missing_ok=True)
    return final
