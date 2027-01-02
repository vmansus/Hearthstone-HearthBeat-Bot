"""Private Bot API connection. No webhook, local server or third-party relay."""
import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import queue
import re
import secrets
import threading
import time
from datetime import datetime

from src.app_paths import user_data_dir

TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{30,100}")


_diagnostics = logging.getLogger("hearthbeat.telegram.transport")
_diagnostics.propagate = False
_log_lock = threading.Lock()
_menu_lock = threading.Lock()


def command_menu(config):
    role = config.get("role")
    if not config.get("owner") or role not in (1, 2):
        return {}
    menu = {"status":"查看当前状态、战绩和控制按钮", "stats":"查看各卡组战绩",
            "today":"查看今日战报", "logs":"查看近期事件"}
    if config.get("photo"):
        menu["photo"] = "获取绑定游戏窗口截图"
    menu.update(watch="跟踪状态 5 分钟", unwatch="停止跟踪状态")
    if role == 2:
        menu.update(source="切换决策来源（运行中局后生效）", deck="选择模式与卡组", settings="打开控制与设置", threshold="设置投降阈值",
                    schedule="设置定时时段", emotes="设置表情频率与回应延迟",
                    run="开始自动对战（需确认）", stop_after="本局后停止（需确认）",
                    stop="立即停止自动任务（需确认）")
    menu.update(help="查看全部可用指令", menu="打开新的操作面板", start="重新打开机器人首页，不启动对战")
    return menu


def trace(stage, operation, elapsed=0, depth=0, error=None):
    """Only internal labels, timing, queue depth and exception type. Never log payloads."""
    try:
        with _log_lock:
            if not _diagnostics.handlers:
                folder = user_data_dir() / "logs"
                folder.mkdir(parents=True, exist_ok=True)
                handler = RotatingFileHandler(folder / "telegram.log", maxBytes=256*1024,
                                              backupCount=2, encoding="utf8")
                handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
                _diagnostics.addHandler(handler)
                _diagnostics.setLevel(logging.INFO)
        code = error.args[0] if isinstance(error, ValueError) and error.args and type(error.args[0]) is int else 0
        _diagnostics.info("%s %s ms=%d pending=%d error=%s code=%s", stage, operation,
                          elapsed*1000, depth, type(error).__name__ if error else "-", code)
    except Exception:
        pass


def settings(data=None):
    import win32crypt
    path = user_data_dir() / "telegram.dat"
    if data is None:
        if not path.exists():
            return {}
        return json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.write_bytes(win32crypt.CryptProtectData(json.dumps(data).encode(), None, None, None, None, 1))
    tmp.replace(path)


def private_sender(message):
    user = message.get("from", {})
    chat = message.get("chat", {})
    uid = user.get("id")
    if uid and not user.get("is_bot") and chat.get("type") == "private" and chat.get("id") == uid:
        return uid


def photo(client):
    import io
    from PIL import Image
    from src.client_binding import window_for_client
    from src.capture.box_window_capture import WindowFrames, read_client_pixels
    frames = WindowFrames()
    try:
        hwnd = window_for_client(client)
        _, pixels = read_client_pixels(frames, hwnd)
        if not client.is_alive() or window_for_client(client) != hwnd:
            raise ValueError()
        image = Image.fromarray(pixels[:, :, ::-1].copy())
        image.thumbnail((1440, 1080))
        stream = io.BytesIO()
        image.save(stream, "JPEG", quality=82)
        return stream.getvalue()
    finally:
        frames.close()


