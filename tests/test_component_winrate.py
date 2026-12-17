import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from src.component_winrate import ComponentWinrateMonitor,make_winrate_packet,winrate_path
from src.component_packet_store import PacketPublisher
from src.auto_concede import AutoConcede

class ComponentWinrateTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.path=Path(self.temp.name)/'box-component-10.json';self.now=100.
  self.match=NS(session_id='client_session:reader_uuid',match_id='match1',turn=4)
  self.reader=NS(snapshot=lambda **_:self.match,finished=False)
  self.monitor=ComponentWinrateMonitor(self.path,10,'unused',matches=self.reader,clock=lambda:self.now,wall_time=lambda:self.now,max_age=15)
  self.health=dict(game_pid=10,box_pid=20,connected=True,updated_at=100.)
  self.packet=make_winrate_packet(dict(myWinRate=7.92,myPlayer=dict(name='Me#123'),oppPlayer=dict(name='Other#456')),self.match,10,20,1,'Me','Other',now=100.)
  self.publish()
 def publish(self):
  PacketPublisher(self.path.with_suffix('.health.json')).publish(self.health)
  PacketPublisher(winrate_path(self.path)).publish(self.packet)
 def test_reads_direct_value_and_confirms_threshold_without_ocr(self):
  flow=AutoConcede();flow.bind(1)
  self.assertEqual(self.monitor.sample(),7);self.assertFalse(flow.observe(7,8))
  self.now+=.3;self.assertTrue(flow.observe(self.monitor.sample(),8))
  self.assertEqual(self.monitor.last_raw_value,7.92)
 def test_rejects_other_client_box_match_or_log_session(self):
  for field,value in [('game_pid',11),('box_pid',21),('match_id','old'),('log_session','old'),('identity_verified',False),('source','other')]:
   with self.subTest(field=field):
    before=self.packet[field];self.packet[field]=value;self.publish();self.now+=.3
    self.assertIsNone(self.monitor.sample());self.packet[field]=before
 def test_rejects_expired_future_and_disconnected_data(self):
  for timestamp in (80.,102.):
   self.packet['received_at']=timestamp;self.publish();self.now+=.3;self.assertIsNone(self.monitor.sample())
  self.packet['received_at']=self.now;self.health['connected']=False;self.publish();self.now+=.3
  self.assertIsNone(self.monitor.sample())
 def test_finished_and_mulligan_matches_never_use_winrate(self):
  self.reader.finished=True;self.assertIsNone(self.monitor.sample())
  self.reader.finished=False;self.match.turn=0;self.now+=.3;self.assertIsNone(self.monitor.sample())
 def test_wrong_player_or_nonfinite_values_are_not_published(self):
  for raw in (True,float('nan'),float('inf'),-1,101,'7'):
   with self.subTest(raw=raw),self.assertRaises(ValueError):
    make_winrate_packet(dict(myWinRate=raw,myPlayer=dict(name='Me')),self.match,10,20,1,'Me')
  with self.assertRaises(ValueError):
   make_winrate_packet(dict(myWinRate=7,myPlayer=dict(name='Other')),self.match,10,20,1,'Me')
 def test_missing_stream_does_not_fall_back_to_ocr(self):
  winrate_path(self.path).unlink();self.assertIsNone(self.monitor.sample())
