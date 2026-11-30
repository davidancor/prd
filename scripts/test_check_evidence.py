"""Exercise source drift, exact references, and read-only behavior."""
import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('evidence', Path(__file__).with_name('check-evidence.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source.json'
        self.source.write_text(json.dumps({'rows': [{'id': 'UC-A', 'action': 'The system shall save the parcel.'}], 'a/b': {'~key': True}}))
        self.ruling = self.root / 'ruling.md'
        self.ruling.write_text('Owner: Use a 90-second expiry for parcel holds only.\n')
        self.manifest = self.root / 'source-manifest.json'
        self.manifest.write_text(json.dumps({'sources': [{'path': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in [self.source, self.ruling]]}))
        self.refs = {'references': [
            {'owner': 'FR-0001', 'artifact': 'source.json', 'pointer': '/rows/0/action', 'expected': 'The system shall save the parcel.'},
            {'owner': 'DEC-001', 'artifact': 'ruling.md', 'pointer': '', 'quote': '90-second expiry for parcel holds only'}]}
        self.evidence = self.root / 'evidence.json'

    def run_check(self, refs=None):
        self.evidence.write_text(json.dumps(refs or self.refs))
        return module.check(self.manifest, self.evidence)

    def test_valid_and_read_only(self):
        before = {p.name: p.read_bytes() for p in [self.source, self.ruling, self.manifest]}
        result = self.run_check()
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(result['references'], 2)
        self.assertEqual(before, {p.name: p.read_bytes() for p in [self.source, self.ruling, self.manifest]})

    def test_stale_source_blocked(self):
        self.source.write_text('{}')
        self.assertEqual(self.run_check()['status'], 'BLOCKED')

    def test_missing_source_blocked(self):
        self.refs['references'][0]['artifact'] = 'unlisted.json'
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_missing_pointer(self):
        self.refs['references'][0]['pointer'] = '/rows/1/action'
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_wrong_expected_value(self):
        self.refs['references'][0]['expected'] = 'The provider shall save it.'
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_quote_scope_is_exact(self):
        self.refs['references'][1]['quote'] = '90-second expiry for all operations'
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_escaped_pointer(self):
        self.refs['references'][0].update(pointer='/a~1b/~0key', expected=True)
        self.assertEqual(self.run_check()['status'], 'PASS')
        self.refs['references'][0]['expected'] = 1
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_invalid_pointer_forms(self):
        for pointer in ['/rows/-1', '/rows/00', '/rows/-', '#/rows/0', '/a~2b']:
            with self.subTest(pointer=pointer):
                refs = copy.deepcopy(self.refs)
                refs['references'][0]['pointer'] = pointer
                self.assertEqual(self.run_check(refs)['status'], 'ISSUES')

    def test_no_vacuous_pass(self):
        self.assertEqual(self.run_check({'references': []})['status'], 'BLOCKED')

    def test_binary_pin_requires_text_for_citation(self):
        binary = self.root / 'source.pdf'
        binary.write_bytes(bytes([255, 0, 1]))
        data = json.loads(self.manifest.read_text())
        data['sources'].append({'path': binary.name, 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()})
        self.manifest.write_text(json.dumps(data))
        self.assertEqual(self.run_check()['status'], 'PASS')
        self.refs['references'][0] = {'artifact': binary.name, 'pointer': ''}
        self.assertEqual(self.run_check()['status'], 'ISSUES')

    def test_duplicate_pin(self):
        data = json.loads(self.manifest.read_text())
        data['sources'].append(data['sources'][0])
        self.manifest.write_text(json.dumps(data))
        self.assertEqual(self.run_check()['status'], 'BLOCKED')


if __name__ == '__main__':
    unittest.main()