class Bot(threading.Thread):
    def __init__(self, config, events):
        super().__init__(daemon=True)
        self.config = dict(config)
        self.events = events
        self.stop = threading.Event()
        self.out = queue.Queue(1)
        self.acks = queue.Queue(32)
        self.photos = queue.Queue(1)
        self.notices = queue.Queue(32)
        self.photo_busy = threading.Lock()
        self.local = threading.local()
        self.epoch = secrets.token_hex(6)
        self.panel = None
        self.username = ""
        self.cooldown = 0
        self.next_recovery = 0
        self.menu_started = False

    def sync_menu(self, clear=False):
        """Scoped to the bound private chat. Never occupy the polling lane."""
        uid = self.config.get("owner")
        if not uid:
            return
        scope = {"type":"chat", "chat_id":uid}
        with _menu_lock:
            try:
                commands = {} if clear else command_menu(self.config)
                if commands:
                    self.post("setMyCommands", scope=scope, commands=[
                        {"command":name, "description":label} for name,label in commands.items()])
                    self.post("setChatMenuButton", chat_id=uid, menu_button={"type":"commands"})
                else:
                    self.post("deleteMyCommands", scope=scope)
                    self.post("setChatMenuButton", chat_id=uid, menu_button={"type":"default"})
                trace("registered" if commands else "removed", "commands")
            finally:
                self.disconnect()

    def schedule_menu(self, clear=False):
        if self.menu_started or not self.config.get("owner"):
            return
        self.menu_started = True
        def register():
            for delay in (0, 5, 30):
                if self.stop.wait(max(delay, self.cooldown-time.monotonic())):
                    return
                try:
                    self.sync_menu(clear)
                    return
                except Exception as exc:
                    trace("failed","commands",error=exc)
            self.menu_started = False
        threading.Thread(target=register, daemon=True).start()

    def emit(self, kind, payload):
        if not self.stop.is_set():
            self.events.put(("telegram", (self, self.epoch, kind, payload, time.monotonic())))

    def post(self, method, **args):
        if self.stop.is_set():
            raise InterruptedError()
        # Retire idle sockets before a non-repeatable upload or notification.
        if time.monotonic() - getattr(self.local, "last_use", 0) > 15:
            self.disconnect()
        conn = getattr(self.local, "connection", None)
        if conn is None:
            conn = http.client.HTTPSConnection("api.telegram.org", timeout=12 if method in ("sendPhoto","getUpdates") else 6)
            self.local.connection = conn
        mime = "application/json"
        if method == "sendPhoto":
            boundary = secrets.token_hex(16)
            mime = "multipart/form-data; boundary=" + boundary
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
                    f'{args["chat_id"]}\r\n--{boundary}\r\nContent-Disposition: form-data; '
                    'name="photo"; filename="game.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
                    ).encode() + args["photo"] + f"\r\n--{boundary}--\r\n".encode()
        else:
            body = json.dumps(args).encode()
        try:
            conn.request("POST", "/bot" + self.config["token"] + "/" + method,
                         body, {"Content-Type": mime})
            packet = json.loads(conn.getresponse().read())
            self.local.last_use = time.monotonic()
        except Exception:
            self.disconnect()
            raise
        if not packet.get("ok"):
            retry = packet.get("parameters", {}).get("retry_after", 0)
            if retry:
                self.cooldown = max(self.cooldown, time.monotonic() + retry)
            if "message is not modified" in packet.get("description", ""):
                return True
            raise ValueError(packet.get("error_code"))
        return packet["result"]

    def disconnect(self):
        conn = getattr(self.local, "connection", None)
        if conn is not None:
            self.local.connection = None
            conn.close()

    def enqueue(self, kind, value):
        if self.stop.is_set():
            return False
        lane = {"photo":self.photos, "ack":self.acks, "notice":self.notices}.get(kind, self.out)
        if kind == "photo" and not self.photo_busy.acquire(blocking=False):
            return False
        if lane is self.out:
            # Only the newest keyboard is valid. Preserve explicit /status requests.
            try:
                _,_,previous,_ = lane.get_nowait()
                if previous == "new":
                    kind = "new"
            except queue.Empty:
                pass
        try:
            lane.put_nowait((self.epoch, time.monotonic(), kind, value))
        except queue.Full:
            if kind == "photo":
                self.photo_busy.release()
            raise
        return True

    def sender(self, lane):
        try:
            while not self.stop.is_set():
                try:
                    epoch,queued,kind,value = lane.get(timeout=.5)
                except queue.Empty:
                    continue
                try:
                    if epoch != self.epoch:
                        continue
                    wait = self.cooldown - time.monotonic()
                    if wait > 0 and self.stop.wait(wait):
                        return
                    started = time.monotonic()
                    if epoch != self.epoch or self.stop.is_set():
                        continue
                    if lane is self.out and not lane.empty():
                        continue
                    if kind == "ack" and started - queued > 8:
                        continue
                    trace("dispatch",kind,started-queued,lane.qsize())
                    try:
                        self.deliver(kind,value,epoch)
                    except (OSError,http.client.HTTPException):
                        # Retry only an idempotent edit, never a command or photo upload.
                        if kind != "edit" or not self.panel or not lane.empty() or epoch != self.epoch:
                            raise
                        self.deliver(kind,value,epoch)
                    trace("sent",kind,time.monotonic()-started,lane.qsize())
                except Exception as exc:
                    trace("failed",kind,time.monotonic()-queued,lane.qsize(),exc)
                    if epoch == self.epoch and not self.stop.is_set() and kind != "ack":
                        self.emit("delivery_error",kind)
                        if kind == "photo":
                            try:
                                self.enqueue("notice",("截图发送失败，请稍后重试。",False))
                            except queue.Full:
                                pass
                finally:
                    if kind == "photo":
                        self.photo_busy.release()
        finally:
            self.disconnect()

    def deliver(self, kind, value, epoch):
        if epoch != self.epoch or self.stop.is_set():
            return
        if kind == "ack":
            self.post("answerCallbackQuery", **value)
            return
        uid = self.config.get("owner")
        if not uid:
            return
        if kind == "photo":
            if not self.config.get("photo") or not self.config.get("role"):
                return
            start = time.monotonic()
            trace("capture","photo")
            data = photo(value)
            trace("captured","photo",time.monotonic()-start)
            if epoch != self.epoch or self.stop.is_set():
                return
            self.post("sendPhoto", chat_id=uid, photo=data)
            return
        if kind == "notice":
            quiet = self.config.get("quiet") and datetime.now().hour not in range(8, 23)
            text, urgent = value
            self.post("sendMessage", chat_id=uid, text=text, disable_notification=quiet and not urgent)
            return
        text, rows = value
        args = dict(chat_id=uid, text=text, reply_markup={"inline_keyboard": rows})
        if self.panel and kind == "edit":
            try:
                self.post("editMessageText", **args, message_id=self.panel)
                return
            except ValueError as exc:
                if exc.args != (400,):
                    raise
        panel = self.post("sendMessage", **args)["message_id"]
        if epoch == self.epoch:
            self.panel = panel

    def receive(self, update):
        cb = update.get("callback_query")
        msg = cb["message"] if cb and "message" in cb else update.get("message", {})
        uid = private_sender(dict(msg, **{"from": cb["from"]}) if cb else msg)
        if not uid:
            return
        if cb:
            if uid == self.config.get("owner"):
                data = cb.get("data", "")
                active = (self.panel is not None and msg.get("message_id") == self.panel
                          and data.startswith(self.epoch + "."))
                reply = {}
                if active:
                    trace("received","button")
                    self.emit("button", data.split(".", 1)[1])
                elif self.config.get("role",0) and time.monotonic() >= self.next_recovery:
                    # Recover the keyboard, never replay an old control action.
                    self.next_recovery = time.monotonic()+5
                    trace("received","expired_panel")
                    self.emit("menu",None)
                    reply["text"] = "面板已失效，正在获取新面板。原操作未执行。"
                else:
                    reply["text"] = ("当前仅接收通知，请在电脑修改权限" if self.config.get("role") == 0
                                     else "面板已失效，请发送 /status 获取新面板")
                try:
                    self.enqueue("ack", dict(callback_query_id=cb["id"], **reply))
                except queue.Full:
                    trace("dropped","ack",depth=self.acks.qsize())
            return
        if abs(time.time() - msg.get("date", 0)) > 60:
            return
        text = (msg.get("text") or "").strip()
        head, space, rest = text.partition(" ")
        cmd, at, username = head.partition("@")
        if at and (not self.username or username.lower()!=self.username.lower()):
            return
        text = cmd.lower()+space+rest
        if not self.config.get("owner") and text.startswith("/start "):
            self.emit("pair", (uid, text[7:]))
        elif uid == self.config.get("owner") and text in ("/start", "/status", "/menu"):
            trace("received","menu")
            self.emit("menu", None)
        elif uid == self.config.get("owner") and text.startswith("/") and text[1:] in command_menu(self.config):
            trace("received","command")
            self.emit("command", text[1:])
        elif uid == self.config.get("owner") and re.fullmatch(r"/(?:threshold \d{1,3}|emotes \d{1,2} \d{1,3} \d{1,2}|schedule \d\d:\d\d \d\d:\d\d)", text):
            trace("received","input")
            self.emit("input", text)

    def run(self):
        for lane in (self.out, self.photos, self.acks, self.notices):
            threading.Thread(target=self.sender,args=(lane,),daemon=True).start()
        try:
            self.poll_updates()
        finally:
            self.stop.set()
            self.disconnect()

    def poll_updates(self):
        delay = 1
        offset = -1
        while not self.stop.is_set():
            try:
                if offset < 0:
                    self.username = self.post("getMe")["username"]
                    # Flush updates queued while the app was disconnected.
                    stale = self.post("getUpdates", offset=-1, timeout=0,
                                      allowed_updates=["message", "callback_query"])
                    offset = stale[-1]["update_id"] + 1 if stale else 0
                    self.emit("online", self.username)
                    trace("online","poll")
                    # Restore only a fresh explicit status query arriving during reconnect.
                    # Never deliver offline button clicks, pairing links or control commands.
                    for update in stale:
                        msg = update.get("message",{})
                        if (msg.get("text") or "").strip() == "/status" and 0 <= time.time()-msg.get("date",0) <= 15:
                            self.receive(update)
                try:
                    batch = self.post("getUpdates", offset=offset, timeout=3, limit=20)
                except (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError):
                    # A peer can close an idle keep-alive socket between requests.
                    self.disconnect()
                    batch = self.post("getUpdates", offset=offset, timeout=3, limit=20)
                for item in batch:
                    offset = item["update_id"] + 1
                    self.receive(item)
                delay = 1
            except Exception as exc:
                self.epoch = secrets.token_hex(6)
                self.panel = None
                trace("offline","poll",error=exc)
                self.disconnect()
                offset = -1
                code = str(exc.args[0]) if isinstance(exc, ValueError) and exc.args and type(exc.args[0]) is int else ""
                self.emit("offline", {"401": "令牌无效", "409": "机器人已被占用，请检查其他实例或 webhook",
                                      "403": "私聊不可用，请检查是否屏蔽机器人"}.get(code, "连接失败，正在重试"))
                self.stop.wait(max(delay, self.cooldown - time.monotonic()))
                delay = min(60, delay * 2)
