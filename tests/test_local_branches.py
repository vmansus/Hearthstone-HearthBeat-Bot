import unittest
from unittest.mock import Mock

from src.box_component_data import BoxDataUnavailable
from src.local_branches import BranchTargets
from src.native_decision import NativePolicy, ability_plan, model_id


class LocalBranches(unittest.TestCase):
    def test_planned_target_and_transient_miss(self):
        from src.flow.recommendation_flow import RecommendationFlow
        from src.window_geometry import WindowUnavailable

        state = Mock(is_my_turn=True, game_num_turns_in_play=21)
        capture = Mock(uses_planned_choices=True)
        clock = Mock(return_value=3)
        flow = RecommendationFlow(
            capture, None, None, lambda: (state, 1), None, None, None, clock=clock
        )
        p = Mock(
            structured=True,
            selections=["427"],
            selection_step=1,
            targets=["46"],
            target_step=0,
        )
        flow.special_actions = Mock(pending=p)
        miss = WindowUnavailable("虚拟鼠标未命中目标实体 5，未发送点击")
        miss.input_sent = False
        flow.special_actions.advance.side_effect = miss
        self.assertEqual(
            flow.run_player_turn_step().diagnostics, "client_animation_pending"
        )
        flow.run_player_turn_step()
        flow.special_actions.advance.assert_called_once_with(state, None)
        capture.capture.assert_not_called()
        clock.return_value = 5
        self.assertEqual(flow.run_player_turn_step().status, "retry")
        p.target_step = 1
        flow.special_actions.advance.side_effect = None
        flow.run_player_turn_step()
        capture.capture.assert_called_once()

    def test_wrath(self):
        r = BranchTargets()
        for row in (
            "id=60",
            "option 1 entity=[id=171] error=NONE",
            "subOption 0 entity=[id=172 cardId=EX1_154a] error=NONE",
            "target 0 entity=[id=46] error=NONE",
            "target 1 entity=[id=63] error=INVALID",
            "subOption 1 entity=[id=173 cardId=EX1_154b] error=NONE",
            "target 0 entity=[id=63] error=NONE",
        ):
            r.read(row)
        ui = {
            "option_id": 60,
            "options": [
                {
                    "entity_id": "171",
                    "error": "NONE",
                    "subs": [{"entity_id": x, "error": "NONE"} for x in ("172", "173")],
                }
            ],
        }
        subs = r.enrich(ui)["options"][0]["subs"]
        self.assertEqual([s["targets"] for s in subs], [["46"], ["63"]])
        self.assertNotIn("targets", ui["options"][0]["subs"][0])
        r.read("id=61")
        with self.assertRaises(BoxDataUnavailable):
            r.enrich(ui)
        with self.assertRaises(BoxDataUnavailable):
            r.enrich(dict(ui, option_id=61))

    def test_activation(self):
        req = {
            "optionId": 103,
            "own": {"hero": {"id": "1", "card": "A"}, "board": []},
            "enemy": {
                "hero": {"id": "2", "card": "B"},
                "board": [{"id": "5", "card": "C"}],
            },
        }
        src = {"card": {"entityId": "306"}}
        branches = [{"entity_id": "310", "card_id": "BE_017t6", "targets": ["5"]}]
        e = Mock()
        e.request.side_effect = [
            {"kind": "choice", "selected": [x]} for x in ("310", "5", "310", "2")
        ]
        plan = ability_plan(e, req, src, branches)
        self.assertEqual(plan["subOption"]["cardId"], "BE_017t6")
        self.assertEqual(plan["opp-target"]["entityId"], "5")
        with self.assertRaisesRegex(ValueError, "ability_choice_mismatch"):
            ability_plan(e, req, src, branches)

    def test_rewind_retains_only_prior_turn_plays(self):
        from types import SimpleNamespace as NS
        from src.game_state.record_reducer import apply_record, RESET_GAME
        state=NS(game_num_turns_in_play=9,revision=0,begin_timeline_reset=Mock(),
                 card_plays=[(1,'1','TLC_EVENT_400'),(9,'1','REMOVED')])
        apply_record(state,NS(line_type=RESET_GAME,info_dict={}),{},'')
        self.assertEqual(state.card_plays,[(1,'1','TLC_EVENT_400')])

    def test_confirmed_discovery_uses_matching_public_offer_and_skips_hidden_cards(self):
        from types import SimpleNamespace as NS
        from src.game_state.power_records import parse_power_record
        from src.game_state.record_reducer import apply_record
        header = "D 11:01:22.9863879 GameState.DebugPrintEntitiesChosen() -   Entities[0]="
        state = NS(revision=8, my_player_id="1", game_num_turns_in_play=18,
                   last_public_offers=(("71", "GIL_188"), ("72", "RLK_654")))
        self.assertIsNone(parse_power_record(header + "[id=71 zone=SETASIDE zonePos=0 cardId= player=2]"))
        self.assertIsNone(parse_power_record(header + "[id=71 zone=HAND zonePos=0 cardId=GIL_188 player=1]"))
        row = parse_power_record(header + "[id=71 zone=SETASIDE zonePos=0 cardId=GIL_188 player=1]")
        apply_record(state, NS(line_type=row.kind, info_dict=row.fields), {}, "")
        self.assertEqual(state.resolved_picks, [(8,18,"71","GIL_188",(("71","GIL_188"),("72","RLK_654")))])
        self.assertEqual(state.last_public_offers, ())

    def test_deck_evidence_uses_first_reveal_not_transformed_or_generated_cards(self):
        from types import SimpleNamespace as NS
        from src.game_state.record_reducer import apply_record, k
        state = NS(revision=0, game_num_turns_in_play=2, _resetting=False, game_entity_id="1",
                   opening_deck={"44"}, original_plays=[], card_plays=[],
                   entity_dict={"1":Mock(), "44":Mock(card_id=""), "45":Mock(card_id="")})
        for source in ("44", "45"):
            apply_record(state, NS(line_type=k.LOG_LINE_BLOCK_START, info_dict={
                "type":"PLAY", "card":f"[entityName=Test id={source} zone=HAND cardId= player=2]"}), {}, "")
            for card in ("FIRST","CHANGED"):
                apply_record(state, NS(line_type=k.LOG_LINE_SHOW_ENTITY, info_dict={
                    "entity":source, "card":card}), {}, "")
        self.assertEqual(state.original_plays, [(2,"44","2","FIRST")])

    def test_attack_keeps_slot_and_pre_damage_state(self):
        from types import SimpleNamespace as NS
        from src.game_state.record_reducer import apply_record, k
        target=NS(card_id="BE_999",tag_dict=dict(ZONE="PLAY",CARDTYPE="MINION",ATK="11",
                  DAMAGE="6",HEALTH="8",ZONE_POSITION="1",CONTROLLER="1"))
        state=NS(game_num_turns_in_play=11,revision=51,game_entity_id="1",_resetting=False,
                 entity_dict={"1":Mock(),"97":target},attack_targets={})
        apply_record(state,NS(line_type=k.LOG_LINE_BLOCK_START,info_dict=dict(type="ATTACK",
            card="[entityName=Test id=128 zone=PLAY zonePos=4 cardId=BE_550 player=2]",target="97")),{},"")
        target.tag_dict["DAMAGE"]="9"
        self.assertEqual(state.move_positions[51],4)
        self.assertEqual(state.attack_targets[51]["damage"],6)

    def test_forced_end_requires_unfiltered_legal_set(self):
        from src.decision_metrics import snapshot
        p=NativePolicy.__new__(NativePolicy)
        p.pending=None
        p.engine=Mock()
        p.coverage=Mock()
        p.coverage.inspect.return_value={"MISSING"}
        p.coverage.reduced_hand.return_value=None
        p.coverage.fallback.return_value={"kind":"play"}
        request=dict(matchId="sole-action",optionId="84",allowed=[{"kind":"end"}])
        self.assertEqual(p.request(request)["kind"],"end")
        self.assertEqual(p.request(request)["kind"],"end")
        self.assertEqual(snapshot("sole-action","hearthmagician")["forced_end"],1)
        p.coverage.fallback.assert_not_called()
        self.assertEqual(p.request(dict(request,allowed=[{"kind":"end"},{"kind":"play"}]))["kind"],"play")
        p.coverage.fallback.assert_called_once()

    def test_forge_keyword_only_when_distinct_from_cast(self):
        from types import SimpleNamespace as NS
        from src.live_policy import normalize_options
        state = NS(my_hero=None, my_minions=[], oppo_hero=None, oppo_minions=[],
                   my_locations=[], my_hero_power=None, my_last_mana=2,
                   my_hand_cards=[NS(entity_id=185,card_id="DEEP_027",current_cost=3)])
        ui = dict(options=[dict(type="POWER",entity_id="185",error="NONE",targets=[])])
        self.assertEqual(normalize_options(state,ui)["options"][0]["type"], "FORGE")
        state.my_last_mana=3
        self.assertEqual(normalize_options(state,ui)["options"][0]["type"], "POWER")

    def test_forge_remains_available_when_simulator_would_pass(self):
        p=NativePolicy.__new__(NativePolicy)
        p.pending=None
        p.engine=Mock()
        p.coverage=Mock()
        p.coverage.inspect.return_value=set()
        p.coverage.fallback.side_effect=lambda request,missing,preferred:preferred
        p.engine.request.return_value={"kind":"end"}
        forge={"kind":"forge","source":"185"}
        packet=dict(allowed=[{"kind":"end"},forge,{"kind":"play"}],hand=[{"id":"185"}])
        self.assertEqual(p.request(packet),forge)
        self.assertNotIn(forge,p.engine.request.call_args.args[0]["allowed"])
        self.assertEqual(len(packet["allowed"]),3)

    def test_recovery(self):
        p = NativePolicy.__new__(NativePolicy)
        p.engine = Mock()
        p.pending = None
        p.coverage = Mock()
        p.coverage.inspect.return_value = set()
        p.coverage.fallback.return_value = {"kind": "attack"}
        p.engine.request.side_effect = ValueError(
            "Exception: unmatched_legal_actions 608"
        )
        self.assertEqual(p.request({})["kind"], "attack")
        error = ValueError("SerializationException: Invalid history facts snapshot. 33")
        p.engine.request.side_effect = [error, {"kind": "play"}, error, error]
        self.assertEqual(p.request({})["kind"], "play")
        with self.assertRaises(ValueError):
            p.request({})
        self.assertEqual(p.engine.request.call_count, 5)
        self.assertEqual(model_id("CS2_101t7"), "CS2_101t")

    def test_legal_branch_after_search_error(self):
        from src.card_compatibility import CardCoverage
        from src.native_decision import model_id
        for suffix in ('2','4','7'):
            self.assertEqual(model_id('CS2_101t'+suffix),'CS2_101t')
        p = NativePolicy.__new__(NativePolicy)
        p.engine = Mock()
        p.pending = None
        p.coverage = CardCoverage.__new__(CardCoverage)
        p.coverage.inspect = lambda req:set()
        p.coverage.save = lambda:None
        p.coverage.report = {'fallbacks':[]}
        p.coverage.cards = {}
        for error in ('Exception: unmatched_legal_actions 608',
                      'SerializationException: Invalid history facts snapshot. 33'):
            p.engine.request.side_effect = ValueError(error)
            for base in ('EX1_154','AT_037'):
                legal = [dict(kind='play',source='171',target=t,choose=base+'a') for t in ('10','46')]
                req = dict(remaining=3, hand=[dict(id='171',card='CORE_'+base,cost=2)],
                           own=dict(board=[dict(id='10',card='A',maxHp=1)]),
                           enemy=dict(board=[dict(id='46',card='B',maxHp=2)]),
                           allowed=[dict(kind='end',source='',target='',choose='')]+legal)
                self.assertEqual(p.request(req),legal[1])

    def test_partial_hand_not_end(self):
        p = NativePolicy.__new__(NativePolicy)
        p.pending = None
        p.engine = Mock()
        p.engine.request.return_value = {"kind": "end"}
        p.coverage = Mock()
        p.coverage.inspect.return_value = {"BAD"}
        p.coverage.reduced_hand.return_value = {"hand": []}
        p.coverage.fallback.return_value = {"kind": "play"}
        self.assertEqual(p.request({"allowed": [{"kind": "play"}]})["kind"], "play")
        self.assertIsNone(p.estimate)
