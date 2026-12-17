import unittest
from tools.audit_publication import inspect_bytes, inspect_name


class PublicationAuditTests(unittest.TestCase):
    def test_ascii_and_wide_builder_paths_are_detected_without_returning_content(self):
        for encoding in ('utf-8', 'utf-16le'):
            value = ('C:' + '/Users/' + 'PrivateBuilder/project').encode(encoding)
            result = inspect_bytes(value, ['PrivateBuilder'])
            self.assertIn('builder-private-path-or-name', result)
            self.assertNotIn('PrivateBuilder', str(result))

    def test_any_personal_windows_profile_is_detected(self):
        self.assertIn('absolute-user-profile', inspect_bytes(b'C:' + b'\\Users\\someone\\source', []))
        self.assertEqual(inspect_bytes(b'C:/Program Files/Game/bin', []), [])

    def test_runtime_material_and_archive_traversal_are_rejected(self):
        for name in ('EmberArk/ui_config.json', 'EmberArk/runtime/state.json',
                     'EmberArk/__pycache__/one.pyc', 'EmberArk/ui/test.pdb', '../bad'):
            self.assertTrue(inspect_name(name), name)

    def test_synthetic_secret_is_detected(self):
        value = b'ghp_' + b'X' * 35
        self.assertIn('credential-pattern', inspect_bytes(value, []))

    def test_cpp_symbol_is_not_mistaken_for_a_github_token(self):
        self.assertEqual(inspect_bytes(b'highs_' + b'A' * 35, []), [])

    def test_public_ca_and_dependency_runtime_package_are_preserved(self):
        self.assertEqual(inspect_name('EmberArk/_internal/certifi/cacert.pem'), [])
        self.assertEqual(inspect_name('EmberArk/_internal/paddle/distributed/fleet/runtime/base.py'), [])
