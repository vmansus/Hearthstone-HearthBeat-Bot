import json
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from src.account_progress import AccountProgress
from src.statistics_store import StatisticsStore, account_labels
from src.statistics_service import StatisticsService


class AccountProgressTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'statistics.sqlite3'
        self.store = StatisticsStore(self.path)

    def snapshot(self, **changes):
        return dict(gold=1200, pass_level=105, track_id=78, errors={}, **changes)

    def test_existing_database_migration_retains_games_and_ranks(self):
        self.store.begin_game(match_key='old', client_key='a', deck_id='d', deck_name='D', hero_class='MAGE', mode='wild')
        self.store.finish_game('old', 'win')
        self.store.update_rank('a', 'wild', 48, 1)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DROP TABLE account_progress')
            db.execute('PRAGMA user_version=1')
            db.commit()
        store = StatisticsStore(self.path)
        store.update_account('a', self.snapshot())
        data = store.dashboard('a')
        self.assertEqual((data['wins'], data['ranks'][0]['star_level']), (1, 48))
        self.assertEqual(data['account']['pass_level'], 105)

    def test_partial_failure_keeps_original_values_and_timestamps(self):
        with patch('src.statistics_store.utc_now', return_value='2026-12-01T10:00:00+00:00'):
            self.store.update_account('a', self.snapshot())
        with patch('src.statistics_store.utc_now', return_value='2026-12-01T11:00:00+00:00'):
            self.store.update_account('a', dict(gold=1250, errors={'pass_level': 'not_ready'}))
        account = self.store.dashboard('a')['account']
        self.assertEqual((account['gold'], account['pass_level']), (1250, 105))
        self.assertEqual(account['pass_updated_at'], '2026-12-01T10:00:00+00:00')
        self.assertEqual(account['gold_updated_at'], '2026-12-01T11:00:00+00:00')
        self.assertIn('刷新暂不可用', account_labels(account)['pass_level_note'])

    def test_zero_gold_and_season_level_reset_are_real_updates(self):
        self.store.update_account('a', self.snapshot())
        self.store.update_account('a', dict(gold=0, pass_level=1, track_id=79))
        self.assertEqual(account_labels(self.store.dashboard('a')['account'])['gold'], '0')
        self.assertEqual(self.store.dashboard('a')['account']['pass_level'], 1)
        self.assertEqual(self.store.dashboard('a')['account']['track_id'], 79)

    def test_client_balances_are_not_combined(self):
        self.store.update_account('a', self.snapshot())
        self.store.update_account('b', dict(gold=3, pass_level=4, track_id=78))
        self.assertEqual(self.store.dashboard('a')['account']['gold'], 1200)
        self.assertEqual(self.store.dashboard('b')['account']['gold'], 3)
        self.assertIsNone(self.store.dashboard()['account'])
        self.assertIsNone(self.store.dashboard('c')['account'])

    def test_invalid_gold_never_overwrites_a_valid_balance(self):
        self.store.update_account('a', self.snapshot())
        for value in (True, -1, 2**53, '100'):
            with self.assertRaises(ValueError):
                self.store.update_account('a', dict(gold=value))
        self.assertEqual(self.store.dashboard('a')['account']['gold'], 1200)

    def test_unavailable_first_read_is_not_displayed_as_zero(self):
        self.store.update_account('a', dict(errors={'gold': 'unavailable'}))
        labels = account_labels(self.store.dashboard('a')['account'])
        self.assertEqual(labels['gold'], '尚未读取')
        self.assertEqual(labels['pass_level'], '尚未读取')

    def poller(self):
        return AccountProgress(self.store, 'a', 123, 'Hearthstone.exe', Mock())

    def test_post_result_and_delayed_reward_refresh_then_stop_reading(self):
        poller = self.poller()
        with patch('src.account_progress.time.monotonic', return_value=100) as clock, \
                patch('src.client_account_reader.read_account', return_value=self.snapshot()) as read:
            poller.request(followup=True)
            self.assertTrue(poller.poll())
            self.assertFalse(poller.poll())
            clock.return_value = 106
            read.return_value = dict(gold=1250, pass_level=106, track_id=78)
            self.assertTrue(poller.poll())
            clock.return_value = 1000
            self.assertFalse(poller.poll())
            self.assertEqual(read.call_count, 2)
        self.assertEqual(self.store.dashboard('a')['account']['gold'], 1250)

    def test_timeouts_back_off_and_stop_after_five_attempts(self):
        poller = self.poller()
        with patch('src.account_progress.time.monotonic', return_value=0) as clock, \
                patch('src.client_account_reader.read_account', side_effect=TimeoutError('unavailable')) as read:
            poller.request()
            for attempt, now in enumerate((0, 2, 6, 14, 30), 1):
                clock.return_value = now
                self.assertFalse(poller.poll())
                self.assertFalse(poller.poll())
                self.assertEqual(read.call_count, attempt)
            clock.return_value = 1000
            poller.poll()
            self.assertEqual(read.call_count, 5)
            poller.request()
            read.side_effect = None
            read.return_value = self.snapshot()
            self.assertTrue(poller.poll())

    def test_new_request_during_a_slow_read_is_not_consumed(self):
        poller = self.poller()
        def delayed(*_):
            poller.request()
            return self.snapshot()
        poller.request()
        with patch('src.client_account_reader.read_account', side_effect=delayed):
            self.assertTrue(poller.poll())
        self.assertTrue(poller.pending)

    def test_partial_response_retries_missing_field_without_losing_gold(self):
        poller = self.poller()
        poller.request()
        with patch('src.client_account_reader.read_account', return_value=dict(gold=0)):
            self.assertFalse(poller.poll())
        self.assertTrue(poller.pending)
        self.assertEqual(self.store.dashboard('a')['account']['gold'], 0)

    def test_result_requests_background_refresh_without_reading_on_action_thread(self):
        service = StatisticsService(self.path.parent, self.path.parent/'Hearthstone.exe', 'deck',
                                    database=self.path, since=100, notify=Mock())
        event = dict(match_key='one', started_epoch=101, started_at='2026-12-01T10:00:00+00:00',
                     hero_class='MAGE', mode='wild', opponent_class='MAGE', result='win')
        service.journal = Mock()
        service.journal.poll.return_value = [event]
        with patch('src.client_account_reader.read_account') as read:
            service.poll()
            service.poll()
            read.assert_not_called()
        self.assertEqual(service.account.generation, 1)
        self.assertTrue(service.account.followup)
        self.assertEqual(service.store.dashboard()['games'], 1)
        service.refresh_account_after_rewards()
        self.assertEqual(service.account.generation, 2)


