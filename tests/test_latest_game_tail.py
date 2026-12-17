import tempfile,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from pathlib import Path
from src.log_tail import LogTail,latest_game_offset

HEADER=b'D 12:00:00.0000001 GameState.DebugPrintPower() -     CREATE_GAME\r\n'


class LatestGameTailTests(unittest.TestCase):
 def test_old_history_is_skipped_and_exact_byte_offset_is_preserved(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'Power.log';old=HEADER+('旧记录\n'*1000).encode()
   path.write_bytes(old+HEADER+b'current\n')
   self.assertEqual(latest_game_offset(path,41),len(old))
   tail=LogTail(lambda:path,latest_game_only=True)
   rows=tail.poll();self.assertEqual(rows[0].start,len(old));self.assertEqual(rows[-1].text,'current')
   with path.open('ab') as f:f.write(b'next\n')
   self.assertEqual([r.text for r in tail.poll()],['next'])
 def test_partial_header_is_not_selected_until_complete(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'Power.log';path.write_bytes(HEADER+b'old\n'+HEADER[:-1])
   self.assertEqual(latest_game_offset(path,23),0)
   tail=LogTail(lambda:path,latest_game_only=True);tail.poll()
   with path.open('ab') as f:f.write(b'\nnew\n')
   self.assertIn('CREATE_GAME',tail.poll()[0].text)
 def test_generic_history_reader_keeps_all_games(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'Power.log';path.write_bytes(HEADER+b'old\n'+HEADER+b'new\n')
   self.assertIn('old',[r.text for r in LogTail(lambda:path).poll()])
 def test_truncation_resets_to_latest_complete_game(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'Power.log';path.write_bytes(HEADER+b'old\n'*100)
   tail=LogTail(lambda:path,latest_game_only=True);tail.poll()
   path.write_bytes(HEADER+b'new\n')
   self.assertEqual(tail.poll()[-1].text,'new')

 def test_displayed_identity_reader_skips_old_history_and_preserves_absolute_offsets(self):
  from src.game_state.displayed_match import DisplayedMatchReader
  with tempfile.TemporaryDirectory() as directory:
   session=Path(directory)/'Hearthstone_2026_12_01_12_00_00';session.mkdir()
   create=b'D 12:00:00.0000001 PowerTaskList.DebugPrintPower() - CREATE_GAME\n'
   turn=b'D 12:00:00.0000001 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=NUM_TURNS_IN_PLAY value=2\n'
   old=HEADER+b'old history\n'*1000
   raw=old+HEADER+create+turn;(session/'Power.log').write_bytes(raw)
   reader=DisplayedMatchReader(directory)
   with patch.object(reader,'_read_line',wraps=reader._read_line) as read:
    snapshot=reader.snapshot(identity_only=True)
   self.assertEqual(read.call_count,3)
   self.assertEqual(snapshot.match_id,str(len(old)+len(HEADER)+len(create)))
   self.assertEqual(snapshot.turn,2)


class AdoptedResultTests(unittest.TestCase):
 def test_starting_on_old_result_does_not_report_a_new_win(self):
  import FSM_action as fsm
  entity=Mock();entity.query_tag.return_value='WON'
  with patch.object(fsm,'log_state',NS(game_generation=7,my_entity=entity)),patch.object(fsm,'_live_battle_generation',None), \
       patch.object(fsm,'win_count',4),patch.object(fsm,'quitting_flag',False),patch.object(fsm,'print_out'), \
       patch.object(fsm,'run_automatic_battle_step',return_value=fsm.FSM_QUITTING_BATTLE),patch.object(fsm,'info_print') as info:
   self.assertEqual(fsm.Battling(),fsm.FSM_QUITTING_BATTLE)
   self.assertEqual(fsm.win_count,4);entity.query_tag.assert_not_called()
   self.assertIn('上一局',info.call_args[0][0])
 def test_observed_live_game_still_reports_its_result(self):
  import FSM_action as fsm
  entity=Mock();entity.query_tag.return_value='WON'
  with patch.object(fsm,'log_state',NS(game_generation=7,my_entity=entity)),patch.object(fsm,'_live_battle_generation',7), \
       patch.object(fsm,'win_count',4),patch.object(fsm,'quitting_flag',False),patch.object(fsm,'print_out'), \
       patch.object(fsm,'run_automatic_battle_step',return_value=fsm.FSM_QUITTING_BATTLE),patch.object(fsm,'info_print'):
   self.assertEqual(fsm.Battling(),fsm.FSM_QUITTING_BATTLE);self.assertEqual(fsm.win_count,5)
