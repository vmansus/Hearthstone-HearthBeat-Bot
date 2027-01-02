import sys

from log_op import *
from json_op import *
from strategy_entity import *
from print_info import *
import constants.constants

MY_NAME = constants.constants.YOUR_NAME


def check_name():
    global MY_NAME
    if MY_NAME == "ChangeThis#54321":
        MY_NAME = input("请输入你的炉石用户名, 例子: \"为所欲为、异灵术#54321\" (不用输入引号!)\n").strip()


class LogState:
    def __init__(self):
        self.session_id = "unknown-session"
        self.game_entity_id = 0
        self.player_id_map_dict = {}
        self.player_names = {}
        self.my_name = ""
        self.oppo_name = ""
        self.my_player_id = "0"
        self.oppo_player_id = "0"
        self.entity_dict = {}
        self.current_update_id = 0
        self.revision = 0
        self.game_generation = 0
        self.timeline_generation = 0
        self.public_moves = []
        self.move_positions = {}
        self.card_plays = []
        self.resolved_picks = []
        self.attack_targets = {}
        self.opening_deck = set()
        self.original_plays = []
        self._resetting = False
        self._reset_depth = 0
        self._full_update_entity = None
        self._full_update_id = None
        self.general_choice_id = None
        self.general_choice_player = None
        self.general_choice_indexes = set()
        self.general_choice_cards = {}
        self.general_choice_ready = False

    def __str__(self):
        res = \
            f"""GameState:
    game_entity_id: {self.game_entity_id}
    my_name: {self.my_name}
    oppo_name: {self.oppo_name}
    my_player_id: {self.my_player_id}
    oppo_player_id: {self.oppo_player_id}
    current_update_id: {self.current_update_id}
    entity_keys: {[list(self.entity_dict.keys())]}

"""
        key_list = list(self.entity_dict.keys())
        key_list.sort(key=int)

        for key in key_list:
            if key == self.game_entity_id:
                res += "GameState-"
            elif key == self.my_entity_id:
                res += "MyEntity-"
            elif key == self.oppo_entity_id:
                res += "OppoEntity-"
            res += f"[{str(key)}]\n"
            res += str(self.entity_dict[key])
            res += "\n"

        return res

    @property
    def is_end(self):
        game=self.entity_dict.get(self.game_entity_id)
        return game is not None and game.query_tag('STATE') == 'COMPLETE'

    @property
    def snapshot_ready(self):
        """A new game header can arrive before either player's identity."""
        if getattr(self,'_resetting',False):return False
        if len(self.player_id_map_dict)!=2:return False
        if self.game_entity_id not in self.entity_dict:
            return False
        if (str(self.my_player_id) in ('', '0')
                or str(self.oppo_player_id) in ('', '0')
                or self.my_player_id == self.oppo_player_id):
            return False
        mine=self.player_id_map_dict.get(self.my_player_id)
        theirs=self.player_id_map_dict.get(self.oppo_player_id)
        return (mine is not None and theirs is not None and mine != theirs
                and mine in self.entity_dict and theirs in self.entity_dict)

    @property
    def current_update_entity(self):
        return self.entity_dict[self.current_update_id]

    @property
    def game_entity(self):
        return self.entity_dict[self.game_entity_id]

    @property
    # 这不是my_player_id, 而是指代表我这个玩家的那个entity的index
    def my_entity_id(self):
        return self.player_id_map_dict.get(self.my_player_id, 0)

    @property
    def my_entity(self):
        return self.entity_dict[self.my_entity_id]

    @property
    def oppo_entity_id(self):
        return self.player_id_map_dict.get(self.oppo_player_id, 0)

    @property
    def oppo_entity(self):
        return self.entity_dict[self.oppo_entity_id]

    @property
    def is_my_turn(self):
        return self.my_entity.query_tag("CURRENT_PLAYER") == "1"

    @property
    def my_last_mana(self):
        return self.my_entity.query_tag("RESOURCES") - \
               self.my_entity.query_tag("RESOURCES_USED")

    @property
    def game_step(self):
        return self.game_entity.query_tag("STEP")

    @property
    def game_state(self):
        return self.game_entity.query_tag("STATE")

    @property
    def game_num_turns_in_play(self):
        return int(self.game_entity.query_tag("NUM_TURNS_IN_PLAY"))

    @property
    def available(self):
        return self.game_entity_id != 0

    @property
    def discover_choice_count(self):
        if (not self.general_choice_ready
                or self.general_choice_player != self.my_player_id):
            return None
        count = len(self.general_choice_indexes)
        return count if 1 <= count <= 20 and self.general_choice_indexes==set(range(count)) else None

    def clear_general_choice(self):
        self.general_choice_id = None
        self.general_choice_player = None
        self.general_choice_indexes = set()
        self.general_choice_cards = {}
        self.general_choice_ready = False

    def begin_timeline_reset(self):
        game=self.entity_dict.get(self.game_entity_id)
        self.entity_dict={self.game_entity_id:game} if game is not None else {}
        self.timeline_generation=getattr(self,'timeline_generation',0)+1
        self._resetting=True;self._reset_depth=1
        self._full_update_entity=None;self._full_update_id=None
        self.current_update_id=0;self.clear_general_choice()

    def update_full_entity(self,reference,card_id):
        if reference=='GameEntity':entity=GameEntity();entity_id=self.game_entity_id
        elif not reference.isdigit():entity=PlayerEntity();entity_id=None
        else:entity=CardEntity(card_id);entity_id=reference
        self._full_update_entity=entity;self._full_update_id=entity_id
        if entity_id is not None:self.entity_dict[entity_id]=entity;self.current_update_id=entity_id

    def update_full_tag(self,tag,value):
        entity=self._full_update_entity;entity.set_tag(tag,value)
        if tag=='ENTITY_ID':
            if self._full_update_id is not None and self._full_update_id!=value:
                raise ValueError('Full snapshot entity identity mismatch')
            self._full_update_id=value;self.entity_dict[value]=entity;self.current_update_id=value
        if isinstance(entity,PlayerEntity) and self._full_update_id is not None:
            player=entity.tag_dict.get('PLAYER_ID')
            if player:self.player_id_map_dict[player]=self._full_update_id

    def flush(self):
        revision = self.revision
        game_generation = self.game_generation + 1
        session_id = self.session_id
        self.__init__()
        self.revision = revision
        self.game_generation = game_generation
        self.session_id = session_id

    def add_entity(self, entity_id, entity):
        assert entity_id.isdigit()
        self.entity_dict[entity_id] = entity

    def set_game_entity(self, game_entity_id, game_entity):
        self.game_entity_id = game_entity_id
        self.add_entity(game_entity_id, game_entity)

    def fetch_game_entity(self):
        return self.entity_dict[self.game_entity_id]

    def add_player_entity(self, player_entity_id, player_id, player_entity):
        self.add_entity(player_entity_id, player_entity)
        self.player_id_map_dict[player_id] = player_entity_id
        self.sync_opponent_identity()

    def sync_opponent_identity(self):
        others=[pid for pid in self.player_id_map_dict if pid!=self.my_player_id]
        self.oppo_player_id=(others[0] if len(self.player_id_map_dict)==2
                             and self.my_player_id in self.player_id_map_dict and len(others)==1 else "0")

    def is_my_entity(self, entity):
        return entity.query_tag("CONTROLLER") == self.my_player_id


