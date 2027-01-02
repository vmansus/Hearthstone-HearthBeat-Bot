"""Host the native simulator and inference separately from the controller."""

import hashlib
import json
import logging
import os
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from src.model_service import DIGEST
from src.startup_dependencies import StartupDependencyError


class Child:
    def __init__(self, folder, cmd):
        self.lines = queue.Queue()
        self.adapter = ""
        self.tail = deque(maxlen=3)
        self.process = subprocess.Popen(
            cmd,
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=dict(
                os.environ,
                DOTNET_PROCESSOR_COUNT="2",
                DOTNET_gcServer="0",
                TORCH_FORCE_WEIGHTS_ONLY_LOAD="1",
                OMP_NUM_THREADS="2",
                MKL_NUM_THREADS="2",
            ),
        )
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def expect(self, prefix, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                raise StartupDependencyError(
                    "原生引擎已退出 " + " ".join(self.tail)[-600:]
                )
            if line.startswith("HB_ADAPTER "):
                self.adapter = line[11:][:100]
            if line.startswith(prefix):
                return line[len(prefix) :]
            self.tail.append(line)
        raise StartupDependencyError("原生引擎等待超时 " + prefix)

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=5)
        self.process.stdin.close()
        self.process.stdout.close()


def inference_server(folder, checkpoint, device):
    if device not in ("auto", "cpu", "cuda"):
        raise ValueError("unknown local AI device")
    bundled = folder / "python.exe"
    from src.cuda_runtime import installed
    overlay = folder / "cuda"
    if not (overlay / "torch/lib/torch_cuda.dll").is_file():
        overlay = installed() if device != "cpu" else None
    has_cuda = overlay is not None or (folder / "torch/lib/torch_cuda.dll").is_file()
    devices = (
        ("cuda", "cpu")
        if device == "auto" and has_cuda
        else ("cpu" if device == "auto" else device,)
    )
    for backend in devices:
        process = None
        try:
            # Keep the CPU runtime separate even when CUDA initialization fails.
            entry = ["exp/autostone_gpu_server.py"]
            if backend == "cuda":
                entry = [
                    "-c",
                    (
                        "import sys; "
                        + (f"sys.path.insert(0, {str(overlay.resolve())!r}); " if overlay else "")
                        + "import torch; "
                        "print('HB_ADAPTER', torch.cuda.get_device_name(0), flush=True); "
                        # One private inference server per sequential engine.
                        # Drain queued work (including multi-part frames) without
                        # waiting for unrelated games after every inference.
                        "import autostone_gpu_server as server; "
                        "server.COALESCE_SEC=0.0; server.main()"
                    ),
                ]
            cmd = [
                str(bundled),
                "-I",
                "-B",
                "-u",
                *entry,
                "--static-weights",
                "--device",
                backend,
                "--cpu-threads",
                "2",
                "--ckpt0",
                str(checkpoint),
            ]
            process = Child(folder, cmd)
            port = int(process.expect("READY ", 45))
            return process, port, backend
        except BaseException as exc:
            if process is not None:
                process.close()
            if (
                device != "auto"
                or backend != "cuda"
                or not isinstance(exc, (OSError, StartupDependencyError, ValueError))
            ):
                raise
            logging.getLogger(__name__).warning("CUDA 启动失败，改用 CPU 推理：%s", exc)


class NativeEngine:
    def __init__(self, root, *, profile=None, device=None):
        import atexit

        if profile is None:
            profile = os.getenv("HB_LOCAL_AI_PROFILE", "legend")
        if profile not in ("legend", "hard", "normal", "fast"):
            raise ValueError("unknown local AI profile")
        folder = Path(root).resolve() / "_internal/local_ai"
        checkpoint = folder / "weights/ema1301.pt"
        if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != DIGEST:
            raise StartupDependencyError("本地 AI 权重校验失败")
        self.lock = threading.Lock()
        self.children = []
        try:
            gpu, port, self.device = inference_server(
                folder,
                checkpoint,
                device or os.getenv("HB_LOCAL_AI_DEVICE", "auto"),
            )
            self.children.append(gpu)
            from src.decision_metrics import configure
            configure("ema1301", DIGEST, profile, self.device)
            adapter = f" · {gpu.adapter}" if self.device == "cuda" and gpu.adapter else ""
            self.device_label = f"{profile.title()} + {self.device.upper()}{adapter}"
            if os.getenv("HS_RECOMMENDATION_SOURCE") == "hearthmagician":
                # The desktop worker uses UTF-8. Build probes can use a legacy console.
                print(f"本地 AI 推理设备 · {self.device_label}", flush=True)
            else:
                logging.getLogger(__name__).info("Inference device %s", self.device_label)
            engine = folder / "engine-actions-v4/Experiment.exe"
            if not engine.is_file():
                engine = folder / "engine-actions-v3/Experiment.exe"
            if not engine.is_file():
                engine = folder / "engine-actions-v2/Experiment.exe"
            if not engine.is_file():
                engine = folder / "engine-compat/Experiment.exe"
            if not engine.is_file():
                engine = folder / "engine/Experiment.exe"
            self.worker = Child(
                folder,
                [
                    str(engine),
                    "hb",
                    f"hb_profile={profile}",
                    f"model=gpu:127.0.0.1:{port}/0",
                    "decks="
                    + str(folder / "exp/decks/ladder-3722/mix-20261228b/decks.json"),
                    "placement_rule=5",
                    "quest_keep=v2",
                    "mull_mode=policy",
                    "strict_decks=1",
                ],
            )
            self.children.append(self.worker)
            self.worker.expect("HB_READY", 45)
        except BaseException:
            self.close()
            raise
        atexit.register(self.close)

    def request(self, data):
        with self.lock:
            try:
                self.worker.process.stdin.write(
                    json.dumps(data, allow_nan=False) + "\n"
                )
                self.worker.process.stdin.flush()
                result = json.loads(self.worker.expect("HB_RESULT ", 45))
            except (OSError, StartupDependencyError, json.JSONDecodeError):
                self.close()
                raise
            if "error" in result:
                raise ValueError(result["error"] + " " + str(result.get("detail", "")))
            return result

    def close(self):
        while self.children:
            self.children.pop().close()
