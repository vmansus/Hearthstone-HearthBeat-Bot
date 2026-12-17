import json,tempfile,unittest
from pathlib import Path
from src.card_names import CardNameIndex


class CardNameTests(unittest.TestCase):
 def test_missing_metadata_reload_and_partial_write(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'cards.json';index=CardNameIndex(path)
   self.assertEqual(index.name('a'),'Unknown:a')
   path.write_text(json.dumps([dict(id='a',name='First')]),encoding='utf8')
   self.assertEqual(index.name('a'),'First')
   path.write_text('{broken',encoding='utf8');self.assertEqual(index.name('a'),'First')
   path.write_text(json.dumps([dict(id='a',name='Replacement')]),encoding='utf8')
   self.assertEqual(index.name('a'),'Replacement')
 def test_invalid_rows_preserve_last_valid_index(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'cards.json';path.write_text('[{"id":"a","name":"A"}]',encoding='utf8')
   index=CardNameIndex(path);self.assertEqual(index.name('a'),'A')
   path.write_text('[{"name":"no identity"}]',encoding='utf8')
   self.assertEqual(index.name('a'),'A');self.assertEqual(index.name(''),'Unknown')
