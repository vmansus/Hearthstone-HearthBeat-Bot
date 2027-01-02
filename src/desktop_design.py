"""Desktop presentation only. Commands and running-task ownership stay in DesktopApp."""
import tkinter as tk
from tkinter import ttk

BG = '#f5f6f8'
SURFACE = '#ffffff'
INK = '#202936'
MUTED = '#7a8493'
LINE = '#e5e8ee'
NAV = '#17212f'
ACCENT = '#bd603d'
FONT = 'Microsoft YaHei UI'


def theme(root):
    s = ttk.Style(root)
    s.theme_use('clam')
    s.configure('.', font=(FONT, 10), foreground=INK)
    s.configure('TFrame', background=BG)
    s.configure('TLabel', background=BG, foreground=INK)
    s.configure('Muted.TLabel', foreground=MUTED, font=(FONT, 9))
    s.configure('PageTitle.TLabel', font=(FONT, 19, 'bold'))
    s.configure('Card.TFrame', background=SURFACE)
    s.configure('Card.TLabel', background=SURFACE)
    s.configure('CardTitle.TLabel', background=SURFACE, font=(FONT, 11, 'bold'))
    s.configure('CardMuted.TLabel', background=SURFACE, foreground=MUTED, font=(FONT, 9))
    s.configure('TNotebook', background=BG, borderwidth=0, tabmargins=0)
    s.layout('Content.TNotebook.Tab', [])
    s.configure('Content.TNotebook', background=BG, borderwidth=0, bordercolor=BG, lightcolor=BG, darkcolor=BG)
    s.configure('TCheckbutton', background=SURFACE, padding=(0, 5))
    s.configure('TRadiobutton', background=SURFACE)
    for name in ('TCheckbutton', 'TRadiobutton'):
        s.map(name, background=[('active', SURFACE)], foreground=[('disabled', '#a4acb7')])
    for name in ('TEntry', 'TCombobox', 'TSpinbox'):
        s.configure(name, padding=(9, 7), fieldbackground=SURFACE, foreground=INK,
                    background=SURFACE, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                    arrowcolor=MUTED, borderwidth=1)
        s.map(name, bordercolor=[('focus', ACCENT)], fieldbackground=[('readonly', SURFACE)],
              selectbackground=[('!disabled', '#f4e5df')], selectforeground=[('!disabled', INK)])
    s.configure('TButton', background='#edf0f4', foreground=INK, padding=(14, 8),
                borderwidth=0, focuscolor='', font=(FONT, 9))
    s.map('TButton', background=[('disabled', '#f0f2f5'), ('active', '#e3e7ed')],
          foreground=[('disabled', '#a4acb7')])
    s.configure('Primary.TButton', background=ACCENT, foreground='white')
    s.map('Primary.TButton', background=[('disabled', '#d9b5a7'), ('active', '#a64e2e')],
          foreground=[('disabled', '#fff9f5')])
    s.configure('Danger.TButton', background='#f8e9e7', foreground='#b75d57')
    s.map('Danger.TButton', background=[('disabled', '#f2eeee'), ('active', '#efd7d3')],
          foreground=[('disabled', '#bba7a4')])
    for name, bg, fg in (('Status.TLabel', '#f3e9df', '#a36c35'),
                         ('StatusError.TLabel', '#fae8e5', '#b4534b'),
                         ('StatusSuccess.TLabel', '#e5f1eb', '#387a62')):
        s.configure(name, background=bg, foreground=fg, padding=(12, 5), font=(FONT, 9))
    s.configure('Treeview', font=(FONT, 10), rowheight=40, background=SURFACE,
                fieldbackground=SURFACE, foreground=INK, borderwidth=0, bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE)
    s.configure('Treeview.Heading', background='#f5f7fa', foreground=MUTED,
                font=(FONT, 9), padding=(10, 11), relief='flat')
    s.map('Treeview', background=[('selected', '#f5e8e1')], foreground=[('selected', '#803f26')])
    s.map('Treeview.Heading', background=[('active', '#edf0f5')])
    s.configure('TScrollbar', background='#d4dbe4', troughcolor=BG, borderwidth=0,
                arrowsize=11, arrowcolor=MUTED)