class Entity:
    def __init__(self):
        self.tag_dict = {}

    def __str__(self):
        res = ""
        for key, value in self.tag_dict.items():
            res += f"\t{key}: {value}\n"
        return res

    def set_tag(self, tag, val):
        self.tag_dict[tag] = val

    def query_tag(self, tag, default_val="0"):
        return self.tag_dict.get(tag, default_val)

    @property
    def cardtype(self):
        return self.query_tag("CARDTYPE")

    @property
    def zone(self):
        return self.query_tag("ZONE")


class GameEntity(Entity):
    pass


class PlayerEntity(Entity):
    pass


class CardEntity(Entity):
    def __init__(self, card_id):
        super().__init__()
        self.card_id = card_id

    def __str__(self):
        return "cardID: " + self.card_id + "\n" + \
               "name: " + self.name + "\n" + \
               super().__str__()

    def generate_strategy_entity(self, log_state, entity_id=None):
        from src.game_state.card_projection import project_card
        factories = dict(MINION=StrategyMinion, SPELL=StrategySpell, WEAPON=StrategyWeapon,
            LOCATION=StrategyLocation, HERO=StrategyHero, HERO_POWER=StrategyHeroPower)
        return project_card(self, log_state, entity_id, factories)

    @property
    def name(self):
        return query_json_dict(self.card_id)

    def update_card_id(self, card_id):
        self.card_id = card_id


def update_state(state, record):
    from src.game_state.record_reducer import apply_record
    factories = {
        LOG_LINE_GAME_ENTITY: lambda _: GameEntity(),
        LOG_LINE_PLAYER_ENTITY: lambda _: PlayerEntity(),
        LOG_LINE_FULL_ENTITY: lambda data: CardEntity(data['card']),
    }
    return apply_record(state, record, factories, MY_NAME)


if __name__ == "__main__":
    log_iter = log_iter_func(HEARTHSTONE_LOG_ROOT)
    log_container = next(log_iter)
    temp_state = LogState()

    for x in log_container.message_list:
        # print(x)
        update_state(temp_state, x)
    print(temp_state)
