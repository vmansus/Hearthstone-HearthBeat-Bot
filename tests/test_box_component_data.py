import base64
import json
import unittest
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from src.box_component_data import (
    action_text, decode_callback, BoxDataUnavailable, BoxComponentCapture,
)
from src.daily_schedule import DailyWindow


class ComponentDataTests(unittest.TestCase):
    def packet(self,action):
        return {'status':2,'data':[action]}

    def test_live_callback_encoding(self):
        packet=self.packet({'actionName':'replace','card':[{'ZONE_POSITION':2}]})
        encoded=base64.b64encode(json.dumps(packet).encode()).decode()
        script=f"window.onUpdateLadderActionRecommend(new TextDecoder('utf-8').decode(Uint8Array.from(atob('{encoded}'), c => c.charCodeAt(0))));"
        self.assertEqual(action_text(decode_callback(script)),'替换2号位卡牌')

    def test_keep_all(self):
        self.assertEqual(action_text(self.packet({'actionName':'replace','card':[]})),
                         '保留全部卡牌')

    def test_attack_enemy_hero(self):
        action={'actionName':'minion_attack','card':{'ZONE_POSITION':3},
                'opp-target-hero':{'cardId':'hero'}}
        self.assertEqual(action_text(self.packet(action)),
                         '操作3号位随从攻击\n目标是对方英雄')

    def test_reference_a_uses_first_item(self):
        packet=self.packet({'actionName':'end_turn'})
        packet['data'].append({'actionName':'play_minion','card':{'ZONE_POSITION':9}})
        self.assertEqual(action_text(packet),'结束回合')

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(BoxDataUnavailable):
            action_text(self.packet({'actionName':'unknown'}))

    def test_all_day_remains_active_across_midnight(self):
        window=DailyWindow('00:00','00:00')
        first=window.active_key(datetime(2026,12,5,23,59))
        self.assertIsNotNone(first)
        self.assertEqual(first,window.active_key(datetime(2026,12,6,0,1)))

    def test_rejects_packets_from_previous_match_and_accepts_current_round(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'packet.json'
            packet={'game_pid':123,'match_id':'old','received_at':time.time(),
                    'sequence':5,'payload':{'status':2,'turnNum':99,'optionId':17,
                                          'data':[{'actionName':'end_turn'}]}}
            path.write_text(json.dumps(packet),encoding='utf8')
            capture=BoxComponentCapture(path,123,folder,lambda:'window')
            capture.matches=SimpleNamespace(snapshot=lambda:SimpleNamespace(
                match_id='current',turn=7,phase='player_turn',option_id=17))
            with self.assertRaisesRegex(BoxDataUnavailable,'match_mismatch'):
                capture.capture()
            packet['match_id']='current'
            path.write_text(json.dumps(packet),encoding='utf8')
            frame=capture.capture()
            self.assertEqual(frame.instruction,'结束回合')
            self.assertIsNone(frame.pixels)
            packet['received_at']=time.time()-30
            path.write_text(json.dumps(packet),encoding='utf8')
            self.assertEqual(capture.capture().instruction,'结束回合')
            packet['payload']['optionId']=16
            path.write_text(json.dumps(packet),encoding='utf8')
            with self.assertRaisesRegex(BoxDataUnavailable,'option_mismatch'):
                capture.capture()