def card(parent, title=None, description=None, padding=20):
    outer = tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
    body = ttk.Frame(outer, style='Card.TFrame', padding=padding)
    body.pack(fill='both', expand=True)
    if title:
        ttk.Label(body, text=title, style='CardTitle.TLabel').pack(anchor='w')
    if description:
        ttk.Label(body, text=description, style='CardMuted.TLabel', wraplength=680).pack(anchor='w', pady=(5, 16))
    return outer, body


def field(parent, label, variable, row, browse=None, width=None):
    ttk.Label(parent, text=label, style='CardMuted.TLabel').grid(row=row, column=0, sticky='w', pady=(8, 4))
    entry = ttk.Entry(parent, textvariable=variable, width=width)
    entry.grid(row=row+1, column=0, sticky='ew', pady=(0, 5))
    if browse:
        ttk.Button(parent, text='浏览', command=browse).grid(row=row+1, column=1, padx=(8, 0), pady=(0, 5))
    parent.columnconfigure(0, weight=1)
    return entry


def build_natural_page(app, notebook, EMOTE_LABELS):
    from web_ui import load_config
    from src.match_options import MatchOptions
    try:
        options = MatchOptions.from_dict(load_config())
    except ValueError:
        options = MatchOptions()
    page = ttk.Frame(notebook, padding=(24, 0, 24, 0))
    app.natural_page = page
    notebook.add(page, text='自然操作')
    viewport=tk.Canvas(page,bg=BG,highlightthickness=0,borderwidth=0)
    scrollbar=ttk.Scrollbar(page,orient='vertical',command=viewport.yview)
    scrollbar.pack(side='right',fill='y');viewport.pack(side='left',fill='both',expand=True)
    viewport.configure(yscrollcommand=scrollbar.set)
    inner_page=ttk.Frame(viewport,padding=(0,8,0,20))
    window=viewport.create_window((0,0),window=inner_page,anchor='nw')
    inner_page.bind('<Configure>',lambda event:viewport.configure(scrollregion=viewport.bbox('all')))
    viewport.bind('<Configure>',lambda event:viewport.itemconfigure(window,width=event.width))
    app.natural_scroller=viewport
    def scroll(event):
        if notebook.select()!=str(app.natural_page) or event.widget.winfo_class() in ('TSpinbox','TCombobox'):return
        if event.delta:
            viewport.yview_scroll((-1 if event.delta>0 else 1)*max(1,abs(int(event.delta))//120),'units')
            return 'break'
    app.root.bind('<MouseWheel>',scroll,add=True)
    page=inner_page
    top, inner = card(page, padding=12)
    top.pack(fill='x', pady=(0, 12))
    app.natural_vars = {}
    master = tk.BooleanVar(value=options.natural_enabled)
    app.natural_vars['natural_enabled'] = master
    ttk.Checkbutton(inner, text='启用自然操作', variable=master).pack(side='left')
    ttk.Label(inner,text='出牌始终优先，关闭后恢复原有效率',style='CardMuted.TLabel').pack(side='right')
    content = ttk.Frame(page)
    content.pack(fill='both', expand=True)
    content.columnconfigure(0, weight=3)
    content.columnconfigure(1, weight=2)
    left, body = card(content, '行为偏好', '以下设置在开启自然操作后生效。')
    left.grid(row=0, column=0, sticky='nsew', padx=(0, 16))
    for key, label in (
        ('natural_hand', '查看手牌'), ('natural_board', '查看场面与英雄'),
        ('natural_timing', '自然点击与拖动节奏'), ('natural_idle', '等待时的小动作')):
        v = tk.BooleanVar(value=getattr(options, key)); app.natural_vars[key] = v
        ttk.Checkbutton(body, text=label, variable=v).pack(anchor='w', pady=2)
    row = ttk.Frame(body, style='Card.TFrame'); row.pack(fill='x', pady=(18, 0))
    ttk.Label(row, text='闲置动作频率', style='CardMuted.TLabel').pack(side='left')
    app.natural_frequency = tk.StringVar(value={'low':'少量', 'medium':'适中', 'high':'较多'}[options.natural_frequency])
    ttk.Combobox(row, textvariable=app.natural_frequency, values=('少量','适中','较多'),
                 state='readonly', width=10).pack(side='right')
    for text in ('查看手牌和场面只在对手回合执行。',
                 '换牌、抉择、发现和选择目标期间，不插入闲置动作。',
                 '频率也影响主动表情。每个对手回合只随机判断一次，主动发送后跳过下个对手回合。'):
        ttk.Label(body,text=text,style='CardMuted.TLabel',wraplength=300).pack(anchor='w',fill='x',pady=(18,0))
    right, note = card(content, '互动表情', padding=16)
    right.grid(row=0, column=1, sticky='new')
    for key,label in (('natural_emote_enabled','主动发表情'),('natural_reply_enabled','回应对手表情')):
        variable=tk.BooleanVar(value=getattr(options,key));app.natural_vars[key]=variable
        ttk.Checkbutton(note,text=label,variable=variable).pack(anchor='w')
    def interaction_row(label):
        row=ttk.Frame(note,style='Card.TFrame');row.pack(fill='x',pady=(9,0))
        ttk.Label(row,text=label,style='CardMuted.TLabel').pack(side='left')
        return row
    row=interaction_row('主动表情')
    app.natural_emote = tk.StringVar(value=EMOTE_LABELS[options.natural_emote])
    ttk.Combobox(row, textvariable=app.natural_emote, values=list(EMOTE_LABELS.values()),
                 state='readonly', width=10).pack(side='right')
    row=interaction_row('回应表情')
    replies={'same':'跟随对手',**EMOTE_LABELS}
    app.natural_reply_emote=tk.StringVar(value=replies[options.natural_reply_emote])
    ttk.Combobox(row,textvariable=app.natural_reply_emote,values=list(replies.values()),state='readonly',width=10).pack(side='right')
    app.natural_emote_limits={}
    for key,label,low,high in (('natural_emote_max_per_game','每局互动上限',1,50),
                             ('natural_emote_interval_seconds','最短间隔（秒）',5,600),
                             ('natural_reply_delay_seconds','回应延迟（秒）',1,15)):
        row=interaction_row(label);variable=tk.StringVar(value=str(getattr(options,key)))
        app.natural_emote_limits[key]=variable
        ttk.Spinbox(row,from_=low,to=high,textvariable=variable,width=7).pack(side='right')
    ttk.Label(note,text='主动和回应共用上限与最短间隔，开局和结束另计。回应延迟只用于回复对手。',style='CardMuted.TLabel',wraplength=230).pack(fill='x',pady=(14,0))
    def arrange(event=None):
        wide=content.winfo_width()>=left.winfo_reqwidth()+right.winfo_reqwidth()+16
        content.columnconfigure(1,weight=2 if wide else 0)
        left.grid_configure(padx=(0,16) if wide else 0)
        right.grid_configure(row=0 if wide else 1,column=1 if wide else 0,pady=0 if wide else (12,0))
    content.bind('<Configure>',arrange)
    app.root.after_idle(arrange)
    ttk.Label(page, text='仅在对手回合安全空闲时发送；我方操作优先，过期回应跳过。所有操作不移动系统鼠标。',
              style='Muted.TLabel',wraplength=700).pack(anchor='w', pady=(12, 0))


def build_updates_page(app, notebook):
    from src.app_identity import PRODUCT_VERSION
    page = ttk.Frame(notebook, padding=(24, 8, 24, 8))
    notebook.add(page, text='程序更新')
    outer, body = card(page, 'GitHub 更新', '当前版本 ' + PRODUCT_VERSION + ' · 仅使用本项目公开发布的构建')
    outer.pack(fill='x')
    ttk.Checkbutton(body, text='启动时检查更新，运行期间每 6 小时检查一次', variable=app.updates.check_enabled).pack(anchor='w')
    ttk.Checkbutton(body, text='自动下载，并在本局结束后切换新版', variable=app.updates.auto).pack(anchor='w')
    ttk.Checkbutton(body, text='接收测试版更新（RC / Beta / Alpha）', variable=app.updates.prereleases).pack(anchor='w')
    ttk.Label(body, textvariable=app.updates.status, style='CardMuted.TLabel', wraplength=650).pack(anchor='w', fill='x', pady=(16, 12))
    actions = ttk.Frame(body, style='Card.TFrame'); actions.pack(fill='x')
    ttk.Button(actions, text='检查更新', command=app.updates.check).pack(side='left')
    ttk.Button(actions, text='后台下载新版', command=app.updates.download).pack(side='left', padx=8)
    ttk.Button(actions, text='本局结束后应用', command=app.updates.apply, style='Primary.TButton').pack(side='left')
    entry,entry_body=card(page,'固定启动入口')
    entry.pack(fill='x',pady=(18,0))
    from src.app_paths import user_data_dir
    ttk.Label(entry_body,text=str(user_data_dir()/'HearthBeat-Bot.exe'),style='CardMuted.TLabel',wraplength=650).pack(anchor='w')
    ttk.Label(entry_body,text='桌面与开始菜单使用同一个入口，更新后无需更换快捷方式；不必打开版本缓存目录。',style='CardMuted.TLabel',wraplength=650).pack(anchor='w',pady=8)
    ttk.Button(entry_body,text='修复启动入口',command=app.updates.repair_entry).pack(anchor='w')
    note, contents = card(page, '对局不中断')
    note.pack(fill='x', pady=(18, 0))
    for text in ('仅下载变化文件；未变化的运行库和 OCR 模型从本机复用，不重复下载。',
                 '增量下载或校验失败时自动回退整包；整包也失败则继续使用当前版本。',
                 '应用更新时等待本局结束，旧 Worker 退出后再启动新版；不会强制结束游戏。',
                 '保留本机配置与战绩，只恢复原绑定客户端；手动停止或定时到期后不自动续局。',
                 '更新后窗口可能短暂重建；不移动系统鼠标，不激活游戏窗口。',
                 '首次使用内置更新，需要先安装包含此功能的新版。以后无需手动下载。'):
        ttk.Label(contents, text=text, style='CardMuted.TLabel', wraplength=650).pack(anchor='w', pady=5)


def build_desktop(app, EMOTE_LABELS, RECOMMENDATION_SOURCES):
    from src.app_identity import PRODUCT_VERSION
    from src.queue_mode import QUEUE_MODE_LABELS
    from src.statistics_panel import StatisticsPanel
    theme(app.root)
    app.root.configure(bg=BG)
    shell = ttk.Frame(app.root); shell.pack(fill='both', expand=True)
    brand_font = 'HearthBeatBrand'
    app.root.tk.call('font', 'create', brand_font, '-family', FONT, '-size', 14, '-weight', 'bold')
    nav_width = max(220, int(app.root.tk.call('font', 'measure', brand_font, 'HearthBeat')) + 110)
    nav = tk.Frame(shell, bg=NAV, width=nav_width); nav.pack(side='left', fill='y'); nav.pack_propagate(False)
    app.navigation_frame = nav
    brand = tk.Frame(nav, bg=NAV); brand.pack(fill='x', padx=23, pady=(28, 32))
    from src.card_catalog import data_root
    app.brand_image = tk.PhotoImage(file=str(data_root()/'assets'/'hearthbeat.png')).subsample(8,8)
    tk.Label(brand, image=app.brand_image, bg=NAV).pack(side='left', padx=(0, 12))
    word = tk.Frame(brand, bg=NAV); word.pack(side='left')
    app.brand_label = tk.Label(word, text='HearthBeat', bg=NAV, fg='#f4f5f7', font=brand_font)
    app.brand_label.pack(anchor='w')
    tk.Label(word, text='HEARTHSTONE BOT', bg=NAV, fg='#94a0b2', font=('Segoe UI', 7)).pack(anchor='w', pady=(2,0))
    tk.Label(nav, text='工 作 空 间', bg=NAV, fg='#65748b', font=(FONT, 8)).pack(anchor='w', padx=26, pady=(0,12))
    body = ttk.Frame(shell); body.pack(side='left', fill='both', expand=True)
    header = ttk.Frame(body, padding=(24, 24, 24, 16)); header.pack(fill='x')
    app.page_title = tk.StringVar(value='统计总览')
    app.page_description = tk.StringVar(value='段位、胜率、通行证等级与金币余额。')
    title = ttk.Frame(header); title.pack(side='left', fill='x', expand=True)
    ttk.Label(title, textvariable=app.page_title, style='PageTitle.TLabel').pack(anchor='w')
    ttk.Label(title, textvariable=app.page_description, style='Muted.TLabel').pack(anchor='w', pady=(6,0))
    def save_current_page():
        if app.notebook.select() == str(app.telegram.page):
            return app.telegram.save(test=False)
        return app._save()

    app.save_button = ttk.Button(header, text='保存配置', command=save_current_page)
    app.save_button.pack(side='right')
    actions = ttk.Frame(body, padding=(24, 0, 24, 18)); actions.pack(fill='x')
    app.status_label = ttk.Label(actions, textvariable=app.status, style='Status.TLabel')
    app.status_label.pack(side='left')
    app.stop_button = ttk.Button(actions, text='立即停止', command=app._stop_now, style='Danger.TButton')
    app.stop_button.pack(side='right')
    app.after_button = ttk.Button(actions, text='本局后停止', command=app._stop_after_game)
    app.after_button.pack(side='right', padx=8)
    app.start_button = ttk.Button(actions, text='开始自动对战', command=app._start, style='Primary.TButton')
    app.start_button.pack(side='right')
    app._set_buttons(False)
    footer = ttk.Frame(body, padding=(24, 10)); footer.pack(side='bottom', fill='x')
    context = tk.StringVar()
    def update_context(*_):
        context.set((app.deck_name.get().strip() or '尚未选择卡组')+'  /  '+app.queue_mode.get())
    app.deck_name.trace_add('write', update_context); app.queue_mode.trace_add('write', update_context); update_context()
    ttk.Label(footer, textvariable=context, style='Muted.TLabel').pack(side='left')
    ttk.Label(footer, textvariable=app.updates.status, style='Muted.TLabel', wraplength=360).pack(side='right')
    notebook = ttk.Notebook(body, style='Content.TNotebook', takefocus=False); app.notebook = notebook
    notebook.pack(fill='both', expand=True)
    app.statistics_panel = StatisticsPanel(notebook, app.game_exe.get)
    notebook.add(app.statistics_panel, text='统计总览')
    auto = ttk.Frame(notebook, padding=(24, 8, 24, 8)); notebook.add(auto, text='自动对战')
    client = ttk.Frame(notebook, padding=(24, 8, 24, 8)); notebook.add(client, text='定时与客户端')
    app._build_natural_page(notebook)
    build_rank_hold_page(app,notebook)
    build_updates_page(app,notebook)
    from src.telegram_page import TelegramPage
    app.telegram = TelegramPage(app, notebook)
    labels = ('统计总览', '自动对战', '客户端与定时', '自然操作', '段位保持', '程序更新', '远程控制')
    descriptions = ('段位、胜率、通行证等级与金币余额。', '配置对战行为，随时查看运行进展。',
                    '选择客户端、卡组与每天的运行时段。', '出牌优先，空闲时更自然。', '保持钻石1，并在匹配前保护传说晋级边界。', '后台准备新版，在对局结束后切换。', '绑定个人 Telegram 机器人，远程查询状态和控制任务。')
    buttons = []
    for index, text in enumerate(labels):
        b = tk.Button(nav, text=f'{index+1:02d}    {text}', command=lambda i=index:notebook.select(i),
                      anchor='w', relief='flat', bd=0, highlightthickness=0, cursor='hand2',
                      padx=15, pady=13, font=(FONT, 10), bg=NAV, fg='#aab4c4',
                      activebackground='#283444', activeforeground='white', takefocus=True)
        b.pack(fill='x', padx=13, pady=3); buttons.append(b)
    def changed(_=None):
        i = notebook.index(notebook.select())
        app.page_title.set(labels[i]); app.page_description.set(descriptions[i])
        for n, b in enumerate(buttons):
            b.configure(bg='#2c3542' if n==i else NAV, fg='#f0b58d' if n==i else '#aab4c4')
    notebook.bind('<<NotebookTabChanged>>', changed); changed()
    app.navigation_buttons = buttons
    tk.Label(nav, text='本地工作台', bg=NAV, fg='#7d8a9d', font=(FONT, 9)).pack(side='bottom', anchor='w', padx=26, pady=(0,8))
    tk.Label(nav, text='v'+PRODUCT_VERSION.removesuffix('-test'), bg=NAV, fg='#54657c', font=('Segoe UI', 9)).pack(side='bottom', anchor='w', padx=26, pady=(0,12))

    auto.columnconfigure(0, weight=0, minsize=310); auto.columnconfigure(1, weight=1); auto.rowconfigure(0, weight=1)
    left, settings = card(auto, '对战偏好', '保存后自动读取行为设置。', padding=18)
    left.grid(row=0, column=0, sticky='nsew', padx=(0,16))
    ttk.Label(settings,text="决策来源",style="CardMuted.TLabel").pack(anchor="w",pady=(0,5))
    app.decision_source=tk.StringVar()
    app.source_combo=ttk.Combobox(settings,textvariable=app.decision_source,
                                  state="readonly",values=("炉石盒子","本地 AI"),width=23)
    app.source_combo.pack(fill="x")
    hint=ttk.Label(settings,style="CardMuted.TLabel",wraplength=248)
    hint.pack(anchor="w",pady=(5,8))
    app.ai_device=tk.StringVar(value="启动任务后显示推理设备")
    device_label=ttk.Label(settings,style="CardMuted.TLabel",wraplength=248,textvariable=app.ai_device)
    box_options=ttk.Frame(settings,style="Card.TFrame")
    app.box_mode=tk.StringVar(value="OCR 识别" if app.saved_box_mode=="ocr" else "盒子通讯直读")
    app.box_mode_combo=ttk.Combobox(box_options,textvariable=app.box_mode,state="readonly",
                 values=("盒子通讯直读","OCR 识别"))
    app.box_mode_combo.pack(fill="x")
    ttk.Checkbutton(settings,text="低胜率时自动投降",variable=app.concede_enabled).pack(anchor="w",pady=(10,0))
    threshold=ttk.Frame(settings,style="Card.TFrame")
    threshold.pack(fill="x",pady=(3,12))
    ttk.Label(threshold,text="AI 胜率 ≤",style="CardMuted.TLabel").pack(side="left")
    ttk.Spinbox(threshold,from_=0,to=100,width=5,textvariable=app.threshold).pack(side="left",padx=(12,6))
    ttk.Label(threshold,text="%",style="CardMuted.TLabel").pack(side="left")
    def sync_source(*_):
        current=app.recommendation_source.get()
        local=current=="本地 AI"
        app.decision_source.set("本地 AI" if local else "炉石盒子")
        if local:
            box_options.pack_forget()
            device_label.pack(anchor="w",after=hint)
            if not app.preview:
                app.root.after_idle(app._prepare_acceleration)
            hint.configure(text="仅标准模式 · 胜率由模型估算。兼容显卡首次下载约 3.27 GB。")
        else:
            device_label.pack_forget()
            app.box_mode.set(current)
            box_options.pack(fill="x",after=hint)
            hint.configure(text="请启动炉石盒子并开启推荐。下次启动生效。")
    def select_source(*_):
        app.recommendation_source.set("本地 AI" if app.decision_source.get()=="本地 AI"
                                      else app.box_mode.get())
    app.source_combo.bind("<<ComboboxSelected>>",select_source)
    app.box_mode_combo.bind("<<ComboboxSelected>>",select_source)
    app.recommendation_source.trace_add("write",sync_source)
    sync_source()
    for label, enabled, value in (('开局表情', app.start_enabled, app.start_emote),
                                   ('结束表情', app.end_enabled, app.end_emote)):
        row = ttk.Frame(settings, style='Card.TFrame'); row.pack(fill='x', pady=7)
        ttk.Checkbutton(row, text=label, variable=enabled).pack(side='left')
        ttk.Combobox(row, textvariable=value, values=list(EMOTE_LABELS.values()), state='readonly', width=8).pack(side='right')
    def advanced_dialog():
        existing=getattr(app,'advanced_dialog',None)
        if existing is not None and existing.winfo_exists():existing.lift();return
        dialog=tk.Toplevel(app.root);app.advanced_dialog=dialog
        dialog.title('HearthBeat Bot · 高级设置');dialog.geometry('600x480');dialog.minsize(540,460)
        dialog.configure(bg=BG);dialog.transient(app.root)
        outer, inner=card(dialog,'高级设置','通常无需修改这些目录。')
        outer.pack(fill='both',expand=True,padx=18,pady=18)
        form=ttk.Frame(inner,style='Card.TFrame');form.pack(fill='x')
        field(form,'输入组件目录',app.native_dir,0,app._choose_native)
        field(form,'日志目录（可选）',app.log_root,2,app._choose_log)
        def save_and_close():
            if app._save():dialog.destroy()
        ttk.Button(inner,text='保存配置',command=save_and_close,style='Primary.TButton').pack(anchor='e',pady=(15,0))
    ttk.Button(settings,text='高级设置',command=advanced_dialog).pack(anchor='w',pady=(22,0))
    right, logs = card(auto, padding=0); right.grid(row=0, column=1, sticky='nsew')
    loghead = ttk.Frame(logs, style='Card.TFrame', padding=(18,14)); loghead.pack(fill='x')
    ttk.Label(loghead, text='实时日志', style='CardTitle.TLabel').pack(side='left')
    level_selector=ttk.Combobox(loghead,textvariable=app.log_level,values=('INFO','WARNING','ERROR'),state='readonly',width=9)
    level_selector.pack(side='right')
    level_selector.bind('<<ComboboxSelected>>',lambda _:app._change_log_level())
    ttk.Label(loghead,text='日志级别',style='CardMuted.TLabel').pack(side='right',padx=8)
    logbody = tk.Frame(logs, bg='#111d2b'); logbody.pack(fill='both', expand=True)
    app.log = tk.Text(logbody, bg='#111d2b', fg='#c2cdda', insertbackground='#c2cdda',
                      relief='flat', bd=0, padx=17, pady=16, font=(FONT, 9), wrap='word', state='disabled')
    app.log.pack(side='left', fill='both', expand=True)
    scroll = ttk.Scrollbar(logbody, command=app.log.yview); scroll.pack(side='right', fill='y')
    app.log.configure(yscrollcommand=scroll.set)
    app.log.tag_configure('error', foreground='#eea59e'); app.log.tag_configure('success', foreground='#9bd1b5')
    app.log.tag_configure('muted', foreground='#8091a7')
    app._append('就绪。配置与历史战绩保存在本机。')
    app._append('操作仅发送到已绑定的炉石客户端。')

    client.columnconfigure(0, weight=3); client.columnconfigure(1, weight=2)
    paths, pathbody = card(client, '客户端与卡组', '按程序路径绑定，避免影响其他客户端。')
    paths.grid(row=0, column=0, sticky='new', padx=(0,16))
    form = ttk.Frame(pathbody, style='Card.TFrame'); form.pack(fill='x')
    field(form, '炉石传说', app.game_exe, 0, app._choose_game)
    field(form, '战网启动程序', app.launcher_exe, 2, app._choose_launcher)
    field(form, '使用的卡组名称', app.deck_name, 4)
    ttk.Label(form, text='对战模式', style='CardMuted.TLabel').grid(row=6,column=0,sticky='w',pady=(12,6))
    ttk.Combobox(form, textvariable=app.queue_mode, state='readonly', values=list(QUEUE_MODE_LABELS.values()),
                 width=18).grid(row=7,column=0,sticky='ew')
    ttk.Label(pathbody, text='支持狂野排位、标准排位和休闲；模式在下次匹配生效。',
              style='CardMuted.TLabel', wraplength=360).pack(anchor='w', pady=(15,0))
    schedule, sb = card(client, '每日定时', '让任务在你设定的时段运行。')
    schedule.grid(row=0,column=1,sticky='new')
    ttk.Checkbutton(sb, text='启用每天定时运行', variable=app.schedule_enabled).pack(anchor='w')
    clock = ttk.Frame(sb,style='Card.TFrame'); clock.pack(fill='x',pady=(20,14))
    clock.columnconfigure(0,weight=1); clock.columnconfigure(2,weight=1)
    ttk.Label(clock,text='开始时间',style='CardMuted.TLabel').grid(row=0,column=0,sticky='w',pady=(0,6))
    ttk.Label(clock,text='结束时间',style='CardMuted.TLabel').grid(row=0,column=2,sticky='w',pady=(0,6))
    ttk.Entry(clock,textvariable=app.daily_start,width=7).grid(row=1,column=0,sticky='ew')
    ttk.Label(clock,text='—',style='CardMuted.TLabel').grid(row=1,column=1,padx=10)
    ttk.Entry(clock,textvariable=app.daily_end,width=7).grid(row=1,column=2,sticky='ew')
    ttk.Label(sb,text='24 小时制 · 起止相同表示全天运行',style='CardMuted.TLabel',wraplength=235).pack(anchor='w')
    ttk.Separator(sb).pack(fill='x',pady=20)
    ttk.Label(sb,text='到点后停止自动任务，仅关闭绑定的炉石客户端。',style='CardMuted.TLabel',wraplength=235).pack(anchor='w')
    build_recovery_card(app,client)


def build_recovery_card(app, client):
    recovery,body=card(client,'异常恢复','仅恢复当前配置路径的炉石客户端。')
    recovery.grid(row=1,column=0,columnspan=2,sticky='ew',pady=(20,0))
    ttk.Checkbutton(body,text='闪退或停在关闭页面后，自动重启客户端并继续运行',
                    variable=app.recovery_enabled,command=app._save).pack(anchor='w')
    ttk.Label(body,text='保留当前对战模式与卡组，通过已登录战网恢复；30 分钟内最多尝试 3 次。正常退出、手动停止或定时结束后不恢复。',
              style='CardMuted.TLabel',wraplength=650).pack(anchor='w',pady=(10,0))

def build_rank_hold_page(app, notebook):
    outer_page=ttk.Frame(notebook);notebook.add(outer_page,text='段位保持')
    canvas=tk.Canvas(outer_page,bg=BG,highlightthickness=0)
    scroll=ttk.Scrollbar(outer_page,orient='vertical',command=canvas.yview)
    scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
    canvas.configure(yscrollcommand=scroll.set)
    page=ttk.Frame(canvas,padding=(24,8,24,20))
    window=canvas.create_window((0,0),window=page,anchor='nw')
    page.bind('<Configure>',lambda _:canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width))
    outer,body=card(page,'钻石 1 段位保持','默认关闭；仅作用于当前绑定账号的标准或狂野排位。')
    outer.pack(fill='x',pady=(0,16))
    ttk.Checkbutton(body,text='启用段位保持 · 钻石1胜一局，下一局投降',variable=app.rank_hold_enabled).pack(anchor='w')
    for text in (
        '匹配前核对星数和每胜加星数；下一胜可能上传说时，先投降保护段位。',
        '投降局在进入选牌界面、客户端允许操作后优先认输，以真实结算确认完成。',
        '标准与狂野分别记录，重启后保留待投降状态；休闲模式不执行。',
        '已经是传说时停止匹配；本赛季无法通过输局降回钻石。'):
        ttk.Label(body,text=text,style='CardMuted.TLabel',wraplength=720).pack(anchor='w',pady=(9,0))
    outer,note=card(page,'盒子 AI 推荐的开放限制','以下为本机盒子前端在 2026-12-07 显示的规则，后续以盒子实际说明为准。')
    outer.pack(fill='x',pady=(0,16))
    for text in ('每月 01–10 日：传说之下可用。','每月 11–20 日：传说 5 万名外可用。','每月 21 日至月末：传说 3 万名外可用。'):
        ttk.Label(note,text=text,style='CardMuted.TLabel').pack(anchor='w',pady=5)
    ttk.Label(note,text='超出开放范围时，重启盒子不能解除限制。段位保持不修改或绕过盒子规则。',style='CardMuted.TLabel',wraplength=720).pack(anchor='w',pady=(12,0))
    ttk.Button(page,text='保存配置',command=app._save,style='Primary.TButton').pack(anchor='e')
