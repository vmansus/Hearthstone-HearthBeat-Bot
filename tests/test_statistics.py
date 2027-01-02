import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
import subprocess
import json
from unittest.mock import Mock, patch

from src.statistics_store import StatisticsStore, rank_label
from src.statistics_service import StatisticsService
from src.match_journal import MatchJournal
from src.log_tail import LogTail


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root/'stats.sqlite3'
        self.store = StatisticsStore(self.database)

    def begin(self, key, deck='1', client='a', hero='WARRIOR', mode='wild'):
        self.store.begin_game(match_key=key,client_key=client,deck_id=deck,
            deck_name='同名卡组',hero_class=hero,mode=mode)

    def test_replay_and_restart_do_not_double_count_results(self):
        self.begin('game')
        self.assertTrue(self.store.finish_game('game','win'))
        self.begin('game')
        reopened = StatisticsStore(self.database)
        self.assertFalse(reopened.finish_game('game','loss'))
        self.assertEqual(reopened.dashboard()['wins'],1)
        self.assertEqual(reopened.dashboard()['games'],1)

    def test_client_deck_hero_and_mode_are_separate_dimensions(self):
        for i,args in enumerate((('1','a','WARRIOR','wild'),('2','a','WARRIOR','wild'),
                ('1','b','WARRIOR','wild'),('1','a','MAGE','wild'),('1','a','WARRIOR','standard'))):
            self.begin(str(i),*args)
            self.store.finish_game(str(i),'win')
        self.assertEqual(len(self.store.dashboard()['decks']),5)
        self.assertEqual(self.store.dashboard('a')['games'],4)

    def test_sources_split_and_rank_and_metrics_stay_with_original_game(self):
        from src.decision_metrics import count, snapshot
        self.store.update_rank('a','standard',46,1)
        for key,source in [('a1','hearthmagician'),('a2','component'),('a3','automation')]:
            self.store.begin_game(match_key=key,client_key='a',deck_id='1',deck_name='D',
                hero_class='DRUID',mode='standard',source=source,deck_code='abc')
            count(key,rule=1)
            self.store.finish_game(key,'win',metrics=snapshot(key,source))
        self.store.update_rank('a','standard',46,2)
        self.store.capture_rank('a1')
        self.assertEqual(len(self.store.dashboard()['decks']),3)
        with self.store.connect() as db:
            row=db.execute("SELECT * FROM decision_runs WHERE match_key='a1'").fetchone()
            self.assertEqual(json.loads(row['metrics'])['rule'],1)
            self.assertEqual(json.loads(row['rank_before'])['stars'],1)
            self.assertEqual(json.loads(row['rank_after'])['stars'],2)
            self.assertEqual(len(row['deck_hash']),64)
            self.assertEqual(db.execute("SELECT count(metrics) FROM decision_runs").fetchone()[0],1)

    def test_pending_games_do_not_reduce_win_rate(self):
        for key in ('win','loss','draw','pending'): self.begin(key)
        for result in ('win','loss','draw'):self.store.finish_game(result,result)
        data=self.store.dashboard('a')
        self.assertEqual(data['games'],3)
        self.assertEqual(data['win_rate'],33.3)
        self.assertEqual(self.store.pending_keys('a'),{'pending'})

    def test_rank_boundaries_and_client_isolation(self):
        self.assertEqual(rank_label({'star_level':1}),'青铜 10')
        self.assertEqual(rank_label({'star_level':50}),'钻石 1')
        self.assertEqual(rank_label({'star_level':51,'legend_rank':123}),'传说 #123')
        self.assertEqual(rank_label(None),'尚未读取')
        self.store.update_rank('a','wild',49,3)
        self.store.update_rank('b','wild',20,1)
        self.assertEqual(self.store.dashboard('a')['ranks'][0]['star_level'],49)

    def test_pending_result_recovers_after_worker_restart_even_before_since(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database,since=100)
        event=dict(match_key='owned',started_epoch=101,started_at='2026-12-05T10:00:00+00:00',
            hero_class='WARRIOR',mode='wild',opponent_class='MAGE',result=None)
        service.journal=Mock();service.journal.poll.return_value=[event]
        service.poll()
        recovered=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database,since=200,notify=lambda _:None)
        recovered.journal=Mock();recovered.journal.poll.return_value=[dict(event,result='win')]
        recovered.poll();recovered.poll()
        self.assertEqual(recovered.store.dashboard()['wins'],1)

    def test_historical_manual_games_are_not_imported(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database,since=100)
        service.journal=Mock();service.journal.poll.return_value=[dict(match_key='old',started_epoch=99)]
        service.poll()
        self.assertEqual(service.store.dashboard()['decks'],[])

    def test_rank_read_does_not_start_during_a_live_game(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database)
        service.journal.current=NS(key='game',complete=False)
        with patch('src.client_rank_reader.read_ranks') as run:
            self.assertFalse(service.poll_rank())
            run.assert_not_called()

    def test_transient_medal_cache_waits_without_losing_match(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database)
        service.pending_rank_match='done'
        with patch('src.client_rank_reader.read_ranks',side_effect=RuntimeError('rank_cache_unavailable:get_Item')):
            for _ in range(2):
                self.assertFalse(service.poll_rank())
                self.assertEqual(service.pending_rank_match,'done')
                service.rank_retry_at=0
            with self.assertRaises(RuntimeError):service.poll_rank()

    def test_finished_game_rank_is_read_once_and_timeout_backs_off(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database)
        service.journal.current=NS(key='game',complete=True)
        answer=NS(returncode=0,stdout=json.dumps({'ranks':{'wild':{'star_level':48,'stars':1}}}),stderr='')
        with patch('src.client_rank_reader.read_ranks',return_value=json.loads(answer.stdout)['ranks']) as run:
            self.assertTrue(service.poll_rank())
            self.assertFalse(service.poll_rank())
            self.assertEqual(run.call_count,1)
        service.journal.current=NS(key='next',complete=True)
        with patch('src.client_rank_reader.read_ranks',side_effect=subprocess.TimeoutExpired('rank',12)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):service.poll_rank()
            self.assertFalse(service.poll_rank())
            self.assertEqual(run.call_count,1)

    def test_completed_rank_request_survives_auto_queue(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database)
        service.pending_rank_match='finished'
        service.journal.current=NS(key='next-live',complete=False)
        answer=NS(returncode=0,stdout=json.dumps({'ranks':{'wild':{'star_level':51,'stars':0,'legend_rank':13651}}}),stderr='')
        with patch('src.client_rank_reader.read_ranks',return_value=json.loads(answer.stdout)['ranks']) as run:
            self.assertTrue(service.poll_rank())
            self.assertFalse(service.poll_rank())
            self.assertEqual(run.call_count,1)
        self.assertEqual(service.last_rank_match,'finished')
        self.assertIsNone(service.pending_rank_match)
        self.assertEqual(service.store.dashboard()['ranks'][0]['legend_rank'],13651)

    def test_empty_rank_response_is_retried_not_marked_updated(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database)
        service.pending_rank_match='finished'
        service.journal.current=None
        answer=NS(returncode=0,stdout=json.dumps({'ranks':{}}),stderr='')
        with patch('src.client_rank_reader.read_ranks',return_value=json.loads(answer.stdout)['ranks']):
            with self.assertRaisesRegex(RuntimeError,'no ranked medals'):service.poll_rank()
        self.assertEqual(service.pending_rank_match,'finished')
        self.assertIsNone(service.last_rank_match)
        self.assertEqual(service.store.dashboard()['ranks'],[])

    def test_new_result_resets_rank_backoff_and_updates_both_totals(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database,since=100,notify=lambda _:None)
        service.rank_retry_at=999999999;service.rank_failures=8
        event=dict(match_key='owned',started_epoch=101,started_at='2026-12-05T10:00:00+00:00',
            hero_class='WARRIOR',mode='wild',opponent_class='MAGE',result='loss')
        service.journal=Mock();service.journal.poll.return_value=[event]
        service.poll();service.poll()
        data=service.store.dashboard()
        self.assertEqual((data['games'],data['losses']),(1,1))
        self.assertEqual((data['decks'][0]['games'],data['decks'][0]['losses']),(1,1))
        self.assertEqual(service.pending_rank_match,'owned')
        self.assertEqual(service.rank_retry_at,0)
        self.assertTrue(service.rank_requested.is_set())

    def test_current_unfinished_game_is_owned_when_worker_attaches_mid_game(self):
        service=StatisticsService(self.root,self.root/'Hearthstone.exe','deck',database=self.database,since=100)
        event=dict(match_key='current',started_epoch=99,started_at='2026-12-05T10:00:00+00:00',
            hero_class='WARRIOR',mode='wild',opponent_class='MAGE',result=None,complete=False)
        service.journal=Mock();service.journal.poll.return_value=[event]
        service.poll()
        self.assertIn('current',service.owned)
        self.assertEqual(service.store.dashboard()['games'],0)


