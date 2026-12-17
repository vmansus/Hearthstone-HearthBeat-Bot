import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from src.flow.recommendation_flow import RecommendationFlow


def entity(identity, **changes):
    values = dict(entity_id=identity, exhausted=0, num_attacks_this_turn=0,
                  damage=0, armor=0, divine_shield=0)
    values.update(changes)
    return NS(**values)


def state(**changes):
    values = dict(my_minions=[entity(1)], oppo_minions=[entity(2)],
                  my_hero=entity(3), oppo_hero=entity(4))
    values.update(changes)
    return NS(**values)


class AttackConfirmationTests(unittest.TestCase):
    def confirmed(self, before, after, source=1, target=4, hero=False):
        return RecommendationFlow._postcondition(
            'hero_combat_state_changed' if hero else 'combat_state_changed',
            before, after, source, target)

    def test_hero_target_unchanged_is_not_success(self):
        self.assertFalse(self.confirmed(state(), state()))
        self.assertFalse(self.confirmed(state(), state(), source=3, hero=True))

    def test_armor_only_hit_is_success(self):
        self.assertTrue(self.confirmed(state(oppo_hero=entity(4, armor=8)),
                                       state(oppo_hero=entity(4, armor=5))))

    def test_windfury_attack_count_confirms_without_exhaustion(self):
        self.assertTrue(self.confirmed(state(), state(
            my_minions=[entity(1, num_attacks_this_turn=1)])))

    def test_hero_attack_count_confirms_immune_target(self):
        self.assertTrue(self.confirmed(state(), state(
            my_hero=entity(3, num_attacks_this_turn=1)), source=3, hero=True))

    def test_divine_shield_loss_confirms(self):
        self.assertTrue(self.confirmed(state(oppo_minions=[entity(2, divine_shield=1)]),
                                       state(), target=2))

    def test_dead_target_confirms_but_unknown_target_does_not(self):
        self.assertTrue(self.confirmed(state(), state(oppo_minions=[]), target=2))
        self.assertFalse(self.confirmed(state(), state(), target=99))

    def test_background_attack_does_not_send_cancel(self):
        import click
        for name, args in [('minion_beat_hero', (0, 1)),
                           ('minion_beat_minion', (0, 1, 0, 1)),
                           ('hero_beat_hero', ()), ('hero_beat_minion', (0, 1))]:
            with self.subTest(name=name), patch.object(click, 'message_input', object()), \
                    patch.object(click, 'left_click') as left, \
                    patch.object(click, 'right_click') as right, \
                    patch.object(click.time, 'sleep'):
                getattr(click, name)(*args)
                self.assertEqual(left.call_count, 2)
                right.assert_not_called()


if __name__ == '__main__':
    unittest.main()
