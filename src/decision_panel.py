"""Local lab only. No client binding, Telegram or writes to the app profile."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if ROOT.parent.name == ".local-lab" and ROOT.name == "live":
    ROOT = ROOT.parent.parent
PYTHON = ROOT / ".local-lab/venv/Scripts/python.exe"
RESULTS = ROOT / ".local-lab/HearthMagician/runs/ema1301"


def spawn(*args, **kwargs):
    return subprocess.Popen(
        [str(PYTHON), str(ROOT / "local_lab.py"), *args],
        cwd=ROOT,
        env=dict(os.environ, PYTHONUTF8="1"),
        creationflags=subprocess.CREATE_NO_WINDOW,
        **kwargs,
    )


def launch():
    spawn("--panel")


def scores():
    for path in sorted(
        RESULTS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        try:
            lines = path.read_text(encoding="utf8").splitlines()
            rows = [json.loads(line) for line in lines if line.strip()]
        except (OSError, ValueError):
            continue
        external = path.stem.startswith("bridge-")
        wins = sum(
            r["Winner"] == (3 - r["Seat"] if external else r["Seat"]) for r in rows
        )
        if not rows:
            continue
        valid = sum(r["Winner"] in (1, 2) for r in rows)
        rate = f"{wins / valid:.1%}" if valid else "—"
        yield (path.stem, valid, wins, valid - wins, len(rows) - valid, rate)


def show(sample, *, preview=False):
    import tkinter as tk
    from concurrent.futures import ThreadPoolExecutor
    from tkinter import filedialog, ttk

    root = tk.Tk()
    if preview:
        root.withdraw()
    root.title("HearthBeat  ·  决策实验室")
    body = ttk.Frame(root, padding=22)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="离线决策对比", font=("Microsoft YaHei UI", 16, "bold")).pack(
        anchor="w"
    )
    ttk.Label(
        body,
        text="仅回放样例或导入的局面，不操作游戏。盒子使用样例或录制数据，模型使用本机 CPU。",
    ).pack(anchor="w", pady=(4, 16))
    row = ttk.Frame(body)
    row.pack(fill="x")
    source = tk.StringVar(value="box")
    for label, key in (
        ("盒子回放", "box"),
        ("HearthMagician · ema1301", "hearthmagician"),
    ):
        ttk.Radiobutton(row, text=label, variable=source, value=key).pack(
            side="left", padx=(0, 14)
        )
    path = tk.StringVar(value=str(sample))
    name = tk.StringVar(value="内置样例 · 火球术")

    def select():
        f = filedialog.askopenfilename(
            parent=root, filetypes=[("局面", "*.fixture *.json")]
        )
        if f:
            path.set(f)
            name.set(Path(f).name)

    ttk.Button(row, text="导入局面", command=select).pack(side="left")
    ttk.Label(body, textvariable=name).pack(anchor="w", pady=(12, 4))
    answer = tk.StringVar(value="选择数据源后点击「查看决策」。")
    ttk.Label(
        body,
        textvariable=answer,
        wraplength=610,
        justify="left",
        padding=12,
        background="#e8eff6",
        foreground="#172e45",
    ).pack(fill="x")
    pool = ThreadPoolExecutor(max_workers=1)

    def resolve(key, f):
        proc = spawn(
            "--source",
            key,
            "--input",
            f,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            out, err = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return "本次离线推理超时"
        if proc.returncode:
            return (
                "无法生成建议  "
                + err.decode("utf8", "replace").strip().splitlines()[-1]
            )
        return out.decode("utf8", "replace").strip()[:420]

    def run():
        button.state(["disabled"])
        key = source.get()
        answer.set("正在回放…")
        future = pool.submit(resolve, key, path.get())

        def poll():
            if not future.done():
                root.after(150, poll)
                return
            button.state(["!disabled"])
            answer.set(
                str(future.exception()) if future.exception() else future.result()
            )

        poll()

    button = ttk.Button(row, text="查看决策", command=run)
    button.pack(side="right", padx=(12, 0))
    ttk.Label(body, text="模拟器战绩", font=("Microsoft YaHei UI", 12, "bold")).pack(
        anchor="w", pady=(24, 6)
    )
    cols = ("实验", "有效局", "胜", "负", "平局或异常", "胜率")
    table = ttk.Treeview(body, columns=cols, show="headings", height=6)
    for i, col in enumerate(cols):
        table.heading(col, text=col)
        table.column(col, width=234 if not i else 85, anchor="w" if not i else "center")
    table.pack(fill="both", expand=True)
    ttk.Label(
        body,
        text="bridge 统计 HearthBeat 席位。chef 为主厨德，light 为轻量搜索。仅统计已结束的模拟局。",
    ).pack(anchor="w", pady=(8, 0))

    controls = ttk.Frame(body)
    controls.pack(fill="x", pady=(14, 0))
    mode = tk.StringVar(value="HearthBeat 接入对照 · 4 局")
    modes = {
        mode.get(): ("bridge", 1),
        "原生主厨德 · 20 局": ("chef", 10),
        "原生轻量搜索 · 4 局": ("light", 1),
    }
    ttk.Combobox(
        controls, textvariable=mode, state="readonly", values=list(modes), width=28
    ).pack(side="left")
    status = tk.StringVar(value="固定种子，重复运行不增加独立样本。")
    ttk.Label(controls, textvariable=status).pack(side="right")

    def start():
        test, n = modes[mode.get()]
        if source.get() != "hearthmagician":
            status.set("请先切换到 HearthMagician。")
            return
        log = ROOT / ".local-lab" / "panel-eval.log"
        with log.open("wb") as output:
            worker = spawn(
                "--source",
                "hearthmagician",
                "--evaluate",
                test,
                "--seeds",
                str(n),
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        launch_test.state(["disabled"])
        status.set("模拟中，关闭面板后本组会继续。")

        def progress():
            if worker.poll() is None:
                root.after(1500, progress)
                return
            status.set(
                "模拟完成"
                if worker.returncode == 0
                else "模拟失败，查看 .local-lab/panel-eval.log"
            )
            launch_test.state(["!disabled"])

        progress()

    launch_test = ttk.Button(controls, text="运行模拟", command=start)
    launch_test.pack(side="left", padx=8)

    def refresh():
        table.delete(*table.get_children())
        for values in scores():
            table.insert("", "end", values=values)
        root.after(5000, refresh)

    refresh()
    if preview:
        root.update_idletasks()
        root.destroy()
    else:
        root.mainloop()
    pool.shutdown(wait=False)
