import os
from pathlib import Path
import queue
import tempfile
import time
import threading
import unittest
from unittest.mock import Mock, patch

from src.telegram_transport import Bot, settings


def message(uid, text="/status", chat="private"):
    return {"from":{"id":uid}, "chat":{"id":uid,"type":chat}, "date":int(time.time()), "text":text}


class TransportTests(unittest.TestCase):
    def setUp(self):
        logger = patch("src.telegram_transport.trace")
        logger.start()
        self.addCleanup(logger.stop)

    def test_private_command_registration(self):
        bot = Bot({"owner":11,"role":1}, queue.Queue())
        bot.post = Mock(return_value=True)
        bot.sync_menu()
        calls=bot.post.call_args_list
        self.assertEqual(calls[0].args,("setMyCommands",))
        self.assertEqual(calls[0].kwargs["scope"],{"type":"chat","chat_id":11})
        names={c["command"] for c in calls[0].kwargs["commands"]}
        self.assertIn("logs",names)
        self.assertTrue(names.isdisjoint({"photo","stop","settings","run"}))
        bot.post.assert_called_with("setChatMenuButton",chat_id=11,menu_button={"type":"commands"})
        bot.config.update(role=0)
        bot.sync_menu()
        bot.post.assert_any_call("deleteMyCommands",scope={"type":"chat","chat_id":11})

    def test_command_routing(self):
        bot=Bot({"owner":11,"role":1},queue.Queue())
        bot.username="demo"
        for cmd in ("/photo","/run","/settings","/stats@other"):
            bot.receive({"message":message(11,cmd)})
        self.assertTrue(bot.events.empty())
        bot.receive({"message":message(11,"/stats@demo")})
        self.assertEqual(bot.events.get_nowait()[1][2:4],("command","stats"))
        bot.config.update(role=2)
        bot.receive({"message":message(11,"/threshold@demo 15")})
        self.assertEqual(bot.events.get_nowait()[1][2:4],("input","/threshold 15"))

    def test_only_owner_private(self):
        q = queue.Queue()
        bot = Bot({"owner":11},q)
        for msg in [message(12), message(11,chat="group"), dict(message(11),date=1)]:
            bot.receive({"message":msg})
        self.assertTrue(q.empty())
        bot.receive({"message":message(11)})
        self.assertEqual(q.get_nowait()[1][2],"menu")

    def test_old_panel_and_epoch_rejected(self):
        bot = Bot({"owner":11},queue.Queue())
        bot.panel = 42
        bot.post = Mock()
        cb = dict(id="x", message=dict(message(11),message_id=42), data="old.key")
        cb["from"] = {"id":11}
        bot.receive({"callback_query":cb})
        cb["data"] = bot.epoch+".key"
        cb["message"]["message_id"] = 43
        bot.receive({"callback_query":cb})
        self.assertTrue(bot.events.empty())
        self.assertIn("/status",bot.acks.get_nowait()[3]["text"])
        cb["message"]["message_id"] = 42
        bot.receive({"callback_query":cb})
        self.assertEqual(bot.events.get_nowait()[1][3],"key")

    def test_blocked_poll_upload_and_ack_do_not_delay_panel(self):
        bot = Bot({"owner":11,"role":2,"photo":True},queue.Queue())
        release = threading.Event()
        blocked = {k:threading.Event() for k in ("getUpdates","sendPhoto","answerCallbackQuery")}
        edited = threading.Event()
        def api(method, **kw):
            if method == "getMe":
                return {"username":"demo"}
            if method=="getUpdates" and kw["offset"]==-1:
                return []
            if method in blocked:
                blocked[method].set()
                release.wait(5)
                return []
            if method=="editMessageText":
                edited.set()
                return True
            raise AssertionError(method)
        bot.post = api
        bot.panel = 9
        with patch("src.telegram_transport.photo",return_value=b"test"):
            bot.start()
            try:
                self.assertTrue(blocked["getUpdates"].wait(2))
                bot.enqueue("ack", {"callback_query_id":"cb"})
                self.assertTrue(bot.enqueue("photo",object()))
                self.assertTrue(blocked["sendPhoto"].wait(2))
                self.assertTrue(blocked["answerCallbackQuery"].wait(2))
                self.assertFalse(bot.enqueue("photo",object()))
                bot.enqueue("edit",("test",[]))
                self.assertTrue(edited.wait(1))
            finally:
                bot.stop.set()
                release.set()
                bot.join(2)

    def test_photo_timeout_does_not_invalidate_panel(self):
        bot = Bot({"owner":11,"role":2,"photo":True},queue.Queue())
        epoch = bot.epoch
        bot.panel = 42
        bot.enqueue("photo",object())
        with patch("src.telegram_transport.photo",side_effect=TimeoutError):
            thread=threading.Thread(target=bot.sender,args=(bot.photos,),daemon=True)
            thread.start()
            try:
                self.assertEqual(bot.events.get(timeout=2)[1][2],"delivery_error")
                self.assertEqual(bot.notices.get(timeout=2)[2],"notice")
            finally:
                bot.stop.set()
                thread.join(2)
        self.assertFalse(bot.photo_busy.locked())
        self.assertEqual(bot.epoch,epoch)
        self.assertEqual(bot.panel,42)

    def test_latest_panel_wins(self):
        bot = Bot({"owner":11},queue.Queue())
        bot.enqueue("new",("first",[]))
        for i in range(100):
            bot.enqueue("edit",(str(i),[]))
        self.assertEqual(bot.out.qsize(),1)
        self.assertEqual(bot.out.get_nowait()[2:],("new",("99",[])))

    def test_reconnect_keeps_only_fresh_status_request(self):
        bot = Bot({"owner":11,"role":2},queue.Queue())
        def api(method, **kw):
            if method == "getMe":
                return {"username":"demo"}
            if kw["offset"] == -1:
                return [{"update_id":7,"message":message(11,"/status")}]
            bot.stop.set()
            return []
        bot.post = api
        bot.run()
        self.assertEqual(bot.events.get_nowait()[1][2],"online")
        self.assertEqual(bot.events.get_nowait()[1][2],"menu")

    def test_expired_panel_click_only_requests_menu(self):
        bot = Bot({"owner":11,"role":2},queue.Queue())
        cb = dict(id="x",message=dict(message(11),message_id=43),data="old.execute")
        cb["from"] = {"id":11}
        bot.receive({"callback_query":cb})
        bot.receive({"callback_query":cb})
        self.assertEqual(bot.events.get_nowait()[1][2],"menu")
        self.assertTrue(bot.events.empty())

    def test_flush_backlog(self):
        bot = Bot({"owner":11},queue.Queue())
        def api(method, **kw):
            if method == "getMe":
                return {"username":"demo"}
            if kw["offset"] == -1:
                return [{"update_id":7, "message":message(11,"/threshold 10")}]
            bot.stop.set()
            return []
        bot.post = Mock(side_effect=api)
        bot.run()
        self.assertEqual(bot.post.call_args.kwargs["offset"],8)
        self.assertEqual(bot.events.qsize(),1)

    @unittest.skipUnless(os.name=="nt","DPAPI")
    def test_local_credentials(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,EMBERARK_DATA_DIR=d):
            settings({"token":"private-example"})
            self.assertNotIn(b"private-example", (Path(d)/"telegram.dat").read_bytes())
            self.assertEqual(settings()["token"],"private-example")


