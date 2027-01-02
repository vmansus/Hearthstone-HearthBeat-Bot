"""Read-only desktop dashboard; never sends input to the game."""
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from src.app_identity import CLASS_NAMES, MODE_NAMES
from src.statistics_service import client_key, default_statistics_path
from src.statistics_store import StatisticsStore, rank_label, account_labels


class StatisticsPanel(ttk.Frame):
    def __init__(self, parent, client_path, database=None):
        from src.desktop_design import BG, SURFACE, INK, MUTED, LINE, FONT
        super().__init__(parent, padding=(24, 8, 24, 8))
        self.client_path=client_path;self.store=None
        self.database=Path(database or default_statistics_path())
        self.after_id=None;self.signature=None
        cards=ttk.Frame(self);cards.pack(fill='x')
        self.values={key:tk.StringVar(value='尚未读取' if key!='record' else '暂无已完成对局') for key in ('standard','wild','record')}
        self.win_rate=tk.StringVar(value='—');self._last_results=(0,0,0)
        for index,(key,title,english) in enumerate((('standard','标准段位','STANDARD'),('wild','狂野段位','WILD'),('record','总胜率','WIN RATE'))):
            box=tk.Frame(cards,bg=SURFACE,highlightbackground=LINE,highlightthickness=1)
            box.grid(row=0,column=index,sticky='nsew',padx=(0,14) if index<2 else 0)
            cards.columnconfigure(index,weight=1,uniform='metric')
            tk.Label(box,text=title,bg=SURFACE,fg=MUTED,font=(FONT,9)).pack(anchor='w',padx=18,pady=(17,10))
            if key=='record':
                tk.Label(box,textvariable=self.win_rate,bg=SURFACE,fg='#397760',font=('Segoe UI',25,'bold')).pack(anchor='w',padx=18)
                tk.Label(box,textvariable=self.values[key],bg=SURFACE,fg=MUTED,font=(FONT,9)).pack(anchor='w',padx=18,pady=(4,10))
                self.balance=tk.Canvas(box,height=4,bg='#f0f2f5',highlightthickness=0)
                self.balance.pack(fill='x',padx=18,pady=(0,17))
            else:
                tk.Label(box,textvariable=self.values[key],bg=SURFACE,fg=INK,font=(FONT,16,'bold')).pack(anchor='w',padx=18,pady=(5,15))
                tk.Label(box,text=english,bg=SURFACE,fg='#a6afbb',font=('Segoe UI',8)).pack(anchor='w',padx=18,pady=(0,18))
        def draw_balance(_=None):
            self.balance.delete('all');total=sum(self._last_results)
            if not total:return
            start=0;width=self.balance.winfo_width()
            for count,color in zip(self._last_results,('#5b9c80','#d3958c','#c5ccd5')):
                end=start+width*count/total
                self.balance.create_rectangle(start,0,end,4,fill=color,outline='');start=end
        self._draw_balance=draw_balance;self.balance.bind('<Configure>',draw_balance)
        progress=ttk.Frame(self);progress.pack(fill='x',pady=(14,0))
        self.account_values={}
        for index,(key,title) in enumerate((('pass_level','通行证等级'),('gold','金币余额'))):
            box=tk.Frame(progress,bg=SURFACE,highlightbackground=LINE,highlightthickness=1)
            box.grid(row=0,column=index,sticky='nsew',padx=(0,14) if index==0 else 0)
            progress.columnconfigure(index,weight=1,uniform='account')
            value=tk.StringVar(value='尚未读取');note=tk.StringVar(value='启动后及每局结算后自动刷新')
            self.account_values[key]=value;self.account_values[key+'_note']=note
            tk.Label(box,text=title,bg=SURFACE,fg=MUTED,font=(FONT,9)).pack(anchor='w',padx=18,pady=(12,3))
            tk.Label(box,textvariable=value,bg=SURFACE,fg=INK,font=(FONT,18,'bold')).pack(anchor='w',padx=18)
            tk.Label(box,textvariable=note,bg=SURFACE,fg=MUTED,font=(FONT,8)).pack(anchor='w',padx=18,pady=(3,12))
        self.caption=tk.StringVar(value='等待对局数据')
        ttk.Label(self,textvariable=self.caption,style='Muted.TLabel').pack(anchor='w',pady=(12,24))
        row=ttk.Frame(self);row.pack(fill='x',pady=(0,13))
        ttk.Label(row,text='卡组战绩',font=(FONT,12,'bold')).pack(side='left')
        self.total=tk.StringVar(value='暂无已完成对局')
        ttk.Label(row,textvariable=self.total,style='Muted.TLabel').pack(side='right')
        table=tk.Frame(self,bg=SURFACE,highlightbackground=LINE,highlightthickness=1);table.pack(fill='both',expand=True)
        columns=('deck','hero','mode','source','games','wins','losses','draws','rate')
        self.table=ttk.Treeview(table,columns=columns,show='headings',selectmode='browse',height=7)
        for col,label,width in zip(columns,('卡组名称','职业','模式','决策来源','场次','胜','负','平','胜率'),(175,76,60,90,58,54,54,48,72)):
            self.table.heading(col,text=label,anchor='w' if col=='deck' else 'center')
            self.table.column(col,width=width,minwidth=54 if col!='deck' else 160,anchor='w' if col=='deck' else 'center',stretch=col=='deck')
        self.table.tag_configure('even',background='#fafbfc')
        self.table.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(table,orient='vertical',command=self.table.yview);scroll.grid(row=0,column=1,sticky='ns')
        horizontal=ttk.Scrollbar(table,orient='horizontal',command=self.table.xview);horizontal.grid(row=1,column=0,sticky='ew')
        self.table.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
        table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        self.empty_label=ttk.Label(table,text='还没有已完成的对局，开始后会自动记录。',style='CardMuted.TLabel')
        ttk.Label(self,text='仅统计本程序接管的对局；未结算对局不计入胜率。关闭程序或升级后保留记录。',style='Muted.TLabel',wraplength=800).pack(side='bottom',fill='x',before=table,pady=(13,0))
        self.bind('<Destroy>',self._destroy,add=True)
        self.after_id=self.after(100,self.refresh)

    def refresh(self):
        self.after_id = None
        try:
            path = self.client_path().strip()
            if not path:
                self.caption.set('请先在“定时与客户端”选择炉石程序路径。')
                self.signature = None
                self.table.delete(*self.table.get_children())
                for key in ('standard', 'wild'): self.values[key].set('尚未读取')
                for key,value in account_labels(None).items():self.account_values[key].set(value)
                self.values['record'].set('暂无已完成对局')
                self.total.set('暂无已完成对局');self.win_rate.set('—')
                self._last_results=(0,0,0);self._draw_balance()
            else:
                if self.store is None: self.store = StatisticsStore(self.database)
                data = self.store.dashboard(client_key(path))
                signature = repr(data)
                if signature != self.signature:
                    self.render(data)
                    self.signature = signature
        except Exception as exc:
            self.caption.set('统计暂不可用：' + str(exc))
        self.after_id = self.after(2000, self.refresh)

    def render(self, data):
        for key,value in account_labels(data.get('account')).items():self.account_values[key].set(value)
        ranks = {rank['mode']: rank for rank in data['ranks']}
        for mode in ('standard', 'wild'): self.values[mode].set(rank_label(ranks.get(mode)))
        self.values['record'].set(f"{data['wins']} 胜  {data['losses']} 负  {data['draws']} 平")
        rate = data['win_rate']
        self.win_rate.set(f'{rate:.1f}%' if rate is not None else '—')
        self._last_results=(data['wins'],data['losses'],data['draws']);self._draw_balance()
        self.total.set(f"{len(data['decks'])} 组战绩 · {data['games']} 场已结算对局")
        if data['games']:self.empty_label.place_forget()
        else:self.empty_label.place(relx=.5,rely=.5,anchor='center')
        times = [rank['updated_at'] for rank in ranks.values()]
        if times:
            updated = datetime.fromisoformat(max(times)).astimezone().strftime('%m-%d %H:%M:%S')
            self.caption.set('段位来源：已绑定客户端缓存 · 更新于 ' + updated)
        else: self.caption.set('段位尚未读取；启动自动对战后会定期更新。')
        self.table.delete(*self.table.get_children())
        for index, deck in enumerate(data['decks']):
            rate = deck['win_rate']
            self.table.insert('', 'end', values=(deck['deck_name'], CLASS_NAMES.get(deck['hero_class'], '未知'),
                MODE_NAMES.get(deck['mode'], '未知'),
                {'hearthmagician':'本地 AI','component':'盒子直读','ocr':'盒子 OCR'}.get(deck.get('source'),'历史未知'),
                deck['games'], deck['wins'], deck['losses'], deck['draws'],
                f'{rate:.1f}%' if rate is not None else '—'), tags=('even',) if index%2==0 else ())

    def _destroy(self, event):
        if event.widget is self and self.after_id is not None:
            self.after_cancel(self.after_id)
            self.after_id = None
