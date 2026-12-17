import unittest
from src.game_state.entity_reference import entity_identity


class EntityReferenceTests(unittest.TestCase):
 def test_names_numeric_and_nested_references(self):
  for value,expected in [('GameEntity','GameEntity'),(' 42 ','42'),
   ('[entityName=Unknown [cardType=INVALID] id=42 zone=HAND]','42'),
   ('[entityName=Name With Spaces id=17]','17')]:
   self.assertEqual(entity_identity(value),expected)
 def test_empty_and_malformed_references_do_not_crash(self):
  for value in ('',None,'[]','[entityName=invalid_id=7]', '[id=bad]'):
   self.assertIsNone(entity_identity(value))