class LogTailTests(unittest.TestCase):
    def test_partial_utf8_and_session_switch_preserve_record_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'one.log';other=Path(directory)/'two.log'
            content='中文\n'.encode('utf8');path.write_bytes(content[:-1])
            selected=[path];tail=LogTail(lambda:selected[0])
            self.assertEqual(tail.poll(),[])
            with path.open('ab') as stream:stream.write(content[-1:])
            rows=tail.poll();self.assertEqual(rows[0].text,'中文')
            self.assertEqual(rows[0].start,0);self.assertEqual(rows[0].end,len(content))
            self.assertEqual(tail.poll(),[])
            path.write_bytes(b'x\n')
            self.assertEqual(tail.poll()[0].text,'x')
            other.write_bytes(b'new\n');selected[0]=other
            self.assertEqual(tail.poll()[0].text,'new')

    def test_match_result_is_not_reported_before_complete_or_for_ambiguous_player(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);session=root/'Hearthstone_2026_12_05_20_00_00';session.mkdir()
            path=session/'Power.log'
            prefix='D 20:00:01.0000001 GameState.DebugPrintPower() - '
            game='D 20:00:01.0000001 GameState.DebugPrintGame() - '
            lines=[prefix+'CREATE_GAME',game+'PlayerID=1, PlayerName=Local',game+'PlayerID=2, PlayerName=UNKNOWN HUMAN PLAYER',
                game+'FormatType=FT_WILD',prefix+'Player EntityID=2 PlayerID=1',prefix+'FULL_ENTITY - Creating ID=4 CardID=HERO_01',
                prefix+'    tag=CARDTYPE value=HERO',prefix+'    tag=CONTROLLER value=1',prefix+'TAG_CHANGE Entity=Local tag=PLAYSTATE value=WON']
            path.write_text('\n'.join(lines)+'\n',encoding='utf8')
            journal=MatchJournal(root,'client',cards={'HERO_01':'WARRIOR'})
            self.assertIsNone(journal.poll()[0]['result'])
            with path.open('a',encoding='utf8') as stream:stream.write(prefix+'TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE\n')
            result=journal.poll()[0]
            self.assertEqual(result['result'],'win');self.assertEqual(result['hero_class'],'WARRIOR')
            self.assertEqual(journal.poll(),[])
