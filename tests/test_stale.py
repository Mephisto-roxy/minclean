"""长期未用文件：作用分类与扫描测试。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import stale  # noqa: E402


class TestClassify(unittest.TestCase):
    def cls(self, path):
        return stale.classify(path)

    def test_installers_and_images(self):
        r = self.cls(r"D:\Downloads\WeChatSetup.exe")
        self.assertEqual(r["advice"], "delete")
        self.assertEqual(r["category"], "安装程序")
        r = self.cls(r"E:\backup\office2019.msi")
        self.assertEqual(r["advice"], "delete")
        r = self.cls(r"E:\iso\ubuntu-22.04.iso")
        self.assertEqual(r["advice"], "delete")
        self.assertIn("镜像", r["category"])

    def test_exe_outside_downloads_is_caution(self):
        r = self.cls(r"F:\e文件\LiteMonitor\LiteMonitor.exe")
        self.assertEqual(r["advice"], "caution")
        self.assertEqual(r["category"], "可执行程序")

    def test_archives_by_location(self):
        self.assertEqual(self.cls(r"C:\Users\a\Downloads\资料.zip")["advice"], "delete")
        self.assertEqual(self.cls(r"C:\Users\a\Documents\资料.zip")["advice"], "caution")
        self.assertEqual(self.cls(r"F:\备份\项目.rar")["advice"], "caution")

    def test_personal_data_keep(self):
        self.assertEqual(self.cls(r"C:\Users\a\Documents\论文.docx")["advice"], "keep")
        self.assertEqual(self.cls(r"C:\Users\a\Videos\生日.mp4")["advice"], "keep")
        self.assertEqual(self.cls(r"F:\project\main.py")["advice"], "keep")
        self.assertEqual(self.cls(r"C:\Users\a\Pictures\a.jpg")["advice"], "keep")

    def test_downloads_downgrades_personal(self):
        self.assertEqual(self.cls(r"C:\Users\a\Downloads\manual.pdf")["advice"], "caution")
        self.assertEqual(self.cls(r"C:\Users\a\Downloads\movie.mp4")["advice"], "caution")

    def test_temp_log_cache(self):
        self.assertEqual(self.cls(r"D:\logs\old.log")["advice"], "delete")
        self.assertEqual(self.cls(r"D:\data\x.bak")["advice"], "delete")
        r = self.cls(r"C:\Users\a\AppData\Local\SomeApp\Cache\blob.bin")
        self.assertEqual(r["advice"], "delete")
        self.assertEqual(r["category"], "缓存文件")
        r = self.cls(r"C:\Users\a\Documents\~$论文.docx")
        self.assertEqual(r["advice"], "delete")

    def test_special_dirs(self):
        self.assertEqual(self.cls(r"C:\Users\a\AppData\Roaming\.minecraft\saves\w1\level.dat")["advice"], "keep")
        self.assertEqual(self.cls(r"D:\SteamLibrary\steamapps\common\Game\data.pak")["advice"], "keep")
        r = self.cls(r"C:\Users\a\Documents\WeChat Files\wxid_1\FileStorage\File\2023-01\a.pdf")
        self.assertEqual(r["advice"], "caution")
        self.assertEqual(r["category"], "聊天软件文件")

    def test_unknown_ext_caution(self):
        r = self.cls(r"F:\stuff\data.xyz")
        self.assertEqual(r["advice"], "caution")


class TestScan(unittest.TestCase):
    def setUp(self):
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.tmp = tempfile.mkdtemp(prefix=".tmp_stale_", dir=base)
        self.now = time.time()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mk(self, rel, size, age_days):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(b"x" * size)
        t = self.now - age_days * 86400
        os.utime(p, (t, t))
        return p

    def test_scan_filters_old_and_large(self):
        old_iso = self._mk("Downloads\\ubuntu.iso", 2 * 1024 * 1024, 800)
        old_zip = self._mk("Downloads\\tools.zip", 1 * 1024 * 1024, 500)
        old_small = self._mk("Downloads\\tiny.zip", 1000, 900)
        recent = self._mk("Downloads\\new.zip", 3 * 1024 * 1024, 10)
        fresh_old_dir = self._mk("docs\\thesis.docx", 2 * 1024 * 1024, 400)
        # 目录 mtime 不影响文件
        res = stale.scan([self.tmp], days=365, min_size=512 * 1024)
        paths = [i["path"] for i in res["items"]]
        self.assertEqual(res["found"], 3)
        self.assertIn(old_iso, paths)
        self.assertIn(old_zip, paths)
        self.assertIn(fresh_old_dir, paths)
        self.assertNotIn(old_small, paths)
        self.assertNotIn(recent, paths)
        # 按大小降序
        sizes = [i["size"] for i in res["items"]]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        by_name = {i["name"]: i for i in res["items"]}
        self.assertEqual(by_name["ubuntu.iso"]["advice"], "delete")
        self.assertEqual(by_name["tools.zip"]["advice"], "delete")
        self.assertEqual(by_name["thesis.docx"]["advice"], "keep")
        self.assertGreater(by_name["ubuntu.iso"]["age_days"], 365)
        self.assertEqual(res["counts"], {"delete": 2, "caution": 0, "keep": 1})

    def test_atime_counts_as_last_used(self):
        p = self._mk("Downloads\\old.zip", 1024 * 1024, 800)
        # 修改时间很老，但最近访问过 -> 不算长期未用
        os.utime(p, (self.now - 2 * 86400, self.now - 800 * 86400))
        res = stale.scan([self.tmp], days=365, min_size=512 * 1024)
        self.assertEqual(res["found"], 0)
        # 访问时间也老 -> 命中
        os.utime(p, (self.now - 700 * 86400, self.now - 800 * 86400))
        res = stale.scan([self.tmp], days=365, min_size=512 * 1024)
        self.assertEqual(res["found"], 1)

    def test_skip_dev_and_system_dirs(self):
        self._mk("node_modules\\pkg\\a.iso", 1024 * 1024, 900)
        self._mk(".git\\objects\\b.iso", 1024 * 1024, 900)
        self._mk("real\\c.iso", 1024 * 1024, 900)
        res = stale.scan([self.tmp], days=365, min_size=512 * 1024)
        self.assertEqual(res["found"], 1)
        self.assertTrue(res["items"][0]["path"].endswith("c.iso"))

    def test_overlapping_roots_dedupe(self):
        self._mk("Downloads\\old.zip", 1024 * 1024, 800)
        sub = os.path.join(self.tmp, "Downloads")
        res = stale.scan([self.tmp, sub], days=365, min_size=512 * 1024)
        self.assertEqual(res["found"], 1)
        self.assertEqual(res["scanned"], 1)

    def test_cancel(self):
        import threading

        self._mk("a.iso", 1024 * 1024, 900)
        ev = threading.Event()
        ev.set()
        res = stale.scan([self.tmp], days=365, min_size=512 * 1024, cancel=ev)
        self.assertEqual(res["found"], 0)


class TestUserFolders(unittest.TestCase):
    def test_user_folders(self):
        if sys.platform != "win32":
            self.skipTest("windows only")
        folders = stale.user_folders()
        self.assertTrue(folders, "应至少识别出一个用户文件夹")
        labels = {f["key"] for f in folders}
        self.assertIn("Downloads", labels)
        for f in folders:
            self.assertTrue(os.path.isdir(f["path"]))


if __name__ == "__main__":
    unittest.main()
