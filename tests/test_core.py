import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arcadecore.core import (GameLibrary, scan_directory, build_launch_command,
                             cover_placeholder, format_duration, infer_category,
                             SandboxError, check_sandbox, validate_estimates,
                             remaining_hours, progress_pct)
from arcadecore.cli import main as cli_main


def make_fake_games(root: Path):
    (root / "StarRPG").mkdir(parents=True)
    (root / "StarRPG" / "StarRPG.exe").write_bytes(b"MZ fake")
    (root / "StarRPG" / "cover.png").write_bytes(b"\x89PNG fake")
    (root / "StarRPG" / "uninstall.exe").write_bytes(b"MZ")
    (root / "Speed Racing").mkdir()
    (root / "Speed Racing" / "game.exe").write_bytes(b"MZ fake")
    (root / "PuzzleQuest").mkdir()
    sh = root / "PuzzleQuest" / "puzzle.sh"
    sh.write_text("#!/bin/sh\necho hi\n"); sh.chmod(0o755)
    (root / "readme.txt").write_text("not a game")
    (root / ".hidden").mkdir(); (root / ".hidden" / "secret.exe").write_bytes(b"MZ")
    return root


class ArcadeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_fake_games(Path(self.tmp.name) / "games")
        self.store = Path(self.tmp.name) / "lib.json"
        self.lib = GameLibrary(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_finds_games_skips_helpers_hidden(self):
        games = scan_directory(self.root)
        names = [g.name for g in games]
        self.assertEqual(len(games), 3, names)
        self.assertNotIn("uninstall", " ".join(names).lower())
        self.assertNotIn("secret", " ".join(names).lower())

    def test_scan_directory_name_and_category_and_cover(self):
        r = self.lib.scan_and_add(self.root)
        self.assertEqual(r["added"], 3)
        racing = self.lib.get("Speed Racing")  # game.exe -> 父目录名
        self.assertEqual(racing.category, "竞速")
        rpg = self.lib.get("StarRPG")
        self.assertEqual(rpg.category, "角色扮演")
        self.assertEqual(rpg.cover_info()["type"], "image")
        puzzle = self.lib.get("puzzle")
        self.assertEqual(puzzle.category, "解谜")
        self.assertEqual(puzzle.cover_info()["type"], "placeholder")

    def test_rescan_preserves_user_data(self):
        self.lib.scan_and_add(self.root)
        g = self.lib.get("StarRPG")
        self.lib.toggle_favorite(g.id); self.lib.add_tags(g.id, ["通关中"])
        self.lib.record_session(g.id, 3600)
        r = self.lib.scan_and_add(self.root)
        self.assertEqual((r["added"], r["updated"]), (0, 3))
        g2 = GameLibrary(self.store).get("StarRPG")  # 落盘重读
        self.assertTrue(g2.favorite); self.assertIn("通关中", g2.tags)
        self.assertEqual(g2.playtime_seconds, 3600)

    def test_search_category_tag_favorite(self):
        self.lib.scan_and_add(self.root)
        self.assertEqual(len(self.lib.search("star")), 1)
        self.assertEqual(len(self.lib.search("", category="竞速")), 1)
        self.lib.add_tags("StarRPG", ["剧情", "回合制"])
        self.assertEqual(len(self.lib.search("", tag="剧情")), 1)
        self.assertEqual(len(self.lib.search("回合")), 1)  # 按标签搜
        self.lib.set_favorite("StarRPG")
        self.assertEqual([g.name for g in self.lib.favorites()], ["StarRPG"])
        with self.assertRaises(ValueError):
            self.lib.set_category("StarRPG", "不存在的分类")

    def test_recent_and_playtime_and_stats(self):
        self.lib.scan_and_add(self.root)
        now = time.time()
        self.lib.record_session("StarRPG", 1800, started=now - 7200)
        self.lib.record_session("puzzle", 600, started=now - 600)
        self.assertEqual([g.name for g in self.lib.recent(2)], ["puzzle", "StarRPG"])
        st = self.lib.stats()
        self.assertEqual(st["total"], 3)
        self.assertEqual(st["total_playtime_seconds"], 2400)
        self.assertEqual(format_duration(3660), "1 小时 1 分钟")
        with self.assertRaises(ValueError):
            self.lib.record_session("StarRPG", -5)

    def test_launch_preview_and_confirm_gate(self):
        self.lib.scan_and_add(self.root)
        cmd = self.lib.preview_launch("puzzle")
        self.assertEqual(cmd["argv"][0], "bash")
        self.assertIn("puzzle.sh", cmd["preview"])
        with self.assertRaises(PermissionError):
            self.lib.launch("puzzle")  # 未确认拒绝
        with self.assertRaises(PermissionError):
            self.lib.launch("puzzle", confirm=False)

    def test_launch_wait_records_session_real_script(self):
        # 真脚本启动须用本机原生脚本：Windows 上 bash.exe 多为无发行版的 WSL
        # 启动器，.sh 会以 1 退出；改用 .bat 真跑，.sh 预览另有测试覆盖。
        if os.name == "nt":
            bat_dir = self.root / "BatchQuest"; bat_dir.mkdir()
            bat = bat_dir / "batch.bat"
            bat.write_bytes(b"@echo off\r\nexit /b 0\r\n")
            self.lib.add_game(bat, name="batchquest")
            key = "batchquest"
        else:
            self.lib.scan_and_add(self.root)
            key = "puzzle"
        res = self.lib.launch(key, confirm=True, wait=True)
        self.assertEqual(res["returncode"], 0)
        g = self.lib.get(key)
        self.assertEqual(g.launch_count, 1)
        self.assertIsNotNone(g.last_played)
        self.assertGreaterEqual(g.playtime_seconds, 0)

    def test_sandbox_blocks_outside_and_missing(self):
        self.lib.scan_and_add(self.root)
        g = self.lib.get("StarRPG")
        other = Path(self.tmp.name) / "elsewhere"; other.mkdir()
        with self.assertRaises(SandboxError):
            build_launch_command(g, allowed_roots=[other])
        with self.assertRaises(SandboxError):
            check_sandbox(Path(self.tmp.name) / "nope.exe")
        # 符号链接逃逸：链接在库内、目标在库外 -> resolve 后拦截
        outside = Path(self.tmp.name) / "outside.exe"; outside.write_bytes(b"MZ")
        link = self.root / "link.exe"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("不支持符号链接")
        from arcadecore.core import Game
        fake = Game(id="x", name="link", path=str(link), source_root=str(self.root))
        with self.assertRaises(SandboxError):
            build_launch_command(fake)

    def test_dangerous_args_rejected(self):
        self.lib.scan_and_add(self.root)
        g = self.lib.get("puzzle"); g.args = "; rm -rf /"
        with self.assertRaises(SandboxError):
            build_launch_command(g)
        g.args = "--windowed --lang zh"
        cmd = build_launch_command(g)
        self.assertIn("--windowed", cmd["argv"])

    def test_placeholder_deterministic(self):
        a, b = cover_placeholder("星露谷"), cover_placeholder("星露谷")
        self.assertEqual(a, b); self.assertTrue(a["label"].startswith("[星露]"))

    def test_infer_category(self):
        self.assertEqual(infer_category("/games/fps_arena/game.exe"), "射击")
        self.assertEqual(infer_category("/games/unknown/game.exe"), "未分类")

    def test_add_remove_prune(self):
        exe = self.root / "StarRPG" / "StarRPG.exe"
        g = self.lib.add_game(exe, name="星之物语", category="冒险", tags=["剧情"])
        self.assertEqual(g.name, "星之物语")
        self.lib.remove(g.id)
        self.assertTrue(exe.exists())  # 移除不删文件
        self.lib.scan_and_add(self.root)
        (self.root / "PuzzleQuest" / "puzzle.sh").unlink()
        gone = self.lib.prune_missing()
        self.assertEqual(len(gone), 1)

    def test_cli_flow(self):
        store = str(self.store)
        self.assertEqual(cli_main(["--store", store, "scan", str(self.root)]), 0)
        self.assertEqual(cli_main(["--store", store, "search", "star"]), 0)
        self.assertEqual(cli_main(["--store", store, "favorite", "StarRPG"]), 0)
        self.assertEqual(cli_main(["--store", store, "preview", "puzzle"]), 0)
        # launch 无 --yes 返回 2 且不执行
        self.assertEqual(cli_main(["--store", store, "launch", "puzzle"]), 2)
        self.assertEqual(cli_main(["--store", store, "record", "StarRPG", "30"]), 0)
        self.assertEqual(cli_main(["--store", store, "recent"]), 0)
        self.assertEqual(cli_main(["--store", store, "stats"]), 0)
        lib = GameLibrary(self.store)
        self.assertEqual(lib.get("StarRPG").playtime_seconds, 1800)
        self.assertTrue(lib.get("StarRPG").favorite)

    def test_get_ambiguous(self):
        self.lib.scan_and_add(self.root)
        with self.assertRaises(KeyError):
            self.lib.get("不存在的游戏xyz")


class ArcadeOptimize20261223Test(unittest.TestCase):
    """2026-12-23 优化：状态/评分/笔记、随机挑、重复/健康、导出。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_fake_games(Path(self.tmp.name) / "games")
        self.store = Path(self.tmp.name) / "lib.json"
        self.lib = GameLibrary(self.store)
        self.lib.scan_and_add(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_rating_note_persist_and_filter(self):
        self.lib.set_status("StarRPG", "通关")
        self.lib.set_rating("StarRPG", 4.5)
        self.lib.set_note("StarRPG", "主线很棒")
        lib2 = GameLibrary(self.store)  # 重读落盘
        g = lib2.get("StarRPG")
        self.assertEqual((g.status, g.rating, g.note), ("通关", 4.5, "主线很棒"))
        self.assertEqual([x.name for x in lib2.search(status="通关")], ["StarRPG"])
        self.assertEqual(lib2.search(min_rating=4)[0].name, "StarRPG")
        self.assertEqual(lib2.search(sort="rating")[0].name, "StarRPG")
        st = lib2.stats()
        self.assertEqual(st["backlog"], 2)
        self.assertEqual(st["avg_rating"], 4.5)
        self.assertAlmostEqual(st["completion_pct"], 33.3)
        with self.assertRaises(ValueError):
            self.lib.set_status("StarRPG", "想玩")
        with self.assertRaises(ValueError):
            self.lib.set_rating("StarRPG", 4.3)
        with self.assertRaises(ValueError):
            self.lib.set_rating("StarRPG", 6)

    def test_record_session_moves_backlog_to_playing(self):
        self.assertEqual(self.lib.get("puzzle").status, "未玩")
        self.lib.record_session("puzzle", 600)
        self.assertEqual(self.lib.get("puzzle").status, "在玩")
        self.lib.set_status("puzzle", "通关")
        self.lib.record_session("puzzle", 60)
        self.assertEqual(self.lib.get("puzzle").status, "通关")  # 不覆盖已定状态

    def test_pick_random_seeded_and_empty_pool(self):
        a = self.lib.pick_random(seed=7)
        b = self.lib.pick_random(seed=7)
        self.assertEqual(a.id, b.id)
        self.assertEqual(a.status, "未玩")
        for g in list(self.lib.games.values()):
            self.lib.set_status(g.id, "通关")
        with self.assertRaises(KeyError):
            self.lib.pick_random()  # 积压清空
        self.assertEqual(self.lib.pick_random(status="通关", seed=1).status, "通关")

    def test_duplicates_and_health(self):
        other = Path(self.tmp.name) / "elsewhere" / "star-rpg"
        other.mkdir(parents=True)
        exe = other / "game.sh"; exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
        self.lib.scan_and_add(other.parent)
        dups = self.lib.duplicates()
        self.assertEqual(len(dups), 1)
        self.assertEqual(len(dups[0]["games"]), 2)
        h = self.lib.health()
        self.assertEqual(h["duplicate_groups"], 1)
        self.assertIn("puzzle", h["no_cover"])
        self.assertNotIn("StarRPG", h["no_cover"])  # 有 cover.png

    def test_export_csv_json_and_cli_new_cmds(self):
        import csv as _csv, json as _json
        out = Path(self.tmp.name) / "list.csv"
        r = self.lib.export_library(out, "csv")
        self.assertEqual(r["count"], 3)
        rows = list(_csv.DictReader(out.read_text(encoding="utf-8-sig").splitlines()))
        self.assertEqual({x["name"] for x in rows}, {"StarRPG", "Speed Racing", "puzzle"})
        outj = Path(self.tmp.name) / "list.json"
        self.lib.export_library(outj, "json")
        self.assertEqual(len(_json.loads(outj.read_text(encoding="utf-8"))), 3)
        with self.assertRaises(ValueError):
            self.lib.export_library(out, "xml")
        store = str(self.store)
        self.assertEqual(cli_main(["--store", store, "status", "puzzle", "在玩"]), 0)
        self.assertEqual(cli_main(["--store", store, "rate", "puzzle", "5"]), 0)
        self.assertEqual(cli_main(["--store", store, "pick", "--seed", "3"]), 0)
        self.assertEqual(cli_main(["--store", store, "duplicates"]), 0)
        self.assertEqual(cli_main(["--store", store, "health"]), 0)
        self.assertEqual(cli_main(["--store", store, "export", str(out)]), 0)


class ArcadeEstimateTest(unittest.TestCase):
    """三档通关估计（手动录入、离线）：校验/剩余/进度/backlog-plan/旧库兼容。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_fake_games(Path(self.tmp.name) / "games")
        self.store = Path(self.tmp.name) / "lib.json"
        self.lib = GameLibrary(self.store)
        self.lib.scan_and_add(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_partial_and_order(self):
        self.assertEqual(validate_estimates(main=12), (12.0, None, None))
        self.assertEqual(validate_estimates(extra=20, completionist=35),
                         (None, 20.0, 35.0))
        self.assertEqual(validate_estimates(10, 10, 10), (10.0, 10.0, 10.0))
        for bad in [dict(main=-1), dict(main="abc"), dict(main=float("inf")),
                    dict(main=True), dict(main=20, extra=10),
                    dict(main=30, completionist=20), dict(extra=5, completionist=4)]:
            with self.assertRaises(ValueError, msg=str(bad)):
                validate_estimates(**bad)

    def test_set_partial_update_clear_and_persist(self):
        self.lib.set_estimates("StarRPG", main=12, extra=20, completionist=35)
        g = GameLibrary(self.store).get("StarRPG")  # 落盘重读
        self.assertEqual(g.estimates(),
                         {"main": 12.0, "extra": 20.0, "completionist": 35.0})
        self.lib.set_estimates("StarRPG", extra=25)  # 只更新一档，其余保留
        self.assertEqual(self.lib.get("StarRPG").estimates(),
                         {"main": 12.0, "extra": 25.0, "completionist": 35.0})
        with self.assertRaises(ValueError):  # 合并后递增被破坏 -> 报错且不改原值
            self.lib.set_estimates("StarRPG", main=99)
        self.assertEqual(self.lib.get("StarRPG").estimate_main_hours, 12.0)
        with self.assertRaises(ValueError):
            self.lib.set_estimates("StarRPG")  # 一档都不给
        self.lib.clear_estimates("StarRPG", tier="extra")
        self.assertEqual(self.lib.get("StarRPG").estimates(),
                         {"main": 12.0, "extra": None, "completionist": 35.0})
        self.lib.clear_estimates("StarRPG")
        self.assertTrue(all(v is None
                            for v in self.lib.get("StarRPG").estimates().values()))
        with self.assertRaises(ValueError):
            self.lib.clear_estimates("StarRPG", tier="speedrun")

    def test_remaining_and_progress(self):
        g = self.lib.get("puzzle")
        self.assertIsNone(remaining_hours(g))   # 无估计明示 None，不编造
        self.assertIsNone(progress_pct(g))
        self.lib.set_estimates("puzzle", main=10)
        self.lib.record_session("puzzle", 3 * 3600)
        g = self.lib.get("puzzle")
        self.assertAlmostEqual(remaining_hours(g), 7.0)
        self.assertAlmostEqual(progress_pct(g), 30.0)
        self.lib.record_session("puzzle", 20 * 3600)  # 超估计：剩余封底 0，进度可超 100
        self.assertEqual(remaining_hours(g), 0.0)
        self.assertAlmostEqual(progress_pct(g), 230.0)
        self.lib.set_estimates("puzzle", main=0)
        self.assertIsNone(progress_pct(self.lib.get("puzzle")))  # 估计 0 无法算百分比

    def test_backlog_plan_sort_filter_weeks_no_estimate(self):
        self.lib.set_estimates("StarRPG", main=40)
        self.lib.set_estimates("puzzle", main=6)
        self.lib.record_session("puzzle", 3600)       # 剩余 5h，状态变在玩
        # Speed Racing 无估计 -> 单独计数不混排
        plan = self.lib.backlog_plan(hours_per_week=5)
        self.assertEqual([x["name"] for x in plan["items"]], ["puzzle", "StarRPG"])
        self.assertEqual(plan["items"][0]["remaining_hours"], 5.0)
        self.assertEqual(plan["items"][0]["weeks"], 1.0)
        self.assertEqual(plan["total_remaining_hours"], 45.0)
        self.assertEqual(plan["estimated_weeks"], 9.0)
        self.assertEqual(plan["no_estimate"], ["Speed Racing"])
        self.assertEqual(plan["no_estimate_count"], 1)
        short = self.lib.backlog_plan(max_hours=8)    # 周末短游戏
        self.assertEqual([x["name"] for x in short["items"]], ["puzzle"])
        self.lib.set_status("puzzle", "通关")          # 通关/弃坑不进积压计划
        self.lib.set_status("StarRPG", "弃坑")
        plan2 = self.lib.backlog_plan()
        self.assertEqual(plan2["items"], [])
        self.assertEqual(plan2["no_estimate_count"], 1)
        with self.assertRaises(ValueError):
            self.lib.backlog_plan(hours_per_week=0)
        with self.assertRaises(ValueError):
            self.lib.backlog_plan(max_hours=-1)

    def test_search_max_main_hours(self):
        self.lib.set_estimates("puzzle", main=6)
        self.lib.set_estimates("StarRPG", main=40)
        names = [g.name for g in self.lib.search(max_main_hours=10)]
        self.assertEqual(names, ["puzzle"])  # 无估计的 Speed Racing 不混入
        with self.assertRaises(ValueError):
            self.lib.search(max_main_hours=-1)

    def test_old_library_without_estimate_fields(self):
        import json as _json
        data = _json.loads(self.store.read_text(encoding="utf-8"))
        for g in data["games"]:  # 模拟旧库：删掉估计字段
            for k in list(g):
                if k.startswith("estimate_"):
                    del g[k]
        self.store.write_text(_json.dumps(data, ensure_ascii=False),
                              encoding="utf-8")
        lib2 = GameLibrary(self.store)
        g = lib2.get("StarRPG")
        self.assertTrue(all(v is None for v in g.estimates().values()))
        self.assertIsNone(g.remaining_hours())
        self.assertEqual(lib2.backlog_plan()["no_estimate_count"], 3)

    def test_cli_estimate_and_backlog_plan(self):
        store = str(self.store)
        self.assertEqual(cli_main(["--store", store, "estimate", "puzzle",
                                   "--main", "6", "--extra", "9"]), 0)
        self.assertEqual(cli_main(["--store", store, "estimate", "puzzle"]), 0)
        self.assertEqual(cli_main(["--store", store, "estimate", "puzzle",
                                   "--main", "-2"]), 1)  # 非法报错
        self.assertEqual(cli_main(["--store", store, "backlog-plan",
                                   "--max-hours", "8",
                                   "--hours-per-week", "3"]), 0)
        self.assertEqual(cli_main(["--store", store, "list",
                                   "--max-main-hours", "10"]), 0)
        self.assertEqual(cli_main(["--store", store, "search", "",
                                   "--max-main-hours", "10"]), 0)
        self.assertEqual(cli_main(["--store", store, "estimate", "puzzle",
                                   "--clear-main"]), 0)
        g = GameLibrary(self.store).get("puzzle")
        self.assertEqual(g.estimates(),
                         {"main": None, "extra": 9.0, "completionist": None})
        self.assertEqual(cli_main(["--store", store, "estimate", "puzzle",
                                   "--clear"]), 0)
        self.assertTrue(all(v is None for v in
                            GameLibrary(self.store).get("puzzle").estimates().values()))


if __name__ == "__main__":
    unittest.main()
