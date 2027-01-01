"""Stage a standalone Windows CPU policy for the local experiment, from pinned inputs."""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_SHA = "ca867a5a6c9a1360072ed18a6ecc2640512b0b5570cde7432cdb9fe0dcd30376"
REV = "f3bb11d8887804ed30da43cd916811cb3b21f1dc"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    out = args.dest.resolve()
    source = ROOT / ".local-lab/HearthMagician"
    weights = source / "weights/ema1301.pt"
    if (
        sys.platform != "win32"
        or sys.version_info[:2] != (3, 12)
        or sys.prefix == sys.base_prefix
    ):
        raise SystemExit("Use the isolated Windows Python 3.12 CPU environment.")
    import subprocess

    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source, text=True
        ).strip()
        != REV
    ):
        raise SystemExit("Unexpected upstream revision")
    if hashlib.sha256(weights.read_bytes()).hexdigest() != MODEL_SHA:
        raise SystemExit("Unexpected checkpoint")
    out.mkdir(parents=True, exist_ok=False)
    base = Path(sys.base_prefix)
    packages = Path(sys.prefix) / "Lib/site-packages"
    skip = shutil.ignore_patterns(
        "__pycache__",
        "*.pyc",
        "*.pyo",
        "*.pdb",
        "site-packages",
        "test",
        "tests",
        "idlelib",
        "venv",
        "ensurepip",
        "tkinter",
        "turtledemo",
        "*.lib",
        "*.h",
        "*.hpp",
    )
    for name in (
        "python.exe",
        "python312.dll",
        "python3.dll",
        "LICENSE.txt",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    ):
        shutil.copy2(base / name, out / name)
    for name in ("Lib", "DLLs"):
        shutil.copytree(base / name, out / name, ignore=skip)
    for name in (
        "numpy",
        "numpy.libs",
        "torch",
        "torchgen",
        "filelock",
        "sympy",
        "mpmath",
        "networkx",
        "jinja2",
        "markupsafe",
        "fsspec",
    ):
        shutil.copytree(packages / name, out / name, ignore=skip)
        for metadata in packages.glob(name + "-*.dist-info"):
            shutil.copytree(
                metadata,
                out / metadata.name,
                ignore=shutil.ignore_patterns("RECORD", "direct_url.json", "DELVEWHEEL"),
            )
    # NumPy wheel diagnostics record build-only include paths and the wheel
    # builder's Python path. These do not describe the installed runtime.
    import re
    cfg = out / "numpy/__config__.py"
    clean = re.sub(r'r"[A-Za-z]:[\\/]+Users[\\/]+runneradmin[\\/]+[^"\n]*"',
                   '"<wheel build path>"', cfg.read_text(encoding="utf8"), flags=re.I)
    cfg.write_text(clean, encoding="utf8")
    shutil.copy2(packages / "typing_extensions.py", out)
    for d in packages.glob("typing_extensions-*.dist-info"):
        shutil.copytree(d, out / d.name)
    (out / "python312._pth").write_text(".\nLib\nDLLs\nexp\n", encoding="ascii")
    (out / "weights").mkdir()
    shutil.copy2(weights, out / "weights")
    (out / "exp").mkdir()
    for name in (
        "train_autostone",
        "eval_autostone",
        "effect_encoder",
        "hand_candidates",
    ):
        rel = "exp/" + name + ".py"
        (out / rel).write_bytes(
            subprocess.check_output(["git", "show", REV + ":" + rel], cwd=source)
        )
    shutil.copy2(source / "LICENSE", out / "HearthMagician-LICENSE")
    (out / "NOTICE.txt").write_text(
        "HearthMagician\nhttps://github.com/RitianLuo/HearthMagician/tree/"
        + REV
        + "\nAGPL-3.0, local stdio adapter added to simulator. See tools/NativeDecision.cs and tools/stage_native_engine.py.\nema1301.pt from ladder-37.2.2\n",
        encoding="utf8",
    )
    shutil.copy2(ROOT / "src/model_service.py", out)
    test = subprocess.run(
        [str(out / "python.exe"), "-I", "-B", "model_service.py"],
        cwd=out,
        check=False,
        input=b"",
        capture_output=True,
        timeout=60,
    )
    if test.returncode or test.stdout.strip() != b"ready":
        raise SystemExit(test.stderr.decode(errors="replace")[-1500:])
    from stage_native_engine import build

    build(out)
    records = {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.suffix.lower() not in (".pdb", ".pyc", ".pyo")
    }
    (out / "manifest.json").write_text(
        json.dumps(records, sort_keys=True), encoding="utf8"
    )
    print(len(records), "files verified")


if __name__ == "__main__":
    main()
