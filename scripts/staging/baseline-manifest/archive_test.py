"""Closure test for the M3 expanded-archive disposition record.

Audit gap #1: no hardcoded cluster-evolving constant may be left
undispositioned. ``archive.py`` is a DATA-ONLY module that records, for every
frozen constant the expanded archive used to hardcode, where the constant's
value lives now:

- ``manifest``: the value moves to a named top-level manifest schema field
  (``loader.TOP_LEVEL_KEYS``) — the loader schema is the source of truth.
- ``derived``: computed from manifest data without a named field.
- ``carve_out``: intentionally stable engine code (not cluster-evolving).
- ``frozen_pin``: immutable historical pin that stays in frozen code.

``archive.py`` does not exist yet; the expected RED state of this suite is a
ModuleNotFoundError for the top-level ``archive`` import. These tests are the
authoritative contract for the disposition record: they cross-reference the
record against the loader schema (a ``manifest`` disposition MUST name a real
``loader.TOP_LEVEL_KEYS`` field, preventing the record from drifting from the
loader), pin the 14 known frozen constants as present (deletions fail; future
additions are allowed), and keep the module data-only (no logic creep).

Run: ``python -m unittest archive_test -v`` from this directory.
"""

import unittest

import loader

import archive


# The 14 frozen constants the expanded archive must disposition (pinned by
# the M3 audit). The inventory may be a strict superset for future additions;
# deletion of a known constant fails test_known_frozen_constants_present.
KNOWN_FROZEN_CONSTANTS = frozenset({
    'literal-22',
    'IMAGE_NAMES',
    '_DIAGNOSTIC_PHASES',
    'LEAVES',
    'DATABASES',
    'literal-16-jobs',
    'MEDIA_ABORT_ACTIVE',
    'hub-custody-structure',
    'retained-evidence-files',
    'namespace',
    'canonicalization',
    'frozen-document-pins',
    'engine-carve-outs',
    'registry-path',
})

DISPOSITIONS = frozenset({'manifest', 'derived', 'carve_out', 'frozen_pin'})

ENTRY_KEYS = frozenset({
    'constant', 'frozen_site', 'disposition', 'home', 'consumer', 'field',
})


class TestArchiveInventory(unittest.TestCase):
    def test_inventory_is_non_empty_tuple_of_mappings(self):
        self.assertIsInstance(archive.ARCHIVE_INVENTORY, tuple)
        self.assertTrue(len(archive.ARCHIVE_INVENTORY) > 0)
        for entry in archive.ARCHIVE_INVENTORY:
            self.assertIsInstance(entry, dict)

    def test_entry_exact_keys(self):
        for entry in archive.ARCHIVE_INVENTORY:
            self.assertEqual(ENTRY_KEYS, set(entry))

    def test_entry_field_types(self):
        for entry in archive.ARCHIVE_INVENTORY:
            for key in ('constant', 'frozen_site', 'home', 'consumer'):
                self.assertIsInstance(entry[key], str)
                self.assertTrue(entry[key], f'{key} must be non-empty')
            self.assertTrue(
                entry['field'] is None
                or (isinstance(entry['field'], str) and entry['field']),
                'field must be None or a non-empty str',
            )

    def test_disposition_enum(self):
        for entry in archive.ARCHIVE_INVENTORY:
            self.assertIn(entry['disposition'], DISPOSITIONS)

    def test_manifest_disposition_requires_loader_field(self):
        # Schema cross-reference: a 'manifest' disposition MUST name a real
        # loader.TOP_LEVEL_KEYS field (iff — this prevents the record from
        # drifting from the loader schema); every other disposition has
        # field None.
        for entry in archive.ARCHIVE_INVENTORY:
            if entry['disposition'] == 'manifest':
                self.assertIsInstance(entry['field'], str)
                self.assertTrue(entry['field'], 'field must be non-empty')
                self.assertIn(entry['field'], loader.TOP_LEVEL_KEYS)
            else:
                self.assertIsNone(entry['field'])

    def test_constant_names_unique(self):
        constants = [entry['constant'] for entry in archive.ARCHIVE_INVENTORY]
        self.assertEqual(len(constants), len(set(constants)))

    def test_known_frozen_constants_present(self):
        constants = {entry['constant'] for entry in archive.ARCHIVE_INVENTORY}
        self.assertTrue(
            KNOWN_FROZEN_CONSTANTS.issubset(constants),
            f'missing known constants: '
            f'{sorted(KNOWN_FROZEN_CONSTANTS - constants)}',
        )

    def test_registry_prefix_pinned(self):
        self.assertEqual('ghcr.io/poryadok/voiceroot/', archive.REGISTRY_PREFIX)

    def test_module_is_data_only(self):
        # Data-only module: no functions, classes, or logic creep. The
        # public attribute surface is exactly the two record constants.
        public = {name for name in dir(archive) if not name.startswith('_')}
        self.assertEqual({'REGISTRY_PREFIX', 'ARCHIVE_INVENTORY'}, public)


if __name__ == '__main__':
    unittest.main()