@unittest.skipUnless(os.name=="nt","Windows desktop")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        import desktop_app
        for target in ("src.telegram_transport.trace", "src.telegram_control.trace", "src.telegram_page.trace"):
            logger = patch(target)
            logger.start()
            self.addCleanup(logger.stop)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        env = patch.dict(os.environ,EMBERARK_DATA_DIR=d.name)
        env.start()
        self.addCleanup(env.stop)
        self.app = desktop_app.DesktopApp(preview=True)
        self.addCleanup(self.app.root.destroy)
        self.c = self.app.telegram.controller
        self.bot = Bot(dict(name="test",role=2,owner=11,alert=True,recovery=True),queue.Queue())
        self.c.attach(self.bot)
        self.c.connected()
        self.c.handle("menu", None)

    def key(self, action):
        return next(k for k,v in self.c.keys.items() if v[0]==action)

    def test_source_command_requires_confirmation_and_full_control(self):
        self.app.recommendation_source.set("本地 AI")
        self.c.saved = self.c.preferences()
        with patch("src.source_switch.request_switch", return_value="ok") as change:
            self.c.handle("command","source")
            self.assertEqual(self.c.page,"source")
            key=next(k for k,v in self.c.keys.items() if v[1]=={"推荐来源":"盒子通讯直读"})
            self.c.handle("button",key)
            change.assert_not_called()
            token=self.key("execute")
            self.c.handle("button",token)
            self.c.handle("button",token)
            change.assert_called_once_with(self.app,"盒子通讯直读")
        from src.telegram_transport import command_menu
        self.assertNotIn("source",command_menu(dict(self.bot.config,role=1)))

    def test_every_menu_item_opens_without_executing(self):
        from src.telegram_transport import command_menu
        self.bot.config.update(photo=True)
        self.app._start = Mock()
        self.app._stop_now = Mock()
        self.app._save = Mock()
        for name in command_menu(self.bot.config):
            with self.subTest(name=name):
                self.bot.receive({"message":message(11,"/"+name)})
                self.app.telegram.event(*self.bot.events.get_nowait()[1])
                _,_,kind,(body,rows)=self.bot.out.get_nowait()
                self.assertEqual(kind,"new")
                self.assertTrue(body and rows)
                if name=="run":
                    self.assertIn("确认操作",body)
        self.app._start.assert_not_called()
        self.app._stop_now.assert_not_called()
        self.app._save.assert_not_called()

    def test_once_only(self):
        self.app._start = Mock()
        self.c.handle("button",self.key("confirm"))
        key = self.key("execute")
        self.c.handle("button",key)
        self.c.handle("button",key)
        self.app._start.assert_called_once_with(remote=True)

    def test_changed_game(self):
        self.app._start = Mock()
        self.c.confirm("开始自动对战")
        key = self.key("execute")
        self.c.game = 2
        self.c.handle("button",key)
        self.app._start.assert_not_called()

    def test_expired(self):
        self.app._start = Mock()
        self.c.confirm("开始自动对战")
        key = self.key("execute")
        with patch("src.telegram_control.time.monotonic",return_value=time.monotonic()+31):
            self.c.handle("button",key)
        self.app._start.assert_not_called()

    def test_settings_and_permission(self):
        self.c.display("settings")
        self.c.handle("input","/threshold 8")
        key = self.key("execute")
        self.bot.config["role"] = 1
        self.app._save = Mock()
        self.c.handle("button",key)
        self.app._save.assert_not_called()
        self.c.display("home")
        self.assertNotIn("confirm",[v[0] for v in self.c.keys.values()])
        self.assertNotIn("photo",[v[0] for v in self.c.keys.values()])

    def test_reject_invalid_time_and_rollback(self):
        self.c.handle("input","/schedule 25:00 08:00")
        self.assertEqual(self.c.page,"settings")
        self.app._save = Mock(return_value=False)
        old = self.app.threshold.get()
        self.c.handle("input","/threshold 0")
        self.c.handle("button",self.key("execute"))
        self.assertEqual(self.app.threshold.get(),old)

    def test_incident_once_and_recovery(self):
        self.c.send = Mock()
        for _ in range(3):
            self.c.observe("@event:mulligan")
            self.c.changed -= 14
            self.c.next_tick = 0
            self.c.tick()
        self.c.observe("@event:mulligan_done")
        self.c.observe("@event:mulligan_done")
        notices = [c for c in self.c.send.call_args_list if c.args[0]=="notice"]
        self.assertEqual(len(notices),2)

    def test_status_and_result(self):
        self.c.observe("@hb:1:7:me:63:flow")
        self.assertIn("63%",self.c.ai)
        self.c.observe("@hb:1:7:other::")
        self.assertFalse(self.c.problem)
        self.c.observe("@event:result:win")
        self.assertEqual(self.c.counts,[1,0,0])

    def test_unsaved_desktop_changes(self):
        self.app.deck_name.set("changed")
        self.app._save = Mock()
        self.assertIn("未保存", self.c.execute({"投降阈值":"4"}))
        self.app._save.assert_not_called()

    def test_internal_signal_bypasses_minimum_and_session_log(self):
        import io
        import threading
        from src.runtime_logging import StreamRelay
        pipe, disk = io.StringIO(), io.StringIO()
        relay = StreamRelay(pipe, disk, threading.RLock())
        relay.filter.minimum = "ERROR"
        relay.panel_signal("@event:mulligan")
        self.assertEqual(pipe.getvalue().strip(), "@event:mulligan")
        self.assertFalse(disk.getvalue())

    def test_pairing_link_single_use(self):
        page = self.app.telegram
        self.bot.config.pop("owner")
        self.bot.username = "demo"
        page.begin()
        secret = page.secret
        page.event(self.bot,self.bot.epoch,"pair",(4,secret),time.monotonic())
        page.event(self.bot,self.bot.epoch,"pair",(7,secret),time.monotonic())
        self.assertEqual(page.pending,4)
        self.assertFalse(page.cfg.get("owner"))
        page.approve()
        self.assertEqual(page.cfg.get("owner"),4)

    def test_no_periodic_card_without_explicit_watch(self):
        self.app.process = Mock()
        self.c.send = Mock()
        self.c.observe("@hb:1:7:me:54:")
        self.c.refresh = 0
        self.c.tick()
        self.c.observe("@hb:1:8:other:30:")
        self.c.next_tick = 0
        self.c.tick()
        self.c.send.assert_not_called()
        self.c.handle("button", self.key("view"))
        self.assertIn("回合 8", self.c.send.call_args.args[1][0])

    def test_watch_interval_and_expiry(self):
        self.c.send = Mock()
        now = time.monotonic()
        with patch("src.telegram_control.time.monotonic",return_value=now) as clock:
            self.c.handle("button",self.key("watch"))
            for delta, count in [(10,1),(15,2),(29,2),(30,3),(300,4),(315,4)]:
                clock.return_value = now + delta
                self.c.tick()
                self.assertEqual(self.c.send.call_count,count)
        self.assertFalse(self.c.watch)
        self.assertIn("手动刷新",self.c.send.call_args.args[1][0])

    def test_reconnect_silent_and_manual_stop(self):
        self.c.handle("button",self.key("watch"))
        self.c.handle("button",self.key("watch"))
        self.assertFalse(self.c.watch)
        self.c.handle("button",self.key("watch"))
        self.c.send = Mock()
        self.c.connected()
        self.assertFalse(self.c.watch)
        self.c.send.assert_not_called()

    def test_task_changes_keep_manual_refresh_available(self):
        key = self.key("view")
        self.c.observe("自动对战已启动")
        self.c.observe("自动对战进程已退出（代码 0）。")
        self.c.send = Mock()
        self.c.handle("button",key)
        self.c.send.assert_called_once()

    def test_rebind_persists_selected_role_and_revokes_previous_owner(self):
        from src.telegram_page import PERMISSIONS
        page = self.app.telegram
        page.cfg.update(owner=11,role=2,photo=True)
        page.save()
        page.unbind()
        self.assertEqual(page.cfg["role"],1)
        self.assertFalse(page.flags["photo"].get())
        page.pending = 12
        page.deadline = time.monotonic() + 60
        page.role.set(PERMISSIONS[2])
        page.approve()
        self.assertEqual(page.cfg["role"],2)
        self.assertFalse(page.cfg["photo"])
        bot = Bot(page.cfg,queue.Queue())
        self.c.attach(bot)
        self.c.connected()
        bot.receive({"message":message(11)})
        self.assertTrue(bot.events.empty())
        bot.receive({"message":message(12)})
        page.event(*bot.events.get_nowait()[1])
        _,_,_,(body,rows) = bot.out.get_nowait()
        self.assertIn("完整控制",body)
        self.assertIn("控制与设置",str(rows))
        self.assertNotIn("游戏截图",str(rows))

    def test_rebind_keeps_readonly_unless_explicitly_changed(self):
        page = self.app.telegram
        page.save()
        page.unbind()
        page.pending = 12
        page.deadline = time.monotonic() + 60
        page.approve()
        bot = Bot(page.cfg,queue.Queue())
        self.c.attach(bot)
        self.c.connected()
        self.c.handle("menu",None)
        _,_,_,(body,rows) = bot.out.get_nowait()
        self.assertIn("只读查询",body)
        self.assertNotIn("控制与设置",str(rows))

    def test_cannot_approve_request_for_changed_bot(self):
        page = self.app.telegram
        page.pending = 12
        page.deadline = time.monotonic() + 60
        page.token.set("changed")
        page.approve()
        self.assertFalse(page.cfg.get("owner"))

    def test_header_save_applies_remote_role_without_saving_game_edits(self):
        page = self.app.telegram
        self.app.notebook.select(page.page)
        self.app._save = Mock()
        self.app.preview = False
        self.bot.config.update(role=1,token="123456:"+"x"*35)
        page.cfg.update(self.bot.config)
        page.enabled.set(True)
        page.token.set(self.bot.config["token"])
        page.role.set("完整控制")
        page.flags["photo"].set(True)
        with patch("src.telegram_page.settings") as persist, patch.object(Bot,"start"):
            self.app.save_button.invoke()
        self.assertEqual(2,persist.call_args.args[0]["role"])
        self.assertTrue(self.c.bot.config["photo"])
        self.assertEqual(11,self.c.bot.config["owner"])
        self.assertEqual(2,self.c.role)
        self.app._save.assert_not_called()
        self.app.notebook.select(1)
        self.app.save_button.invoke()
        self.app._save.assert_called_once_with()

    def test_header_notification_save_keeps_panel_and_pairing(self):
        page = self.app.telegram
        self.app.notebook.select(page.page)
        self.app.preview = False
        self.bot.config.update(token="123456:"+"y"*35,photo=False)
        page.cfg.update(self.bot.config)
        page.enabled.set(True)
        page.token.set(self.bot.config["token"])
        page.role.set("完整控制")
        page.flags["daily"].set(False)
        key = self.key("view")
        with patch("src.telegram_page.settings"), patch.object(Bot,"start") as start:
            self.app.save_button.invoke()
            self.assertIn(key,self.c.keys)
            self.assertFalse(self.bot.config["daily"])
            self.bot.config.pop("owner")
            page.cfg.pop("owner")
            page.pending = 42
            page.role.set("只读查询")
            self.app.save_button.invoke()
            self.assertEqual(page.pending,42)
            start.assert_not_called()
            page.save()
            start.assert_called_once()

    def test_invalid_token_does_not_save_from_header(self):
        page = self.app.telegram
        self.app.notebook.select(page.page)
        self.app.preview = False
        page.enabled.set(True)
        page.token.set("bad")
        with patch("src.telegram_page.settings") as persist:
            self.app.save_button.invoke()
        persist.assert_not_called()
        self.assertIn("令牌格式无效",page.status.get())

    def test_photo_clicked_while_events_update_in_flight(self):
        self.app.process = Mock()
        self.app.bound_client = Mock()
        self.bot.config["photo"] = True
        self.c.display("home")
        photo = self.key("photo")
        logs = next(k for k,v in self.c.keys.items() if v[1]=="logs")
        old_control = self.key("confirm")
        self.c.handle("button",logs)
        self.c.handle("button",old_control)
        self.assertEqual(self.c.page,"logs")
        self.c.handle("button",photo)
        self.assertEqual(self.bot.photos.qsize(),1)
        self.assertEqual(self.c.page,"home")

    def test_status_drains_independently_of_worker_poll(self):
        page = self.app.telegram
        self.bot.username = "demo"
        self.bot.receive({"message":message(11," /status@demo ")})
        with patch.object(self.app.root,"after") as after:
            page.drain(self.bot)
            after.assert_called_once()
        self.assertEqual(self.bot.out.get_nowait()[2],"new")
        self.assertTrue(self.bot.events.empty())
