"""Stat-keyed cache of parsed local files: reuse while unchanged, never serve stale content."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))
import planner

file_cache = planner.sibling('file_cache')
DAY = '2026-10-23'


def age(path, seconds=60):
    past = time.time() - seconds
    os.utime(path, (past, past))


class FileCacheTest(unittest.TestCase):
    def setUp(self):
        mkdir = os.mkdir
        with patch('tempfile._os.mkdir', side_effect=lambda path, mode=0o777, **kw: mkdir(path, 0o777, **kw)):
            self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='file-cache-test-')))
        self.calls = 0
        file_cache.clear()

    def parse(self, data):
        self.calls += 1
        return json.loads(data)

    def test_unchanged_old_file_is_parsed_once(self):
        path = self.root / 'a.json'
        path.write_text('{"x": 1}', encoding='utf-8')
        age(path)
        first = file_cache.read(path, self.parse)
        self.assertIs(file_cache.read(path, self.parse), first)
        self.assertEqual(self.calls, 1)

    def test_same_size_rewrite_is_seen_even_with_the_same_timestamp(self):
        path = self.root / 'a.json'
        path.write_text('{"x": 1}', encoding='utf-8')
        self.assertEqual(file_cache.read(path, self.parse), {'x': 1})
        stamp = os.stat(path).st_mtime_ns
        path.write_text('{"x": 2}', encoding='utf-8')
        os.utime(path, ns=(stamp, stamp))  # same size, same mtime, same file id, but recent
        self.assertEqual(file_cache.read(path, self.parse), {'x': 2})

    def test_changed_file_and_errors_are_not_reused(self):
        path = self.root / 'a.json'
        path.write_text('{"x": 1}', encoding='utf-8')
        age(path, 120)
        file_cache.read(path, self.parse)
        path.write_text('{"x": 22}', encoding='utf-8')
        self.assertEqual(file_cache.read(path, self.parse), {'x': 22})
        path.write_text('{broken', encoding='utf-8')
        age(path)
        for _ in range(2):
            with self.assertRaises(ValueError):
                file_cache.read(path, self.parse)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            file_cache.read(path, self.parse)

    def test_plan_snapshot_is_shared_but_load_plan_stays_a_fresh_copy(self):
        shutil.copytree(ROOT.parent / 'tests/fixtures/planner', self.root, dirs_exist_ok=True)
        path = self.root / '计划' / f'{DAY}.json'
        age(path)
        snapshot = planner._plan_snapshot(self.root, DAY)
        self.assertIs(planner._plan_snapshot(self.root, DAY), snapshot)
        fresh = planner.load_plan(self.root, DAY)
        self.assertEqual(fresh, snapshot)
        fresh['tasks'][0]['title'] = 'changed by a caller'
        self.assertNotEqual(planner._plan_snapshot(self.root, DAY)['tasks'][0]['title'], 'changed by a caller')
        self.assertIsNone(planner._plan_snapshot(self.root, '2026-01-01'))
        path.write_text('{"tasks": [{"id": "a"}]}', encoding='utf-8')
        with self.assertRaises(planner.PlanError):
            planner._plan_snapshot(self.root, DAY)


if __name__ == '__main__':
    unittest.main()
