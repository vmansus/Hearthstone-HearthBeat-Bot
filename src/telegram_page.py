"""Local-only pairing and access controls."""
import queue
import secrets
import time
from tkinter import ttk
import tkinter as tk

from src.telegram_transport import Bot, TOKEN, settings, trace

PERMISSIONS = ("仅通知", "只读查询", "完整控制")
NOTICES = dict(task="任务启停", alert="异常提醒", recovery="恢复提醒", result="每局结算",
               rank="段位变动", level="通行证升级", streak="连续三败", update="发现新版",
               hourly="每小时简报", daily="每日战报", quiet="夜间静音 23–08 时")


class TelegramPage:
    def __init__(self, app, notebook):
        from src.desktop_design import card
        from src.telegram_control import Controller
        self.app = app
        self.controller = Controller(app)
        self.pending = None
        self.secret = ""
        self.status = tk.StringVar(value="未连接")
        try:
            self.cfg = {} if app.preview else settings()
        except Exception:
            self.cfg = {}
            self.status.set("本机凭据无法解密，请重新配置")
        cfg = self.cfg
        self.enabled = tk.BooleanVar(value=cfg.get("enabled", False))
        self.role = tk.StringVar(value=PERMISSIONS[cfg.get("role", 1)])
        self.name = tk.StringVar(value=cfg.get("name", "家用电脑"))
        self.token = tk.StringVar(value=cfg.get("token", ""))
        self.link = tk.StringVar()
        self.flags = {}
        page = ttk.Frame(notebook, padding=(24, 8))
        self.page = page
        notebook.add(page, text="远程控制")
        outer, body = card(page, "Telegram Bot", "向 @BotFather 创建个人机器人，每台电脑使用独立令牌。仅接受已绑定私聊。", padding=12)
        outer.pack(fill="x")
        def line():
            frame = ttk.Frame(body, style="Card.TFrame")
            frame.pack(fill="x", pady=4)
            return frame
        header = line()
        ttk.Checkbutton(header, text="启用 Telegram", variable=self.enabled, command=self.disable).pack(side="left")
        ttk.Entry(header, textvariable=self.name, width=14).pack(side="left", padx=8)
        ttk.Combobox(header, values=PERMISSIONS, textvariable=self.role, state="readonly", width=10).pack(side="left")
        self.flags["photo"] = tk.BooleanVar(value=cfg.get("photo", False))
        ttk.Checkbutton(header, text="允许游戏截图", variable=self.flags["photo"]).pack(side="left", padx=8)
        entry = line()
        ttk.Label(entry, text="Bot Token", style="CardMuted.TLabel").pack(side="left")
        ttk.Entry(entry, textvariable=self.token, show="*", exportselection=False).pack(side="left", padx=8, expand=True, fill="x")
        ttk.Button(entry, text="保存并测试连接", command=self.save).pack(side="right")
        actions = line()
        for label, fn in (("生成绑定链接", self.begin), ("确认绑定", self.approve), ("解除绑定", self.unbind)):
            ttk.Button(actions, text=label, command=fn).pack(side="left", padx=3)
        ttk.Entry(body, textvariable=self.link, state="readonly").pack(fill="x", pady=4)
        ttk.Label(body, textvariable=self.status, style="CardMuted.TLabel", wraplength=570).pack(anchor="w")
        outer, body = card(page, "通知偏好", "段位变动仅通知升降级，不含星数和传说名次。夜间静音不影响紧急异常。", padding=12)
        outer.pack(fill="x", pady=10)
        grid = line()
        for i, (key, label) in enumerate(NOTICES.items()):
            var = tk.BooleanVar(value=cfg.get(key, key in ("task","alert","recovery","rank","daily","update")))
            self.flags[key] = var
            ttk.Checkbutton(grid, text=label, variable=var).grid(row=i//3, column=i%3, sticky="w", padx=6, pady=2)
        if self.enabled.get():
            self.connect()

    def disable(self):
        if not self.enabled.get():
            self.cfg["enabled"] = False
            self.persist()

    def save(self, *, test=True):
        token = self.token.get().strip()
        if self.enabled.get() and not TOKEN.fullmatch(token):
            self.status.set("令牌格式无效，设置未应用")
            return
        if token != self.cfg.get("token"):
            self.cfg.pop("owner", None)
        self.cfg.update(token=token, role=PERMISSIONS.index(self.role.get()), enabled=self.enabled.get(),
                        name=self.name.get().strip()[:32] or "电脑", **{k:v.get() for k,v in self.flags.items()})
        self.persist(retest=test)

    def persist(self, *, retest=True):
        bot = self.controller.bot
        enabled = self.cfg.get("enabled")
        # Never reuse a connection across identity or authorization changes.
        same_identity = bool(enabled and bot and all(
            self.cfg.get(k) == bot.config.get(k) for k in ("token", "owner")))
        reuse = (not retest and same_identity and
                 (not self.cfg.get("owner") or all(
                     self.cfg.get(k) == bot.config.get(k) for k in ("role", "photo"))))
        if not reuse:
            self.close()
        if self.app.preview:
            return
        try:
            settings(self.cfg)
        except Exception:
            if reuse:
                self.close()
            self.status.set("无法保存本机凭据，本次连接已关闭，重启前请重试")
            return
        if reuse:
            bot.config = dict(self.cfg)
            if self.pending:
                self.status.set(f"已保存 · 待确认账号 {self.pending}，请核对后点确认绑定")
            elif self.controller.online:
                self.show_connection(bot.username, saved=True)
            else:
                self.status.set("已保存 · 等待连接")
        else:
            if bot and bot.config.get("owner") and not same_identity:
                Bot(bot.config, queue.Queue()).schedule_menu(clear=True)
            if enabled:
                self.connect()
            else:
                self.status.set("已保存 · 已关闭")

    def connect(self):
        if not TOKEN.fullmatch(self.cfg.get("token", "")):
            self.status.set("请重新填写令牌")
            return
        self.status.set("正在验证令牌…")
        bot = Bot(self.cfg, queue.Queue())
        self.controller.attach(bot)
        bot.start()
        self.app.root.after(50, self.drain, bot)

    def drain(self, bot):
        # Keep remote commands off the worker log queue. All Tk access stays on the UI thread.
        if bot is not self.controller.bot or self.app.closing:
            return
        try:
            for _ in range(16):
                try:
                    _, args = bot.events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self.event(*args)
                except Exception as exc:
                    trace("failed","desktop",error=exc)
                    self.status.set("远程操作未完成，请用 /status 重试")
        finally:
            if bot is self.controller.bot and not self.app.closing:
                self.app.root.after(50, self.drain, bot)

    def close(self):
        self.pending = None
        self.secret = ""
        self.link.set("")
        self.controller.attach(None)

    def unbind(self):
        self.cfg.pop("owner", None)
        self.role.set(PERMISSIONS[1])
        self.cfg.update(role=1, photo=False)
        self.flags["photo"].set(False)
        self.persist()

    def begin(self):
        bot = self.controller.bot
        if self.token.get().strip() != self.cfg.get("token", ""):
            self.status.set("令牌已改变，请先保存并测试连接")
            return
        if not bot or not bot.username or self.cfg.get("owner"):
            self.status.set("请先连接机器人并解除已有绑定")
            return
        self.pending = None
        self.secret = secrets.token_urlsafe(24)
        self.deadline = time.monotonic() + 300
        self.link.set(f"https://t.me/{bot.username}?start={self.secret}")
        self.status.set("复制上方链接，在 Telegram 私聊中点开始。链接 5 分钟内有效，请勿分享。")

    def approve(self):
        if not self.pending or time.monotonic() >= self.deadline:
            self.status.set("没有有效申请，请重新生成链接")
            return
        if self.token.get().strip() != self.cfg.get("token", ""):
            self.status.set("令牌已改变，请保存并测试连接后重新配对")
            return
        self.cfg.update(owner=self.pending, role=PERMISSIONS.index(self.role.get()),
                        photo=self.flags["photo"].get())
        self.persist()

    def show_connection(self, username, *, saved=False):
        owner = self.cfg.get("owner")
        hint = "等待绑定"
        if owner:
            mode = "私聊点「菜单」或发送 /status" if self.controller.role else "已关闭控制与查询"
            hint = f"已绑定 {owner} · {PERMISSIONS[self.controller.role]} · {mode}"
        prefix = "已保存 · " if saved else ""
        self.status.set(f"{prefix}已连接 @{username} · {hint}")

    def event(self, bot, epoch, kind, value, sent):
        if bot is not self.controller.bot or epoch != bot.epoch:
            return
        elapsed = time.monotonic() - sent
        if elapsed > 10 and kind not in ("online","offline","menu"):
            trace("expired",kind,elapsed)
            return
        trace("desktop",kind,elapsed,bot.events.qsize())
        if kind == "online":
            bot.schedule_menu()
            self.show_connection(value)
            self.controller.connected()
        elif kind == "delivery_error":
            label = {"photo":"截图", "notice":"通知"}.get(value,"面板")
            if value in ("new","edit"):
                self.controller.panel_failed = True
            self.status.set(f"{label}发送失败，接收仍在运行。请发送 /status 重试，详情见 logs/telegram.log")
        elif kind == "offline":
            self.status.set(value)
            self.controller.online = False
            self.controller.keys.clear()
        elif kind == "pair":
            uid, secret = value
            if self.secret and time.monotonic() < self.deadline and secrets.compare_digest(secret.encode(), self.secret.encode()):
                self.secret = ""
                self.link.set("")
                self.pending = uid
                self.status.set(f"请核对申请人的 Telegram 数字 ID {uid}，确认绑定将同时保存所选权限和截图授权。")
        else:
            self.controller.handle(kind, value)
