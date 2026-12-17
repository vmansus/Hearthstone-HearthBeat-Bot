"""Persistent, idempotent statistics for games owned by an automation run."""
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
import sqlite3


def utc_now():return datetime.now(timezone.utc).isoformat(timespec='seconds')


class StatisticsStore:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS games(
                    match_key TEXT PRIMARY KEY,client_key TEXT NOT NULL,
                    deck_id TEXT NOT NULL,deck_name TEXT NOT NULL,hero_class TEXT NOT NULL,
                    mode TEXT NOT NULL,opponent_class TEXT NOT NULL DEFAULT '',
                    result TEXT CHECK(result IN ('win','loss','draw') OR result IS NULL),
                    started_at TEXT NOT NULL,finished_at TEXT,source TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS games_deck ON games(client_key,deck_id,hero_class,mode);
                CREATE TABLE IF NOT EXISTS ranks(
                    client_key TEXT NOT NULL,mode TEXT NOT NULL,star_level INTEGER,
                    stars INTEGER,legend_rank INTEGER,updated_at TEXT NOT NULL,source TEXT NOT NULL,
                    PRIMARY KEY(client_key,mode));
                PRAGMA user_version=1;
            ''')

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=.5)
        db.row_factory=sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback();raise
        finally:db.close()

    def begin_game(self,*,match_key,client_key,deck_id,deck_name,hero_class,mode,
                   opponent_class='',started_at=None,source='automation'):
        with self.connect() as db:
            db.execute('''INSERT OR IGNORE INTO games(match_key,client_key,deck_id,deck_name,
                hero_class,mode,opponent_class,started_at,source) VALUES(?,?,?,?,?,?,?,?,?)''',
                (match_key,client_key,str(deck_id),deck_name,hero_class,mode,
                 opponent_class,started_at or utc_now(),source))

    def finish_game(self,match_key,result,finished_at=None):
        if result not in ('win','loss','draw'):raise ValueError('Unsupported game result')
        with self.connect() as db:
            cursor=db.execute('UPDATE games SET result=?,finished_at=? WHERE match_key=? AND result IS NULL',
                              (result,finished_at or utc_now(),match_key))
            return cursor.rowcount==1

    def pending_keys(self,client_key):
        with self.connect() as db:
            return {row[0] for row in db.execute(
                'SELECT match_key FROM games WHERE client_key=? AND result IS NULL',(client_key,))}

    def update_rank(self,client_key,mode,star_level,stars=None,legend_rank=None,source='client'):
        if not isinstance(star_level,int) or not 1<=star_level<=51:raise ValueError('Invalid star level')
        if stars is not None and not 0<=stars<=3:raise ValueError('Invalid stars')
        with self.connect() as db:
            db.execute('''INSERT INTO ranks VALUES(?,?,?,?,?,?,?) ON CONFLICT(client_key,mode)
                DO UPDATE SET star_level=excluded.star_level,stars=excluded.stars,
                legend_rank=excluded.legend_rank,updated_at=excluded.updated_at,source=excluded.source''',
                (client_key,mode,star_level,stars,legend_rank,utc_now(),source))

    def dashboard(self,client_key=None):
        where='WHERE client_key=?' if client_key else ''
        params=(client_key,) if client_key else ()
        with self.connect() as db:
            rows=db.execute(f'''SELECT client_key,deck_id,hero_class,mode,
                (SELECT g.deck_name FROM games g WHERE g.client_key=games.client_key
                 AND g.deck_id=games.deck_id AND g.hero_class=games.hero_class AND g.mode=games.mode
                 ORDER BY g.started_at DESC LIMIT 1) AS deck_name,
                COUNT(result) AS games,SUM(result='win') AS wins,SUM(result='loss') AS losses,
                SUM(result='draw') AS draws,MAX(finished_at) AS last_played
                FROM games {where} GROUP BY client_key,deck_id,hero_class,mode
                ORDER BY last_played DESC,deck_name''',params).fetchall()
            decks=[]
            for row in rows:
                deck=dict(row)
                for key in ('wins','losses','draws'):deck[key]=deck[key] or 0
                deck['win_rate']=round(100*deck['wins']/deck['games'],1) if deck['games'] else None
                decks.append(deck)
            ranks=[dict(row) for row in db.execute('SELECT * FROM ranks '+where+' ORDER BY mode',params)]
        games=sum(x['games'] for x in decks);wins=sum(x['wins'] for x in decks)
        return dict(decks=decks,ranks=ranks,games=games,wins=wins,
            losses=sum(x['losses'] for x in decks),draws=sum(x['draws'] for x in decks),
            win_rate=round(100*wins/games,1) if games else None)


def rank_label(rank):
    level=rank.get('star_level') if rank else None
    if not isinstance(level,int) or not 1<=level<=51:return '尚未读取'
    if level==51:
        number=rank.get('legend_rank')
        return '传说'+(f' #{number}' if number and number>0 else '')
    league=['青铜','白银','黄金','铂金','钻石'][(level-1)//10]
    number=10-(level-1)%10
    stars=rank.get('stars')
    return f'{league} {number}'+(f' · {stars}/3 星' if stars is not None else '')
