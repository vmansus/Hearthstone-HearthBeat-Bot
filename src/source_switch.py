"""Request a decision provider change without replacing a live match."""
import threading

from src.decision_sources import LOCAL, SOURCES, preflight


def prepare_source(source, root, cancelled):
    if source in ("component", "ocr"):
        from src.box_startup import ensure_box
        ensure_box(cancelled)
    preflight(source, root)


def request_switch(app, label):
    source = SOURCES.get(label)
    if source is None or app.launch_pending or app.closing or app.updates.armed:
        return "正在启动、退出或更新，暂不能切换"
    if getattr(app, "_source_change", None):
        return "已有切换请求，未重复提交"
    if source == LOCAL:
        from src.queue_mode import QUEUE_MODE_LABELS
        if app.queue_mode.get() == QUEUE_MODE_LABELS["wild_ranked"]:
            return "本地 AI 仅支持标准模式"
    worker = app.process
    if worker is not None:
        if not app.automation_requested or app.stop_for_schedule or worker.poll() is not None:
            return "当前任务正在停止，未切换"
        if source == app.active_source:
            return "当前已使用" + label
    app._source_change = (worker, label, app.recommendation_source.get())
    if worker is None:
        begin_change(app)
        return "正在检查" + label + "，就绪后保存，不自动开局"
    app._send_control("stop_after_game")
    app.status.set("本局后切换至" + label)
    return app.status.get()


def begin_change(app):
    from src.card_catalog import data_root
    worker, label, previous = app._source_change
    app._source_change = None
    app.launch_pending = True
    app.launch_generation += 1
    generation = app.launch_generation
    app.status.set("正在准备" + label)
    app._set_buttons(True)

    def prepare():
        problem = ""
        try:
            prepare_source(SOURCES[label], data_root(),
                           lambda: app.closing or generation != app.launch_generation)
        except Exception as exc:
            problem = str(exc)
        app.events.put(("source_ready", (generation, worker is not None, label, previous, problem)))

    threading.Thread(target=prepare, name="decision-source", daemon=True).start()


def after_exit(app, worker, code):
    change = getattr(app, "_source_change", None)
    if not change or change[0] is not worker:
        return
    if (code != 0 or not app.automation_requested or app.stop_for_schedule
            or app.closing or app.updates.armed):
        app._source_change = None
        app._append("任务停止、异常退出或正在更新，已取消来源切换")
        return
    begin_change(app)


def finish_change(app, result):
    generation, resume, label, previous, problem = result
    if generation != app.launch_generation or not app.launch_pending:
        return
    app.launch_pending = False
    app._set_buttons(False)
    if app.closing or app.stop_for_schedule or app.updates.armed or app.process is not None:
        return
    if resume and (not app.automation_requested or not app.bound_client or not app.bound_client.is_alive()):
        app.status.set("原客户端已退出或任务已停止，取消切换")
        return
    if app.recommendation_source.get() != previous:
        problem = "准备期间配置已更改"
    if not problem:
        app.recommendation_source.set(label)
        try:
            if not app._save(remote=True):
                problem = "无法保存配置"
        except OSError as exc:
            problem = str(exc)
        if problem:
            app.recommendation_source.set(previous)
    if problem:
        app._append("未切换推荐来源，保留原配置：" + problem)
        app.status.set("未切换：" + problem)
    else:
        app._append("推荐来源已切换至" + label)
        app.status.set("已就绪 · " + label)
    if resume:
        app.start_source = app.active_source if problem else SOURCES[label]
        app._remote_start = True
        app._start_worker(app.bound_client)
