import unittest
from types import SimpleNamespace

from log_op import LOG_LINE_PLAYER_ID, LOG_LINE_TAG_CHANGE
from log_state import LogState, PlayerEntity, GameEntity, update_state


class PlayerIdentityTests(unittest.TestCase):
    def test_name_tag_targets_local_player_after_heuristic_was_wrong(self):
        state = LogState()
        state.add_player_entity("2", "1", PlayerEntity())
        state.add_player_entity("3", "2", PlayerEntity())
        state.my_player_id, state.oppo_player_id = "2", "1"
        for player, name in (("1", "Test#1234"),
                             ("2", "UNKNOWN HUMAN PLAYER")):
            update_state(state, SimpleNamespace(
                line_type=LOG_LINE_PLAYER_ID,
                info_dict={"player": player, "name": name}))
        update_state(state, SimpleNamespace(
            line_type=LOG_LINE_TAG_CHANGE,
            info_dict={"entity": "Test#1234", "tag": "CURRENT_PLAYER", "value": "1"}))
        self.assertEqual(state.my_player_id, "1")
        self.assertEqual(state.my_entity.query_tag("CURRENT_PLAYER"), "1")
        self.assertNotEqual(state.oppo_entity.query_tag("CURRENT_PLAYER"), "1")

    def test_named_player_entity_can_be_above_three(self):
        state=LogState();state.set_game_entity('1',GameEntity())
        state.add_player_entity('17','8',PlayerEntity());state.add_player_entity('25','12',PlayerEntity())
        state.my_player_id='8';state.sync_opponent_identity();state.player_names={'8':'Local#1','12':'Opponent#2'}
        self.assertTrue(update_state(state,SimpleNamespace(line_type=LOG_LINE_TAG_CHANGE,
            info_dict={'entity':'Local#1','tag':'CURRENT_PLAYER','value':'1'})))
        self.assertEqual(state.entity_dict['17'].query_tag('CURRENT_PLAYER'),'1')
        self.assertEqual(state.oppo_player_id,'12');self.assertTrue(state.snapshot_ready)

    def test_battlegrounds_history_is_not_a_two_player_snapshot(self):
        state=LogState();state.set_game_entity('1',GameEntity())
        for player in range(1,9):state.add_player_entity(str(player+10),str(player),PlayerEntity())
        state.my_player_id='8';state.sync_opponent_identity();state.player_names={'8':'Local#1'}
        self.assertTrue(update_state(state,SimpleNamespace(line_type=LOG_LINE_TAG_CHANGE,
            info_dict={'entity':'Local#1','tag':'CURRENT_PLAYER','value':'1'})))
        self.assertEqual(state.entity_dict['18'].query_tag('CURRENT_PLAYER'),'1')
        self.assertEqual(state.oppo_player_id,'0');self.assertFalse(state.snapshot_ready)

    def test_unregistered_named_player_does_not_write_an_entity(self):
        state=LogState();state.player_names={'8':'Local#1'}
        self.assertFalse(update_state(state,SimpleNamespace(line_type=LOG_LINE_TAG_CHANGE,
            info_dict={'entity':'Local#1','tag':'CURRENT_PLAYER','value':'1'})))
        self.assertEqual(state.entity_dict,{})


if __name__ == "__main__":
    unittest.main()
