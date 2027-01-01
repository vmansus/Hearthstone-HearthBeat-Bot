"""Prepare a clean, verified CPU inference bundle for the Windows release."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

from prepare_local_ai import MODEL_SHA, REV, ROOT


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main(target):
    lab = ROOT / ".local-lab"
    lab.mkdir(exist_ok=True)
    source = lab / "HearthMagician"
    if source.exists():
        raise SystemExit("Expected a fresh checkout. Will not overwrite local AI sources.")
    upstream = "https://github.com/RitianLuo/HearthMagician"
    run("git", "init", source)
    run("git", "-C", source, "fetch", "--depth=1", upstream + ".git", REV)
    run("git", "-C", source, "-c", "core.autocrlf=false", "checkout", "--detach", REV)
    model = source / "weights/ema1301.pt"
    model.parent.mkdir(exist_ok=True)
    with urlopen(upstream + "/releases/download/ladder-37.2.2/ema1301.pt", timeout=120) as response:
        content = response.read(89927955)
    if hashlib.sha256(content).hexdigest() != MODEL_SHA:
        raise SystemExit("Rejected unverified ema1301 checkpoint")
    model.write_bytes(content)
    with tempfile.TemporaryDirectory() as folder:
        run(sys.executable, "-m", "venv", folder)
        python = Path(folder) / "Scripts/python.exe"
        pip = (python, "-m", "pip", "install", "--only-binary=:all:")
        run(*pip, "numpy==2.6.0", "filelock==4.7.0", "fsspec==2026.9.0",
            "jinja2==3.1.6", "markupsafe==3.0.4", "mpmath==1.3.0", "networkx==3.7",
            "sympy==1.14.0", "typing-extensions==4.16.0", "setuptools==84.2.1")
        run(*pip, "--no-deps", "--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.16.0+cpu")
        run(python, "-m", "pip", "check")
        run(python, "tools/prepare_local_ai.py", target)
    sys.path.insert(0, str(ROOT))
    from src.native_service import NativeEngine
    engine = NativeEngine(target.parent.parent, device="cpu")
    engine.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