class CachedAccountJavascriptTests(unittest.TestCase):
    def test_actual_reader_selects_global_track_and_cached_gold_without_network_or_input(self):
        from src.client_account_reader import SOURCE
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is not installed')
        harness = r'''
const vm=require('node:vm'),assert=require('node:assert/strict');
const source=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
function exercise(settings={}){
 const zero={isNull:()=>true};
 const classes={};
 const type=n=>classes[n]??=( {name:n,isNull:()=>false} );
 const text=s=>({isNull:()=>false,readUtf8String:()=>s});
 const box=n=>({isNull:()=>false,readS32:()=>n,readU8:()=>n?1:0,readS64:()=>({toString:()=>String(n)})});
 const obj=n=>({cls:type(n),isNull:()=>false});
 const memory=()=>{const slots=new Map();let value=zero,n=0;return {
   isNull:()=>false,readPointer:()=>value,writePointer:v=>{value=v;},
   writeU8:v=>{n=v;},readU8:()=>n,
   add:i=>({writePointer:v=>slots.set(i,v)}),slots};};
 const locator=obj('ServiceLocator'),currency=obj('CurrencyManager'),caches=obj('Caches'),cache=obj('CurrencyCache'),
       mgr=obj('RewardTrackManager'),tracks=obj('Tracks'),track=obj('RewardTrack'),model=obj('RewardTrackDataModel');
 let callback,sent,detaches=0;
 const ctx={Process:{pointerSize:8,getModuleByName:()=>({getExportByName:n=>n})},
  Memory:{alloc:memory,allocUtf8String:text},ptr:()=>zero,
  NativeCallback:function(fn){return fn;},setTimeout:()=>{},
  installMainThreadCallback:fn=>{callback=fn;},armMainThreadCallback:()=>{},disarmMainThreadCallback:()=>{},
  send:value=>{sent=value;},NativeFunction:function(name){return (...args)=>{
   switch(name){
    case 'mono_get_root_domain':case 'mono_thread_attach':return obj('Domain');
    case 'mono_thread_detach':detaches++;return;
    case 'mono_assembly_foreach':args[0](text('Assembly-CSharp'));args[0](text('Blizzard.T5.ServiceLocator.dll'));return;
    case 'mono_assembly_get_image':case 'mono_image_get_name':return args[0];
    case 'mono_class_from_name':return type(args[2].readUtf8String());
    case 'mono_object_get_class':return args[0].cls;
    case 'mono_class_get_type':case 'mono_type_get_object':return args.at(-1);
    case 'mono_object_unbox':return args[0];
    case 'mono_class_get_method_from_name':return {name:args[1].readUtf8String(),type:args[0],isNull:()=>false};
    case 'mono_class_get_field_from_name':return {name:args[1].readUtf8String(),type:args[0],isNull:()=>false};
    case 'mono_class_get_nested_types':if(args[1].readU8())return zero;args[1].writeU8(1);return type('RewardTrackType');
    case 'mono_class_get_name':return text(args[0].name);
    case 'mono_field_get_value_object':{
     const field=args[1].name;
     if(field==='m_currencyCaches')return caches;
     if(field==='m_rewardTrackEntries')return tracks;
     if(field==='GOLD')return box(1);
     if(field==='GLOBAL')return box(1);
     throw Error('Unexpected field '+field);
    }
    case 'mono_runtime_invoke':{
     const [method,instance,values]=args,n=method.name;
     if(n==='get_CurrentServiceLocator')return locator;
     if(n==='Get'&&method.type.name==='ServiceLocator'){
      assert.equal(values.slots.get(0).name,'CurrencyManager');assert.equal(values.slots.get(8).readU8(),0);return currency;
     }
     if(n==='Get'&&method.type.name==='RewardTrackManager')return mgr;
     if(n==='get_Item'){
      assert.equal(values.slots.get(0).readS32(),1,'Wrong currency or reward track');
      if(instance===caches)return cache;if(instance===tracks)return track;
     }
     if(n==='IsCached')return box(!settings.uncached);
     if(n==='IsBalanceAvailable')return box(!settings.unavailable);
     if(n==='get_Amount')return box(settings.gold??1250);
     if(n==='get_HasReceivedRewardTracksFromServer')return box(!settings.noTracks);
     if(n==='get_TrackDataModel')return model;
     if(n==='get_RewardTrackId')return box(settings.trackId??78);
     if(n==='get_Level')return box(settings.level??105);
     throw Error('Unexpected getter or mutating call '+n);
    }
    default:throw Error('Unexpected native call '+name);
   }
  };}};
 vm.runInNewContext(source,ctx);assert.equal(detaches,1);callback();assert(sent&&!sent.error,JSON.stringify(sent));return sent.account;
}
let result=exercise();assert.equal(result.gold,1250);assert.equal(result.pass_level,105);
assert.equal(exercise({gold:0}).gold,0);
result=exercise({uncached:true});assert.equal(result.gold,undefined);assert(result.errors.gold);assert.equal(result.pass_level,105);
result=exercise({unavailable:true});assert.equal(result.gold,undefined);assert(result.errors.gold);
result=exercise({noTracks:true});assert.equal(result.pass_level,undefined);assert.equal(result.gold,1250);
result=exercise({trackId:0});assert.equal(result.pass_level,undefined);assert(result.errors.pass_level);
result=exercise({level:1,trackId:79});assert.equal(result.pass_level,1);assert.equal(result.track_id,79);
'''
        result = subprocess.run([node, '-e', harness], input=json.dumps(SOURCE), text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)


