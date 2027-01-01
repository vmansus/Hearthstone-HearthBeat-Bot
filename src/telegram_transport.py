"""Private Bot API connection. No webhook, local server or third-party relay."""
import http.client
import json
import queue
import re
import secrets
import threading
import time
from datetime import datetime

from src.app_paths import user_data_dir

TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{30,100}")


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
        self.out = queue.Queue(64)
        self.epoch = secrets.token_hex(6)
        self.panel = None
        self.username = ""
        self.retry = 0

    def emit(self, kind, payload):
        if not self.stop.is_set():
            self.events.put(("telegram", (self, self.epoch, kind, payload, time.monotonic())))

    def post(self, method, **args):
        if self.stop.is_set():
            raise InterruptedError()
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=12)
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
        finally:
            conn.close()
        if not packet.get("ok"):
            self.retry = packet.get("parameters", {}).get("retry_after", 0)
            if "message is not modified" in packet.get("description", ""):
                return True
            raise ValueError(packet.get("error_code"))
        return packet["result"]

    def deliver(self, kind, value):
        uid = self.config.get("owner")
        if not uid:
            return
        if kind == "photo":
            try:
                data = photo(value)
            except Exception:
                self.post("sendMessage", chat_id=uid, text="绑定窗口暂不可用，未发送截图。")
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
        self.panel = self.post("sendMessage", **args)["message_id"]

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
                    self.emit("button", data.split(".", 1)[1])
                else:
                    reply["text"] = ("当前仅接收通知，请在电脑修改权限" if self.config.get("role") == 0
                                     else "面板已失效，请发送 /status 获取新面板")
                try:
                    self.post("answerCallbackQuery", callback_query_id=cb["id"], **reply)
                except ValueError:
                    pass
            return
        if abs(time.time() - msg.get("date", 0)) > 60:
            return
        text = msg.get("text", "")
        if not self.config.get("owner") and text.startswith("/start "):
            self.emit("pair", (uid, text[7:]))
        elif uid == self.config.get("owner") and text in ("/start", "/status", "/menu"):
            self.emit("menu", None)
        elif uid == self.config.get("owner") and re.fullmatch(r"/(?:threshold \d{1,3}|emotes \d{1,2} \d{1,3} \d{1,2}|schedule \d\d:\d\d \d\d:\d\d)", text):
            self.emit("input", text)

    def run(self):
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
                for _ in range(6):
                    try:
                        kind, value = self.out.get_nowait()
                    except queue.Empty:
                        break
                    self.deliver(kind, value)
                for item in self.post("getUpdates", offset=offset, timeout=2, limit=20):
                    offset = item["update_id"] + 1
                    self.receive(item)
                delay = 1
            except Exception as exc:
                self.epoch = secrets.token_hex(6)
                self.panel = None
                self.out = queue.Queue(64)
                offset = -1
                code = str(exc.args[0]) if isinstance(exc, ValueError) and exc.args and type(exc.args[0]) is int else ""
                self.emit("offline", {"401": "令牌无效", "409": "机器人已被占用，请检查其他实例或 webhook",
                                      "403": "私聊不可用，请检查是否屏蔽机器人"}.get(code, "连接失败，正在重试"))
                self.stop.wait(max(delay, self.retry))
                delay = min(60, delay * 2)
