"""Telegram commands are dispatched on the desktop thread, never in the worker."""
from collections import deque
from datetime import datetime
from pathlib import Path
import queue
import secrets
import time

from src.daily_schedule import DailyWindow
from src.telegram_transport import command_menu, trace
from src.queue_mode import QUEUE_MODE_LABELS


class Controller:
    def __init__(self, app):
        self.app = app
        self.bot = None
        self.online = False
        self.history = deque(maxlen=15)
        self.keys = {}
        self.previous_reads = {}
        self.panel_failed = False
        self.counts = [0, 0, 0]
        self.losses = 0
        self.game = None
        self.turn = ""
        self.ai = ""
        self.problem = ""
        self.changed = 0
        self.sent = False
        self.watch = self.refresh = 0
        self.last = {}
        self.started = time.monotonic()
        self.page = "home"
        self.period = datetime.now().strftime("%Y-%m-%d %H")
        self.plan = ""
        self.match_id = 0
        self.next_tick = 0
        self.saved = None

    def attach(self, bot):
        if self.bot:
            self.bot.stop.set()
        self.bot = bot
        self.online = False
        self.keys.clear()
        self.previous_reads.clear()
        self.watch = 0
        self.problem = self.turn = self.ai = ""
        self.sent = False
        self.last.clear()
        self.app._send_control("telegram:on" if bot and bot.config.get("owner") else "telegram:off")

    def connected(self):
        self.online = True
        self.keys.clear()
        self.previous_reads.clear()
        # Reconnection must not start a new status subscription.
        self.watch = 0

    @property
    def role(self):
        return self.bot.config["role"]

    def send(self, kind, data):
        if self.online and self.bot.config.get("owner"):
            try:
                return self.bot.enqueue(kind, data)
            except queue.Full:
                self.app.telegram.status.set("消息队列已满，请检查连接")

    def notice(self, key, text):
        self.history.append(time.strftime("%H:%M ") + text.splitlines()[0][:90])
        if self.bot and self.bot.config.get(key):
            self.send("notice", (self.bot.config["name"] + " · " + text, key == "alert"))

    def incident(self, value):
        if value == self.problem:
            return
        if self.sent and not value:
            self.notice("recovery", self.problem + " · 等待状态已解除")
        self.problem = value
        self.changed = time.monotonic()
        self.sent = False

    def observe(self, line):
        if not self.bot:
            return
        if line.startswith("@hb:"):
            _, game, turn, side, rate, state = line.split(":")
            if self.game != game:
                self.game = game
                self.ai = ""
            self.turn = "结算中" if side == "end" else f"回合 {int(turn)} · " + ("我方" if side == "me" else "对手")
            if rate.isdecimal():
                self.ai = "最近 AI 胜率 " + rate + "%"
            self.incident({"flow":"推荐数据等待", "retry":"出牌持续重试"}.get(state, ""))
        elif line == "@event:mulligan":
            self.incident("换牌未确认")
        elif line == "@event:mulligan_done":
            self.turn = "换牌已提交"
            self.incident("")
        elif line == "@event:settlement":
            self.incident("结算未推进")
        elif line == "@event:deck":
            self.match_id += 1
            self.plan = self.selection()
            self.turn = "准备匹配"
            self.ai = ""
            self.incident("")
        elif line.startswith("@event:result:"):
            outcome = line.split(":")[-1].strip()
            if outcome in ("win","loss","draw"):
                index = ("win","loss","draw").index(outcome)
                self.match_id += 1
                self.counts[index] += 1
                self.losses = self.losses + 1 if index == 1 else 0
                self.notice("result", ("胜利","失败","平局")[index] + " · " + self.plan + "\n" + self.record())
                if self.losses == 3:
                    self.notice("streak", "已经连续失利三局")
                self.turn = "结算中"
                self.ai = ""
                self.incident("")
        elif line.startswith("自动对战已启动"):
            self.counts = [0,0,0]
            self.started = time.monotonic()
            self.losses = 0
            self.plan = self.selection()
            self.notice("task", "任务启动 · " + self.plan)
        elif line.startswith("自动对战进程已退出"):
            self.notice("task" if "代码 0）" in line else "alert", "自动任务已退出\n" + self.record())
            self.problem = self.turn = self.ai = ""
            self.sent = False
        elif line.startswith(("检测到绑定客户端闪退", "连续确认客户端处于关闭", "自动恢复已暂停", "自动恢复失败")):
            self.notice("alert", "游戏退出或连接中断，请检查自动恢复状态")
        elif line.startswith(("启动失败", "启动前检查未通过", "检测到炉石客户端退出")):
            self.notice("alert", "客户端启动或运行异常，请检查电脑端")
        elif line.startswith("已绑定炉石"):
            self.history.append("已绑定客户端")

    def record(self):
        w,l,d = self.counts
        return f"本次 {w} 胜 {l} 负 {d} 平" + (f" · {100*w/(w+l+d):.1f}%" if w+l+d else "")

    def assets(self):
        p = self.app.statistics_panel
        return (f"狂野 {p.values['wild'].get()} · 标准 {p.values['standard'].get()}\n"
                f"通行证 {p.account_values['pass_level'].get()} · 金币 {p.account_values['gold'].get()}（最近读取）")

    def tick(self):
        now = time.monotonic()
        if not self.online or not self.bot.config.get("owner") or now < self.next_tick:
            return
        self.next_tick = now + 1
        if self.problem and not self.sent and now - self.changed >= (12 if "换牌" in self.problem else 30):
            self.notice("alert", "⚠ " + self.problem + "，请检查游戏")
            self.sent = True
        p = self.app.statistics_panel
        changes = []
        for key, var in (("狂野",p.values["wild"]), ("标准",p.values["standard"]),
                         ("通行证",p.account_values["pass_level"]), ("新版",self.app.updates.status)):
            value = var.get()
            if key in ("狂野", "标准"):
                # Stars and legend position are live details, not tier changes.
                tier = value.partition(" · ")[0].partition(" #")[0].strip()
                if not tier or "尚未" in tier or tier == "—":
                    continue
                if self.last.get(key, tier) != tier:
                    changes.append(key + " · " + value)
                self.last[key] = tier
                continue
            if key == "新版":
                if value.startswith("有更新可用") and self.last.get(key) != value:
                    self.notice("update", value)
            elif value and "尚未" not in value and self.last.get(key, value) != value:
                self.notice("level" if key=="通行证" else "rank", key+" · "+value)
            self.last[key] = value
        if changes:
            self.notice("rank", "\n".join(changes))
        hour = datetime.now().strftime("%Y-%m-%d %H")
        if hour != self.period:
            if hour[:10] != self.period[:10] and self.bot.config.get("daily"):
                self.notice("daily", self.report(self.period[:10]))
            if self.app.process:
                self.notice("hourly", self.record()+"\n"+self.assets())
            self.period = hour
        if self.role and self.page == "home" and self.watch and now >= self.refresh:
            # A final edit restores the button when the five-minute window ends.
            if now >= self.watch:
                self.watch = 0
            self.display("home")

    def report(self, date):
        from src.statistics_service import client_key
        panel = self.app.statistics_panel
        if not panel.store:
            return "暂无统计"
        with panel.store.connect() as db:
            rows = db.execute("""SELECT deck_name,sum(result='win'),sum(result='loss'),sum(result='draw')
                FROM games WHERE client_key=? AND date(finished_at,'localtime')=? GROUP BY deck_name""",
                (client_key(self.app.game_exe.get()),date)).fetchall()
        return date+" 战报\n" + ("\n".join(f"{n} · {w}胜 {l}负 {d}平" for n,w,l,d in rows)[:3000] or "暂无已结算对局")+"\n"+self.assets()

    def selection(self):
        return self.app.queue_mode.get()+" · "+(self.app.deck_name.get() or "客户端当前卡组")

    def fields(self):
        a = self.app
        return {"模式":a.queue_mode, "卡组":a.deck_name, "投降阈值":a.threshold,
                "自动投降":a.concede_enabled, "段位保持":a.rank_hold_enabled,
                "推荐来源":a.recommendation_source, "定时":a.schedule_enabled,
                "开始时间":a.daily_start,"结束时间":a.daily_end,
                "自然操作":a.natural_vars["natural_enabled"], "频率":a.natural_frequency,
                "主动表情":a.natural_vars["natural_emote_enabled"],"回应表情":a.natural_vars["natural_reply_enabled"],
                "开局表情":a.start_enabled,"结束表情":a.end_enabled,
                "异常恢复":a.recovery_enabled, "开局内容":a.start_emote, "结束内容":a.end_emote,
                "主动内容":a.natural_emote, "回应内容":a.natural_reply_emote,
                "查看手牌":a.natural_vars["natural_hand"], "查看场面":a.natural_vars["natural_board"],
                "每局上限":a.natural_emote_limits["natural_emote_max_per_game"],
                "表情间隔":a.natural_emote_limits["natural_emote_interval_seconds"],
                "回应延迟":a.natural_emote_limits["natural_reply_delay_seconds"],
                "操作节奏":a.natural_vars["natural_timing"], "空闲动作":a.natural_vars["natural_idle"]}

    def preferences(self):
        a = self.app
        variables = [*self.fields().values(), a.game_exe, a.launcher_exe, a.log_root,
                     a.native_dir, a.log_level, a.launch_mode]
        return tuple(v.get() for v in variables), a.updates.preferences()

    def scope(self):
        a = self.app
        return (a.launch_generation, a.process, self.game, self.match_id, a.status.get(), a.game_exe.get(),
                a.launcher_exe.get(), tuple(v.get() for v in self.fields().values()),
                a.updates.status.get())

    def handle(self, kind, value):
        if not self.role:
            return
        if kind == "menu":
            return self.display("home", new=True)
        if kind == "command":
            if value not in command_menu(self.bot.config):
                return
            if value in ("watch","unwatch"):
                self.watch = time.monotonic()+300 if value=="watch" else 0
                return self.display("home", new=True)
            if value == "photo":
                return self.request_photo(new=True)
            if value in ("run","stop_after","stop"):
                busy = self.app.process or self.app.launch_pending
                if ((value=="run" and busy) or (value=="stop_after" and not self.app.process)
                        or (value=="stop" and not busy)):
                    return self.display("home","当前任务状态不适用此指令",new=True)
                return self.confirm({"run":"开始自动对战","stop_after":"本局后停止",
                                     "stop":"立即停止"}[value], new=True)
            return self.display("home" if value in ("menu","start","status") else value, new=True)
        if kind == "input" and self.role == 2:
            cmd, *args = value.split()
            if cmd == "/threshold" and int(args[0]) <= 100:
                return self.confirm({"投降阈值":str(int(args[0]))})
            if cmd == "/emotes":
                if len(args) == 3 and all(1 <= int(x) <= m for x,m in zip(args,(50,600,15))) and int(args[1]) >= 5:
                    return self.confirm(dict(zip(("每局上限","表情间隔","回应延迟"),args)))
                return self.display("settings","表情上限 1–50，间隔 5–600 秒，延迟 1–15 秒")
            if cmd == "/schedule":
                try:
                    DailyWindow(*args)
                except ValueError:
                    return self.display("settings","时段无效")
                return self.confirm({"开始时间":args[0],"结束时间":args[1],"定时":True})
            return self.display("settings","请输入 0 到 100")
        if kind != "button":
            return
        item = self.keys.pop(value, None) or self.previous_reads.pop(value, None)
        if not item:
            trace("ignored","stale_button")
            if self.panel_failed:
                return self.display("home","上次面板更新失败，请重新选择")
            return
        action, arg, deadline, scope = item
        trace("accepted", arg if action == "view" else action)
        if time.monotonic() >= deadline or (scope and scope != self.scope()):
            return self.display("home","按钮过期或任务已变化，请重新选择")
        if action == "view":
            return self.display(arg)
        if action == "watch":
            self.watch = time.monotonic()+300 if arg == "start" else 0
            return self.display("home")
        if action == "photo" and self.bot.config.get("photo"):
            return self.request_photo()
        if self.role != 2:
            return
        if action == "confirm":
            return self.confirm(arg)
        if action == "execute":
            self.keys.clear()
            return self.display("home",self.execute(arg))

    def request_photo(self, new=False):
        if self.app.process and self.app.bound_client:
            if self.bot.photo_busy.locked():
                return self.display("home","已有截图正在处理，请稍候",new=new)
            self.send("photo", self.app.bound_client)
            return self.display("home","已请求绑定窗口截图",new=new)
        return self.display("home","暂无绑定窗口",new=new)

    def confirm(self, arg, new=False):
        if isinstance(arg,dict):
            info = self.selection()+"\n"+"\n".join(f"{k}　{self.fields()[k].get()} → {v}" for k,v in arg.items())
            if "定时" in arg:
                info += "\n按电脑时间执行，可能立即启动，到期关闭绑定游戏。起止相同为全天。"
            elif "模式" in arg or "卡组" in arg:
                info += "\n匹配前生效。排位可能影响段位。"
            elif "推荐来源" in arg:
                info += ("\n本局后自动重启任务，准备失败则保留原来源" if self.app.process else "\n仅准备并保存，不会开局")
            else:
                info += "\n保存后运行中的任务可能立即生效"
        else:
            info = arg+" · "+self.selection()
            if arg == "立即停止":
                info += "\n只停自动任务，保留游戏。"
            if arg == "开始自动对战":
                info += "\n可能启动客户端，排位可能影响段位。"
        self.display("confirm","确认操作？ 30 秒内有效\n"+info,new=new,arg=arg)

    def execute(self, arg):
        a = self.app
        if isinstance(arg,dict) or arg == "开始自动对战":
            if self.saved is not None and self.preferences() != self.saved:
                return "电脑端有未保存的编辑，请先在电脑保存，未执行远程修改"
        if isinstance(arg,dict) and "推荐来源" in arg:
            if self.role != 2 or len(arg) != 1:
                return "无效的来源切换请求"
            from src.source_switch import request_switch
            return request_switch(a, arg["推荐来源"])
        if isinstance(arg,dict):
            fields = self.fields()
            before = {k:fields[k].get() for k in arg}
            saved = False
            try:
                for k,v in arg.items():
                    fields[k].set(v)
                saved = a._save(remote=True)
                if saved:
                    return "配置已保存"
            finally:
                if not saved:
                    for k,v in before.items():
                        fields[k].set(v)
            return "配置未保存，请检查电脑端"
        if arg == "开始自动对战" and not (a.process or a.launch_pending):
            a._start(remote=True)
            return a.status.get() if a.launch_pending else "未启动，请检查电脑端配置"
        if arg == "本局后停止" and a.process:
            a._stop_after_game()
            return "已请求局后停止，等待任务退出"
        if arg == "立即停止" and (a.process or a.launch_pending):
            a._stop_now()
            return "停止请求已提交"
        u = a.updates
        if not u.busy and not u.armed:
            if arg == "检查更新":
                u.check()
            elif arg == "后台下载" and u.release:
                u.download()
            elif arg == "局后更新" and u.staged:
                u.apply()
            else:
                return "当前不可操作"
            return u.status.get()
        return "任务状态已改变"

    def display(self, page, note="", new=False, arg=None):
        if not self.role:
            return
        if page != "home":
            self.watch = 0
        self.page = page
        self.panel_failed = False
        # While an edit is in flight, allow another read from the visible keyboard.
        # Never carry forward confirmations or controls from an older panel.
        self.previous_reads = {k:v for k,v in self.keys.items()
                               if v[0] in ("view","photo") and v[1] not in ("settings","deck","source")}
        self.keys.clear()
        now = time.monotonic()
        self.refresh = now + 15
        a = self.app
        full = self.role == 2
        rows = []
        def button(label, action="view", data="home"):
            key = secrets.token_hex(8)
            confirm = action == "execute"
            self.keys[key] = (action,data,now+(30 if confirm else 3600),self.scope() if confirm else None)
            return {"text":label,"callback_data":self.bot.epoch+"."+key}
        def command(label):
            return button(label,"confirm",label)
        if page == "home":
            body = a.status.get()+" · "+("完整控制" if full else "只读查询")+"\n计划  "+self.selection()
            if a.process and self.plan and self.plan != self.selection():
                body += "\n当前任务  "+self.plan
            if a.process:
                body += f"\n{self.turn}  {self.ai}\n运行 {int((now-self.started)/60)} 分钟 · {self.problem or '暂无持续异常'}"
            body += "\n\n"+self.record()+"\n"+self.assets()
            tracking = self.watch > now
            body += "\n\n" + ("跟踪中 · 每 15 秒更新" if tracking else "手动刷新 · 以上为查询时状态")
            rows.append([button("刷新"),button("结束跟踪" if tracking else "跟踪 5 分钟",
                                               "watch","stop" if tracking else "start")])
            rows.append([button("战绩","view","stats"),button("事件","view","logs")])
            if self.bot.config.get("photo"):
                rows[-1].append(button("游戏截图","photo"))
            if full:
                rows.append([button("决策来源 · "+a.recommendation_source.get(),"view","source")])
                rows.append([button("模式与卡组","view","deck"),button("控制与设置","view","settings")])
                if a.process or a.launch_pending:
                    rows.append(([command("本局后停止")] if a.process else [])+[command("立即停止")])
                else:
                    rows.append([command("开始自动对战")])
        elif page == "stats":
            p = a.statistics_panel
            body = "历史战绩 · "+p.values["record"].get()+" · "+p.win_rate.get()+"\n"
            for item in p.table.get_children():
                values = p.table.item(item,"values")
                body += f"{values[0]} · {values[1]} · {values[4]}胜 {values[5]}负 {values[7]}\n"
            rows.append([button("今日战报","view","today")])
        elif page == "today":
            body = self.report(datetime.now().strftime("%Y-%m-%d"))
        elif page == "logs":
            body = "近期事件（仅摘要）\n"+("\n".join(self.history) or "暂无事件")
        elif page == "help":
            body = "\n".join(f"/{name}  {label}" for name,label in command_menu(self.bot.config).items())
        elif not full:
            return
        elif page == "source":
            from src.decision_sources import SOURCES
            active = next((name for name, key in SOURCES.items() if key == a.active_source), "")
            body = "当前来源 · " + (active if a.process and active else a.recommendation_source.get())
            body += "\n运行中会等本局结束再切换。盒子需安装在默认目录或已打开。"
            for label in SOURCES:
                rows.append([button(label,"confirm",{"推荐来源":label})])
        elif page == "threshold":
            body = f"当前阈值 {a.threshold.get()}% · 自定义可发送 /threshold 8"
            for group in ((0,5,8),(10,15,20)):
                rows.append([button(f"{n}%","confirm",{"投降阈值":str(n)}) for n in group])
        elif page == "schedule":
            body = "选择定时时段并启用 · 按电脑时间执行\n自定义可发送 /schedule 00:00 08:00"
            for start,end in (("00:00","08:00"),("08:00","18:00"),("18:00","00:00"),("00:00","00:00")):
                rows.append([button("全天" if start==end else start+"–"+end,"confirm",
                                    {"开始时间":start,"结束时间":end,"定时":True})])
        elif page == "emotes":
            body = "每局上限 / 间隔秒数 / 回应延迟秒数\n自定义可发送 /emotes 5 30 3"
            for cap,gap,delay in (("2","90","5"),("5","60","4"),("8","30","3")):
                rows.append([button(f"{cap} 次 · 间隔 {gap} 秒 · 延迟 {delay} 秒","confirm",
                                    {"每局上限":cap,"表情间隔":gap,"回应延迟":delay})])
        elif page == "confirm":
            body = ""
            rows.append([button("确认","execute",arg),button("取消")])
        elif page == "deck":
            from src.deck_catalog import read_decks
            body = "匹配计划 · "+self.selection()+"\n请核对模式与卡组，重名时使用第一套。"
            rows.append([button(m,"confirm",{"模式":m}) for m in QUEUE_MODE_LABELS.values()])
            decks = read_decks(Path(a.game_exe.get()).parent/"Logs") if a.game_exe.get() else []
            if not decks:
                body += "\n暂未读取到客户端卡组列表"
            for i in range(0,min(len(decks),60),2):
                rows.append([button(d.name[:26],"confirm",{"卡组":d.name}) for d in decks[i:i+2]])
        elif page == "settings":
            body = (f"投降阈值 ≤ {a.threshold.get()}%　修改示例 /threshold 8\n"
                    f"定时 {a.daily_start.get()}–{a.daily_end.get()}　设置并启用 /schedule 00:00 08:00\n"
                    "每局上限、间隔秒数、回应延迟 /emotes 5 30 3\n"
                    "点选开关或循环切换选项，确认后保存。\n"+a.updates.status.get())
            choices = {"推荐来源":["盒子通讯直读","OCR 识别","本地 AI"],"频率":["少量","适中","较多"]}
            emotes = ["你好","谢谢","打得不错","哇哦","抱歉","威胁"]
            choices.update({"开局内容":emotes,"结束内容":emotes,"主动内容":emotes,
                            "回应内容":["跟随对手"]+emotes})
            controls = []
            for k,var in self.fields().items():
                v = var.get()
                if k in choices:
                    values = choices[k]
                    target = values[(values.index(v)+1)%len(values)]
                elif isinstance(v,bool):
                    target = not v
                    v = "开" if v else "关"
                else:
                    continue
                controls.append(button(f"{k} · {v}","confirm",{k:target}))
            rows.extend(controls[i:i+2] for i in range(0,len(controls),2))
            rows.append([command("检查更新"),command("后台下载"),command("局后更新")])
        else:
            return
        if page not in ("home","confirm"):
            rows.append([button("‹ 返回状态")])
        text = "\n".join(filter(None, (self.bot.config["name"]+" · "+time.strftime("%H:%M:%S"),note,body)))
        self.send("new" if new else "edit",(text[:3850],rows))