class CacheTransportTests(unittest.TestCase):
    def test_binding_mismatch_does_not_attach(self):
        from src.client_cache_reader import read_client_cache
        with patch('psutil.Process') as process, patch('frida.attach') as attach:
            process.return_value.exe.return_value = str(Path('other.exe').resolve())
            with self.assertRaisesRegex(ValueError, 'binding mismatch'):
                read_client_cache(123, Path('Hearthstone.exe').resolve(), '')
            attach.assert_not_called()

    def test_cache_error_detaches_and_does_not_turn_into_empty_success(self):
        from src.client_cache_reader import read_client_cache
        executable = str(Path('Hearthstone.exe').resolve())
        session = Mock()
        script = session.create_script.return_value
        def loaded():
            script.on.call_args.args[1]({'type': 'send', 'payload': {'error': 'not_ready'}}, None)
        script.load.side_effect = loaded
        with patch('psutil.Process') as process, patch('frida.attach', return_value=session), \
                patch('src.main_thread_bridge.bind_main_thread_source', return_value='read_only'):
            process.return_value.exe.return_value = executable
            with self.assertRaisesRegex(RuntimeError, 'not_ready'):
                read_client_cache(123, executable, '')
        session.detach.assert_called_once_with()

    def test_deadline_detaches_without_waiting_for_a_game_action(self):
        from src.client_cache_reader import read_client_cache
        executable = str(Path('Hearthstone.exe').resolve())
        session = Mock()
        with patch('psutil.Process') as process, patch('frida.attach', return_value=session), \
                patch('src.main_thread_bridge.bind_main_thread_source', return_value='read_only'), \
                patch('src.client_cache_reader.Event') as event:
            process.return_value.exe.return_value = executable
            event.return_value.wait.return_value = False
            with self.assertRaises(TimeoutError):
                read_client_cache(123, executable, '')
            event.return_value.wait.assert_called_once_with(5)
        session.detach.assert_called_once_with()
