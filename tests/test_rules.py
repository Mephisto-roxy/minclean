"""规则引擎单元测试：python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import rules as R  # noqa: E402


def _age(path, days):
    old = time.time() - days * 86400
    os.utime(path, (old, old))


class AtomTest(unittest.TestCase):
    def test_precedence_and_over_or(self):
        node = R.parse_atom("1+2|3")
        # 1+2|3 == (1 AND 2) OR 3
        self.assertEqual(node[0], "or")
        self.assertEqual(node[1][0], "and")
        self.assertEqual(node[2], ("f", "3"))

    def test_parentheses(self):
        node = R.parse_atom("(1+2)|(3+(4|5))")
        self.assertEqual(node[0], "or")
        self.assertEqual(node[2][0], "and")
        self.assertEqual(node[2][2][0], "or")

    def test_empty_atom(self):
        self.assertIsNone(R.parse_atom(None))
        self.assertIsNone(R.parse_atom(""))


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.filters = {
            "1": {"id": "1", "column": "filename", "relation": "is", "value": "desktop.ini", "action": "exclude"},
            "2": {"id": "2", "column": "filename", "relation": "begin with", "value": "lemon", "action": "exclude"},
            "3": {"id": "3", "column": "age", "relation": "less", "value": "1", "action": "exclude"},
            "4": {"id": "4", "column": "filesize", "relation": "greater", "value": "100", "action": "include"},
            "5": {"id": "5", "column": "filename", "relation": "match", "value": r"\.log$", "action": "include"},
        }

    def _entry(self, name, size=10, age_days=5.0):
        return {"name": name, "path": "C:\\x\\" + name, "size": size, "mtime": self.now - age_days * 86400, "is_dir": False}

    def test_exclude_filter_is_negated(self):
        node = R.parse_atom("(1+2)")
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("desktop.ini"), self.now))
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("lemon_tmp.txt"), self.now))
        self.assertTrue(R.eval_atom(node, self.filters, self._entry("other.txt"), self.now))

    def test_age_filter(self):
        node = R.parse_atom("(3)")
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("fresh.tmp", age_days=0.2), self.now))
        self.assertTrue(R.eval_atom(node, self.filters, self._entry("old.tmp", age_days=3), self.now))

    def test_include_combination(self):
        node = R.parse_atom("(4+1+5)")  # size>100 AND 不是 desktop.ini AND 以 .log 结尾
        self.assertTrue(R.eval_atom(node, self.filters, self._entry("a.log", size=500), self.now))
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("a.log", size=50), self.now))
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("a.txt", size=500), self.now))
        self.assertFalse(R.eval_atom(node, self.filters, self._entry("desktop.ini", size=500), self.now))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lemon_test_")
        os.environ["LEMON_TEST_ROOT"] = self.tmp
        # 结构：
        # root/cache/a.tmp (旧文件 1KB)
        # root/cache/desktop.ini (旧文件，应被排除)
        # root/cache/new.tmp (新文件，应被 age 过滤器排除)
        # root/cache/sub/b.tmp (旧文件 2KB)
        # root/logs/x.log  root/logs/y.txt
        # root/one.bin (level 0)
        os.makedirs(os.path.join(self.tmp, "cache", "sub"))
        os.makedirs(os.path.join(self.tmp, "logs"))
        self._mk("cache/a.tmp", 1024, 5)
        self._mk("cache/desktop.ini", 512, 5)
        self._mk("cache/new.tmp", 512, 0.01)
        self._mk("cache/sub/b.tmp", 2048, 5)
        self._mk("logs/x.log", 300, 5)
        self._mk("logs/y.txt", 400, 5)
        self._mk("one.bin", 777, 5)
        _age(os.path.join(self.tmp, "cache", "sub"), 5)  # 目录 mtime 也设旧，避免被 age 过滤器排除

        self.rules = R.RuleSet(
            {
                "name": "test",
                "version": "t",
                "filters": [
                    {"id": "1", "column": "filename", "relation": "is", "value": "desktop.ini", "action": "exclude"},
                    {"id": "3", "column": "age", "relation": "less", "value": "1", "action": "exclude"},
                ],
                "categories": [
                    {
                        "id": "1",
                        "title": "测试分类",
                        "items": [
                            {
                                "id": "i1",
                                "title": "level1 带过滤",
                                "recommend": True,
                                "paths": [{"value": "%LEMON_TEST_ROOT%\\cache", "level": 1, "filters": "(1+3)"}],
                            },
                            {
                                "id": "i2",
                                "title": "level-1 按文件名",
                                "paths": [{"value": "%LEMON_TEST_ROOT%\\logs", "level": -1, "filename": r"\.log$"}],
                            },
                            {
                                "id": "i3",
                                "title": "level0 单文件",
                                "paths": [{"value": "%LEMON_TEST_ROOT%\\one.bin", "level": 0}],
                            },
                        ],
                    }
                ],
            }
        )

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop("LEMON_TEST_ROOT", None)

    def _mk(self, rel, size, age_days):
        p = os.path.join(self.tmp, rel.replace("/", os.sep))
        with open(p, "wb") as fh:
            fh.write(b"x" * size)
        _age(p, age_days)

    def test_scan_counts(self):
        res = self.rules.scan()
        items = {i["id"]: i for i in res["categories"][0]["items"]}
        # cache: a.tmp(1024) + sub(2048) = 3072，desktop.ini 和 new.tmp 被排除
        self.assertEqual(items["i1"]["size"], 1024 + 2048)
        self.assertEqual(items["i1"]["count"], 2)
        self.assertEqual(items["i2"]["size"], 300)
        self.assertEqual(items["i2"]["count"], 1)
        self.assertEqual(items["i3"]["size"], 777)
        self.assertEqual(items["i3"]["count"], 1)

    def test_clean_removes_only_selected(self):
        res = self.rules.clean(["i1"])
        self.assertEqual(res["freed"], 3072)
        self.assertEqual(res["deleted"], 2)
        self.assertEqual(res["skipped"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cache", "a.tmp")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cache", "sub")))
        # 被过滤掉的文件必须还在
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "cache", "desktop.ini")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "cache", "new.tmp")))
        # 其他条目没被删
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "logs", "x.log")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "one.bin")))

    def test_progress_callback(self):
        events = []
        self.rules.scan(progress=lambda label, done, total: events.append((label, done, total)))
        self.assertTrue(events)
        self.assertEqual(events[-1][1], events[-1][2])


class SafetyTest(unittest.TestCase):
    def test_refuses_critical_paths(self):
        self.assertFalse(R.is_safe_to_delete("C:\\"))
        self.assertFalse(R.is_safe_to_delete("C:\\Windows"))
        self.assertFalse(R.is_safe_to_delete("C:\\Users"))
        self.assertFalse(R.is_safe_to_delete(os.environ.get("WINDIR", "C:\\Windows")))
        self.assertFalse(R.is_safe_to_delete(os.path.expandvars("%USERPROFILE%")))
        self.assertFalse(R.is_safe_to_delete(os.path.expandvars("%LOCALAPPDATA%")))


if __name__ == "__main__":
    unittest.main()
