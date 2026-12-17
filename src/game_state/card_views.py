"""Card snapshots: protocol values and derived capabilities, without I/O."""
from dataclasses import dataclass
from typing import ClassVar
from json_op import query_json_dict


@dataclass
class CardView:
    entity_id: object
    card_id: str
    zone: str
    zone_pos: int
    current_cost: int
    overload: int
    is_mine: bool
    cardtype: ClassVar[str] = 'INVALID'

    @property
    def name(self): return query_json_dict(self.card_id)
    @property
    def is_coin(self): return self.name == '幸运币'
    def __str__(self): return self.name


@dataclass
class MinionView(CardView):
    attack: int
    max_health: int
    damage: int = 0
    taunt: int = 0
    divine_shield: int = 0
    stealth: int = 0
    windfury: int = 0
    poisonous: int = 0
    life_steal: int = 0
    spell_power: int = 0
    freeze: int = 0
    battlecry: int = 0
    not_targeted_by_spell: int = 0
    not_targeted_by_power: int = 0
    charge: int = 0
    rush: int = 0
    attackable_by_rush: int = 0
    frozen: int = 0
    dormant: int = 0
    untouchable: int = 0
    immune: int = 0
    cant_attack: int = 0
    exhausted: int = 1
    num_turns_in_play: int = 1
    num_attacks_this_turn: int = 0
    cardtype: ClassVar[str] = 'MINION'

    @property
    def health(self): return self.max_health - self.damage
    def _can_attack(self): return self.attack > 0 and not any((self.dormant,self.frozen,self.cant_attack))
    @property
    def can_beat_face(self): return self._can_attack() and self.exhausted == 0
    @property
    def can_attack_minion(self): return self._can_attack() and (self.exhausted == 0 or bool(self.attackable_by_rush))
    @property
    def can_be_attacked(self): return not any((self.stealth,self.immune,self.dormant))
    def __str__(self): return f'{self.name} {self.attack}/{self.health}'


@dataclass
class HeroView(CardView):
    max_health: int
    damage: int = 0
    stealth: int = 0
    immune: int = 0
    not_targeted_by_spell: int = 0
    not_targeted_by_power: int = 0
    armor: int = 0
    attack: int = 0
    exhausted: int = 1
    frozen: int = 0
    cant_attack: int = 0
    num_attacks_this_turn: int = 0
    cardtype: ClassVar[str] = 'HERO'

    @property
    def health(self): return self.max_health + self.armor - self.damage
    @property
    def can_attack(self): return self.attack > 0 and not any((self.exhausted,self.frozen,self.cant_attack))
    @property
    def can_be_attacked(self): return not any((self.stealth,self.immune))
    def __str__(self): return f'{self.name} {self.attack}/{self.health}'


@dataclass
class WeaponView(CardView):
    attack: int
    durability: int
    damage: int = 0
    windfury: int = 0
    cardtype: ClassVar[str] = 'WEAPON'
    @property
    def health(self): return self.durability - self.damage
    def __str__(self): return f'{self.name} {self.attack}/{self.health}'


@dataclass
class LocationView(CardView):
    max_health: int = 0
    damage: int = 0
    action_cooldown: int = 0
    exhausted: int = 0
    just_played: int = 0
    cardtype: ClassVar[str] = 'LOCATION'
    @property
    def durability(self): return max(0,self.max_health - self.damage)
    @property
    def can_activate(self): return self.zone == 'PLAY' and self.durability > 0 and not any((self.action_cooldown,self.exhausted))
    def __str__(self): return f'{self.name} 耐久 {self.durability}/{self.max_health}'


@dataclass
class HeroPowerView(CardView):
    exhausted: int
    cardtype: ClassVar[str] = 'HERO_POWER'


@dataclass
class SpellView(CardView):
    cardtype: ClassVar[str] = 'SPELL'
