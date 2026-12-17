"""Deterministic recommendation grammar; never guesses key digits."""

import re
import time
import uuid

from src.recommendation_models import ActionKind, ProposedAction, SlotRef


class RecommendationParseError(ValueError):
    pass


class RecommendationParser:
    _mulligan = re.compile(r"^替换([1-9]\d*)号位卡牌$")
    _keep_all = "保留全部卡牌"
    _play = re.compile(r"^打出([1-9]\d*)号位(随从|法术|武器|地标|英雄)$")
    _deck_action = re.compile(r"^(交易|锻造|铸造|预备)([1-9]\d*)号位卡牌$")
    _board_ability = re.compile(r'^(操作|发射)([1-9]\d*)号位(泰坦|星舰|卡牌)$')
    _choice_identity = re.compile(r'^选择卡牌ID:([A-Za-z0-9_]+)$')
    _destination = re.compile(r"^放置于(我方|对方)([1-9]\d*)号位$")
    _minion_attack = re.compile(r"^操作([1-9]\d*)号位随从攻击$")
    _hero_attack = re.compile(r"^操作我方英雄攻击$")
    _target = re.compile(r"^目标是(?:对方|敌方)([1-9]\d*)号位$")
    _friendly_hand_target = re.compile(
        r"^目标是(?:己方|我方)([1-9]\d*)号位$")
    _explicit_hand_target = re.compile(r'^目标是(?:己方|我方)([1-9]\d*)号位手牌$')
    _explicit_board_target = re.compile(r'^目标是(己方|我方|对方|敌方)([1-9]\d*)号位(随从|地标)$')
    _enemy_hero_targets = {"目标是对方英雄", "目标是敌方英雄"}
    _location = re.compile(r"^操作([1-9]\d*)号位地标$")
    _discover = re.compile(r"^选择(?:我方|对方)([1-9]\d*)号位卡牌$")
    _reference_a_headers = {"打法参考A", "打法参考Ａ"}
    _reference_b_headers = {"打法参考B", "打法参考Ｂ"}

    @classmethod
    def normalize_action_text(cls, text):
        parser = cls()
        lines = parser._reference_a_lines(text or "")
        retained = [
            line for line in lines
            if parser._is_action_line(line)
            or parser._is_destination_line(line)
            or parser._target.fullmatch(line)
            or parser._friendly_hand_target.fullmatch(line)
            or line in parser._enemy_hero_targets
            or "目标" in line
            or line.startswith('子选项卡牌ID:')
        ]
        return "\n".join(retained)

    def parse(self, ocr, turn_number, log_revision):
        action_text = self.normalize_action_text(ocr.normalized_text)
        lines = self._lines(action_text)
        if not lines:
            raise RecommendationParseError("empty_recommendation")
        action_lines = [line for line in lines if self._is_action_line(line)]
        if self._keep_all in action_lines:
            if len(action_lines) != 1:
                raise RecommendationParseError("ambiguous_actions")
            return self._build(
                ocr, turn_number, log_revision,
                ActionKind.MULLIGAN, mulligan_slots=())
        mulligans = [self._mulligan.fullmatch(line) for line in action_lines]
        if action_lines and all(match is not None for match in mulligans):
            slots = tuple(sorted({int(match.group(1)) for match in mulligans}))
            return self._build(ocr, turn_number, log_revision,
                               ActionKind.MULLIGAN, mulligan_slots=slots)
        if len(action_lines) != 1:
            raise RecommendationParseError("ambiguous_actions")
        primary = action_lines[0]

        choice=self._choice_identity.fullmatch(primary)
        if choice:
            self._reject_target_lines(lines)
            return self._build(ocr,turn_number,log_revision,ActionKind.CHOOSE_CARD_ID,
                choice_card_id=choice[1])
        ability=self._board_ability.fullmatch(primary)
        if ability:
            return self._build(ocr,turn_number,log_revision,ActionKind.USE_BOARD_ABILITY,
                source=SlotRef('board_slot','friendly',int(ability[2])),
                special_mode={'泰坦':'titan_power','星舰':'launch_starship','卡牌':'common_action'}[ability[3]],
                target=self._character_target(lines,'unreadable_ability_target'))

        deck_action=self._deck_action.fullmatch(primary)
        if deck_action:
            self._reject_target_lines(lines)
            return self._build(ocr,turn_number,log_revision,ActionKind.HAND_TO_DECK,
                source=SlotRef('hand_slot','friendly',int(deck_action[2])),
                special_mode={'交易':'trade','锻造':'forge','铸造':'forge','预备':'prepare'}[deck_action[1]])

        play = self._play.fullmatch(primary)
        if play:
            slot = int(play.group(1))
            card_type = {"随从": "MINION", "法术": "SPELL",
                         "武器": "WEAPON", "地标": "LOCATION",
                         "英雄": "HERO"}[play.group(2)]
            target = None
            if card_type == "SPELL":
                target=self._character_target(lines,'unsupported_spell_target')
            elif card_type == "MINION":
                target=self._character_target(lines,'unreadable_minion_target')
            else:
                self._reject_target_lines(lines)
            destinations = [self._destination.fullmatch(line) for line in lines
                            if self._is_destination_line(line)]
            if len(destinations) > 1:
                raise RecommendationParseError("ambiguous_destination")
            if destinations and destinations[0] is None:
                raise RecommendationParseError("unreadable_destination")
            destination = (SlotRef("board_slot", "friendly" if destinations[0][1]=='我方' else 'enemy',
                                   int(destinations[0].group(2)))
                           if destinations else None)
            return self._build(
                ocr, turn_number, log_revision, ActionKind.PLAY_CARD,
                source=SlotRef("hand_slot", "friendly", slot),
                destination=destination,
                target=target,
                card_type=card_type)

        if primary == "使用英雄技能":
            target=self._character_target(lines,'unreadable_hero_power_target')
            return self._build(
                ocr, turn_number, log_revision, ActionKind.USE_HERO_POWER,
                source=SlotRef("hero_power", "friendly"),target=target)

        discover = self._discover.fullmatch(primary)
        if discover:
            self._reject_target_lines(lines)
            return self._build(
                ocr, turn_number, log_revision, ActionKind.CHOOSE_DISCOVER,
                source=SlotRef("discover_slot", "friendly",
                               int(discover.group(1))))

        attack = self._minion_attack.fullmatch(primary)
        hero_attack = self._hero_attack.fullmatch(primary)
        if attack or hero_attack:
            targets = [self._target.fullmatch(line) for line in lines]
            targets = [match for match in targets if match]
            targets.extend(
                line for line in lines if line in self._enemy_hero_targets)
            if len(targets) != 1:
                raise RecommendationParseError("attack_target_required")
            source = (SlotRef("board_slot", "friendly", int(attack.group(1)))
                      if attack else SlotRef("hero", "friendly"))
            target = (SlotRef("hero", "enemy")
                      if targets[0] in self._enemy_hero_targets
                      else SlotRef("board_slot", "enemy",
                                   int(targets[0].group(1))))
            return self._build(
                ocr, turn_number, log_revision, ActionKind.ATTACK,
                source=source, target=target)

        location = self._location.fullmatch(primary)
        if location:
            target=self._character_target(lines,'unreadable_location_target')
            return self._build(
                ocr, turn_number, log_revision, ActionKind.USE_LOCATION,
                source=SlotRef("board_slot", "friendly",
                               int(location.group(1))),target=target)

        if primary == "结束回合":
            self._reject_target_lines(lines)
            return self._build(
                ocr, turn_number, log_revision, ActionKind.END_TURN)
        raise RecommendationParseError("unsupported_recommendation")

    @staticmethod
    def _is_destination_line(line):
        # Retain recognizable but incomplete position instructions so the
        # action is retried instead of silently choosing a default position.
        return line.startswith("放置") or line[1:3] == "置于"

    def _lines(self, text):
        translation = str.maketrans("０１２３４５６７８９", "0123456789")
        return [line.strip().translate(translation) for line in text.splitlines()
                if line.strip()]

    def _reference_a_lines(self, text):
        lines = self._lines(text)
        has_reference_a = any(
            line in self._reference_a_headers for line in lines)
        retained = []
        reading_a = not has_reference_a
        for line in lines:
            if line in self._reference_a_headers:
                reading_a = True
                continue
            if line in self._reference_b_headers:
                if reading_a:
                    break
                continue
            if reading_a:
                retained.append(line)
        return retained

    def _is_action_line(self, line):
        return bool(self._mulligan.fullmatch(line) or self._play.fullmatch(line) or self._deck_action.fullmatch(line)
                    or self._board_ability.fullmatch(line) or self._choice_identity.fullmatch(line)
                    or self._minion_attack.fullmatch(line)
                    or self._hero_attack.fullmatch(line)
                    or self._location.fullmatch(line)
                    or self._discover.fullmatch(line)
                    or line in {
                        self._keep_all, "使用英雄技能", "结束回合"})

    def _character_target(self,lines,error_code):
        target_lines=[line for line in lines if '目标' in line]
        if len(target_lines)>1:raise RecommendationParseError('ambiguous_target')
        if not target_lines:return None
        line=target_lines[0]
        if line in self._enemy_hero_targets:return SlotRef('hero','enemy')
        if line in ('目标是我方英雄','目标是己方英雄'):return SlotRef('hero','friendly')
        if match:=self._explicit_hand_target.fullmatch(line):return SlotRef('hand_slot','friendly',int(match[1]))
        if match:=self._explicit_board_target.fullmatch(line):
            return SlotRef('minion_slot' if match[3]=='随从' else 'location_slot',
                'friendly' if match[1] in ('己方','我方') else 'enemy',int(match[2]))
        if match:=self._target.fullmatch(line):return SlotRef('board_slot','enemy',int(match[1]))
        if match:=self._friendly_hand_target.fullmatch(line):return SlotRef('board_slot','friendly',int(match[1]))
        raise RecommendationParseError(error_code)

    @staticmethod
    def _reject_target_lines(lines):
        if any("目标" in line for line in lines):
            raise RecommendationParseError("targeted_action_unsupported")

    @staticmethod
    def _build(ocr, turn_number, log_revision, action, **kwargs):
        action_text = RecommendationParser.normalize_action_text(
            ocr.normalized_text)
        suboptions=[line.split(':',1)[1] for line in action_text.splitlines() if line.startswith('子选项卡牌ID:')]
        if len(suboptions)>1 or any(not re.fullmatch(r'[A-Za-z0-9_]+',value) for value in suboptions):
            raise RecommendationParseError('invalid_suboption_identity')
        if suboptions:kwargs['sub_option_card_id']=suboptions[0]
        return ProposedAction(
            action_id=f"action-{uuid.uuid4()}", frame_id=ocr.frame_id,
            created_at=time.time(), turn_number=turn_number,
            log_revision=log_revision, raw_instruction=action_text,
            normalized_instruction=action_text, action=action,
            ocr_confidence=ocr.confidence, semantic_confidence=1.0,
            component_action=getattr(ocr,'component_action',None),
            **kwargs)
