"""Read-only telemetry service; all database work stays off the action thread."""
from pathlib import Path
from threading import Event,Thread
import time

from src.deck_catalog import first_named_deck,read_decks
from src.match_journal import MatchJournal
from src.statistics_store import StatisticsStore


def default_statistics_path():
    from src.app_paths import user_data_dir
    return user_data_dir()/'statistics.sqlite3'


def client_key(path):return str(Path(path).resolve()).replace('\\','/').casefold()


class StatisticsService:
    def __init__(self,log_root,game_executable,deck_name,*,database=None,since=None,player_name='',notify=print,game_pid=None,source='automation'):
        self.source=source
        self.log_root=Path(log_root)
        self.client_key=client_key(game_executable)
        self.deck_name=deck_name
        self.store=StatisticsStore(database or default_statistics_path())
        self.journal=MatchJournal(self.log_root,self.client_key,player_name)
        self.since=since if since is not None else time.time()
        self.notify=notify
        self.pending={};self.owned=self.store.pending_keys(self.client_key)
        self.stopped=Event();self.thread=None;self.selection=None
        self.game_pid=game_pid;self.game_executable=str(game_executable)
        self.rank_requested=Event();self.rank_thread=None
        self.match_decks={}
        self.rank_retry_at=0.0;self.rank_failures=0;self.last_rank_match=None;self.pending_rank_match=None
        from src.account_progress import AccountProgress
        self.account=AccountProgress(self.store,self.client_key,game_pid,self.game_executable,notify)

    def select_deck(self,selection):
        self.selection=(selection.name,str(selection.deck_id))

    def poll(self):
        for event in self.journal.poll():
            if (event['started_epoch']>=self.since or event['match_key'] in self.owned
                    or not event.get('complete',True)):
                self.pending[event['match_key']]=event
        decks=read_decks(self.log_root) if self.pending else []
        for key,event in list(self.pending.items()):
            deck=(next((d for d in decks if d.deck_id==self.selection[1]),None)
                  if self.selection else first_named_deck(decks,self.deck_name))
            hero=event['hero_class']
            if deck and (deck.hero_class in ('UNKNOWN',hero) or hero=='UNKNOWN'):
                deck_id=deck.deck_id;name=deck.name;hero=deck.hero_class if deck.hero_class!='UNKNOWN' else hero
            else:deck_id='unknown:'+hero;name='未识别卡组'
            deck_id,name,hero=self.match_decks.setdefault(key,(deck_id,name,hero))
            self.store.begin_game(match_key=key,client_key=self.client_key,deck_id=deck_id,deck_name=name,
                hero_class=hero,mode=event['mode'],opponent_class=event['opponent_class'],started_at=event['started_at'],source=self.source,
                deck_code=deck.code if deck and str(deck.deck_id)==deck_id else '')
            self.owned.add(key)
            from src.rank_hold import observe_statistics_event
            observe_statistics_event(event)
            if event['result']:
                from src.decision_metrics import snapshot
                metrics=snapshot(event.get('decision_id'),self.source)
                if self.store.finish_game(key,event['result'],metrics=metrics):
                    self.notify('统计已更新：'+name+' · '+event['result'])
                    self.pending_rank_match=key
                    self.rank_retry_at=0.0
                    self.rank_failures=0
                    self.account.request(followup=True)
                    self.rank_requested.set()
            self.pending.pop(key,None)

    def start(self):
        def loop():
            while not self.stopped.is_set():
                try:self.poll()
                except Exception as exc:self.notify('统计暂未写入，将重试：'+str(exc))
                self.stopped.wait(.5)
        self.thread=Thread(target=loop,name='statistics-journal',daemon=True);self.thread.start()
        if self.game_pid is not None:
            self.account.request()
            def ranks():
                while not self.stopped.is_set():
                    self.rank_requested.clear()
                    try:self.poll_rank()
                    except Exception as exc:self.notify('段位暂未读取：'+str(exc))
                    try:self.account.poll()
                    except Exception as exc:self.notify('账号进度暂未写入：'+str(exc))
                    self.rank_requested.wait(2)
            self.rank_thread=Thread(target=ranks,name='statistics-ranks',daemon=True)
            self.rank_thread.start()

    def refresh_account_after_rewards(self):
        self.account.request(followup=True)
        self.rank_requested.set()

    def poll_rank(self):
        from src.client_rank_reader import read_ranks
        game=self.journal.current
        # Preserve a completed match request even when auto-queue starts another game.
        requested=getattr(self,'pending_rank_match',None)
        key=requested or (game.key if game is not None and game.complete else None)
        if key is None or key==self.last_rank_match or time.monotonic()<self.rank_retry_at:return False
        try:
            # Already on the dedicated statistics thread: avoid spawning another
            # Frida host from the active input Worker. Managed cache access itself
            # is marshalled onto Unity's thread by the read-only reader.
            ranks=read_ranks(self.game_pid,self.game_executable)
            if not ranks:raise RuntimeError('Rank cache returned no ranked medals')
            for mode,rank in ranks.items():
                self.store.update_rank(self.client_key,mode,rank['star_level'],rank.get('stars'),
                                       rank.get('legend_rank'),source='client_cache')
            self.store.capture_rank(key)
        except Exception as exc:
            self.rank_failures+=1
            self.rank_retry_at=time.monotonic()+min(30,2**min(self.rank_failures,5))
            if 'rank_cache_unavailable:get_Item' in str(exc) and self.rank_failures<3:
                return False
            raise
        self.rank_failures=0;self.rank_retry_at=0.0;self.last_rank_match=key
        if getattr(self,'pending_rank_match',None)==key:self.pending_rank_match=None
        self.notify('段位已更新：已读取绑定客户端的最新段位。')
        return True

    def close(self):
        self.stopped.set()
        self.rank_requested.set()
        if self.thread is not None:self.thread.join(2)
        if self.rank_thread is not None:self.rank_thread.join(2)
