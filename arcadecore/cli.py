"""CLI：扫描/列表/搜索/收藏/分类/标签/预览/启动(需--yes)/时长/最近/统计。"""
import argparse, json, sys
from .core import (GameLibrary, CATEGORIES, STATUSES, VERSION, format_duration,
                   ESTIMATE_TIERS, ESTIMATE_TIER_LABELS)


def _fmt(g):
    star = "★" if g.favorite else " "
    cover = "封面图" if g.cover_info()["type"] == "image" else g.cover_info()["label"]
    tags = ",".join(g.tags) if g.tags else "-"
    rating = f" ★{g.rating:g}" if g.rating else ""
    est = ""
    if any(v is not None for v in g.estimates().values()):
        parts = [f"{ESTIMATE_TIER_LABELS[t]}{g.estimates()[t]:g}h"
                 for t in ESTIMATE_TIERS if g.estimates()[t] is not None]
        rem = g.remaining_hours("main")
        pct = g.progress_pct("main")
        est = " 估计:" + "/".join(parts)
        if rem is not None:
            est += f" 剩余主线:{rem:g}h"
        if pct is not None:
            est += f" 主线进度:{pct:.0f}%"
    return (f"{star} {g.name}  [{g.category}/{g.platform}/{g.status}{rating}] 标签:{tags} "
            f"时长:{g.playtime_text()} 启动:{g.launch_count}次{est} id:{g.id}\n"
            f"    {cover}  路径:{g.path}")


def main(argv=None, lib=None):
    p = argparse.ArgumentParser(prog="puppy-arcade", description="小狗游戏厅：本地游戏库管理（只管理你自己的游戏）")
    p.add_argument("--store", help="库文件路径（默认 ~/.puppy-arcade/library.json）")
    p.add_argument("--version", action="version", version=f"puppy-arcade {VERSION}")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("scan", help="扫描目录入库"); s.add_argument("root")
    s.add_argument("--depth", type=int, default=4); s.add_argument("--all", action="store_true", help="连安装/卸载等辅助程序也收")
    a = sub.add_parser("add", help="手动添加一个游戏文件"); a.add_argument("path")
    a.add_argument("--name"); a.add_argument("--category", choices=CATEGORIES)
    a.add_argument("--tags", help="逗号分隔"); a.add_argument("--args", default="")
    li = sub.add_parser("list", help="列出全部"); li.add_argument("--sort", default="name", choices=["name", "playtime", "recent", "added", "rating"])
    li.add_argument("--status", choices=STATUSES); li.add_argument("--min-rating", type=float)
    li.add_argument("--max-main-hours", type=float, help="只列主线估计≤该小时的（无估计不列）")
    se = sub.add_parser("search", help="搜索"); se.add_argument("query", nargs="?", default="")
    se.add_argument("--category"); se.add_argument("--tag"); se.add_argument("--favorite", action="store_true")
    se.add_argument("--sort", default="name", choices=["name", "playtime", "recent", "added", "rating"])
    se.add_argument("--status", choices=STATUSES); se.add_argument("--min-rating", type=float)
    se.add_argument("--max-main-hours", type=float, help="只列主线估计≤该小时的（无估计不列）")
    sub.add_parser("favorites", help="收藏列表")
    r = sub.add_parser("recent", help="最近游玩"); r.add_argument("--limit", type=int, default=10)
    f = sub.add_parser("favorite", help="切换收藏"); f.add_argument("game")
    c = sub.add_parser("category", help="设置分类"); c.add_argument("game"); c.add_argument("category", choices=CATEGORIES)
    t = sub.add_parser("tag", help="加标签"); t.add_argument("game"); t.add_argument("tags", help="逗号分隔")
    pv = sub.add_parser("preview", help="预览启动命令（不执行）"); pv.add_argument("game")
    la = sub.add_parser("launch", help="启动游戏（必须 --yes 确认）"); la.add_argument("game")
    la.add_argument("--yes", action="store_true", help="确认启动"); la.add_argument("--wait", action="store_true", help="等游戏结束并记录时长")
    rc = sub.add_parser("record", help="手动补记时长（分钟）"); rc.add_argument("game"); rc.add_argument("minutes", type=float)
    rm = sub.add_parser("remove", help="从库中移除（不删文件）"); rm.add_argument("game")
    sub.add_parser("stats", help="统计"); sub.add_parser("prune", help="清理已失效条目")
    st = sub.add_parser("status", help="设置游玩状态"); st.add_argument("game"); st.add_argument("status", choices=STATUSES)
    ra = sub.add_parser("rate", help="评分 0~5（0.5 步进，0=清除）"); ra.add_argument("game"); ra.add_argument("rating", type=float)
    no = sub.add_parser("note", help="写个人笔记"); no.add_argument("game"); no.add_argument("text")
    pk = sub.add_parser("pick", help="随机挑一款（默认未玩积压）")
    pk.add_argument("--status", choices=STATUSES, default="未玩"); pk.add_argument("--category", choices=CATEGORIES)
    pk.add_argument("--seed", type=int, help="给定种子结果可复现")
    sub.add_parser("duplicates", help="疑似重复检测（只报告不删除）")
    sub.add_parser("health", help="库健康检查（缺封面/未分类/积压等）")
    ex = sub.add_parser("export", help="导出清单 CSV/JSON"); ex.add_argument("path")
    ex.add_argument("--format", choices=["csv", "json"], default="csv")
    es = sub.add_parser("estimate", help="手动录入通关估计小时（主线/主线+支线/全收集，离线不联网）")
    es.add_argument("game")
    es.add_argument("--main", type=float, help="主线估计小时")
    es.add_argument("--extra", type=float, help="主线+支线估计小时")
    es.add_argument("--completionist", type=float, help="全收集估计小时")
    es.add_argument("--clear", action="store_true", help="清除三档估计")
    es.add_argument("--clear-main", action="store_true", help="只清除主线估计")
    es.add_argument("--clear-extra", action="store_true", help="只清除主线+支线估计")
    es.add_argument("--clear-completionist", action="store_true", help="只清除全收集估计")
    bp = sub.add_parser("backlog-plan", help="积压计划：未通关按剩余估计升序（短游戏优先）")
    bp.add_argument("--max-hours", type=float, help="只列剩余≤该小时的短游戏")
    bp.add_argument("--hours-per-week", type=float, help="每周可玩小时，算预计周数")
    bp.add_argument("--tier", choices=list(ESTIMATE_TIERS), default="main",
                    help="按哪档剩余排（默认 main 主线）")
    sub.add_parser("gui", help="打开图形界面")
    args = p.parse_args(argv)
    lib = lib or GameLibrary(args.store)
    try:
        if args.cmd == "scan":
            print(json.dumps(lib.scan_and_add(args.root, args.depth, args.all), ensure_ascii=False))
        elif args.cmd == "add":
            g = lib.add_game(args.path, args.name, args.category,
                             [x for x in (args.tags or "").split(",") if x.strip()], args.args)
            print(_fmt(g))
        elif args.cmd in ("list", "search"):
            q = getattr(args, "query", "") or ""
            games = lib.search(q, getattr(args, "category", None), getattr(args, "tag", None),
                               getattr(args, "favorite", False), args.sort,
                               status=getattr(args, "status", None),
                               min_rating=getattr(args, "min_rating", None),
                               max_main_hours=getattr(args, "max_main_hours", None))
            print("\n".join(_fmt(g) for g in games) or "（空）")
        elif args.cmd == "favorites":
            print("\n".join(_fmt(g) for g in lib.favorites()) or "（暂无收藏）")
        elif args.cmd == "recent":
            print("\n".join(_fmt(g) for g in lib.recent(args.limit)) or "（还没玩过）")
        elif args.cmd == "favorite":
            g = lib.toggle_favorite(args.game); print(f"{'已收藏' if g.favorite else '已取消收藏'}：{g.name}")
        elif args.cmd == "category":
            print(_fmt(lib.set_category(args.game, args.category)))
        elif args.cmd == "tag":
            print(_fmt(lib.add_tags(args.game, args.tags.split(","))))
        elif args.cmd == "preview":
            cmd = lib.preview_launch(args.game)
            print(f"将执行（预览，未运行）：{cmd['preview']}\n工作目录：{cmd['cwd']}")
        elif args.cmd == "launch":
            if not args.yes:
                cmd = lib.preview_launch(args.game)
                print(f"未启动。命令预览：{cmd['preview']}\n确认无误后加 --yes 再运行。")
                return 2
            res = lib.launch(args.game, confirm=True, wait=args.wait)
            if args.wait:
                print(f"已结束：{res['game'].name} 本次 {format_duration(res['seconds'])}，累计 {res['game'].playtime_text()}")
            else:
                print(f"已启动：{res['game'].name}（未等待结束，本次时长不会自动记录；加 --wait 可自动计时）")
        elif args.cmd == "record":
            g = lib.record_session(args.game, args.minutes * 60)
            print(f"已补记：{g.name} 累计时长 {g.playtime_text()}")
        elif args.cmd == "remove":
            print(f"已移除（文件未删）：{lib.remove(args.game).name}")
        elif args.cmd == "stats":
            print(json.dumps(lib.stats(), ensure_ascii=False, indent=2))
        elif args.cmd == "prune":
            gone = lib.prune_missing(); print(f"清理失效条目 {len(gone)} 个")
        elif args.cmd == "status":
            print(_fmt(lib.set_status(args.game, args.status)))
        elif args.cmd == "rate":
            print(_fmt(lib.set_rating(args.game, args.rating)))
        elif args.cmd == "note":
            print(_fmt(lib.set_note(args.game, args.text)))
        elif args.cmd == "pick":
            g = lib.pick_random(status=args.status, category=args.category, seed=args.seed)
            print("🎲 今天就玩它："); print(_fmt(g))
        elif args.cmd == "duplicates":
            dups = lib.duplicates()
            print(f"疑似重复 {len(dups)} 组（只报告，未做任何合并/删除）：")
            for d in dups:
                print(f"- {d['name']}")
                for g in d["games"]:
                    print(f"    {g['path']}  时长{g['playtime_seconds']:.0f}s id:{g['id']}")
        elif args.cmd == "health":
            print(json.dumps(lib.health(), ensure_ascii=False, indent=2))
        elif args.cmd == "export":
            print(json.dumps(lib.export_library(args.path, args.format), ensure_ascii=False))
        elif args.cmd == "estimate":
            clears = [t for t, flag in (("main", args.clear_main),
                                        ("extra", args.clear_extra),
                                        ("completionist", args.clear_completionist)) if flag]
            if args.clear:
                g = lib.clear_estimates(args.game)
            elif clears:
                g = lib.get(args.game)
                for t in clears:
                    g = lib.clear_estimates(g.id, tier=t)
            elif args.main is not None or args.extra is not None \
                    or args.completionist is not None:
                g = lib.set_estimates(args.game, main=args.main, extra=args.extra,
                                      completionist=args.completionist)
            else:
                g = lib.get(args.game)  # 无参数=只查看当前估计
            print(_fmt(g))
            if all(v is None for v in g.estimates().values()):
                print("估计：未录入（手动录入示例：estimate <游戏> --main 12 --extra 20 --completionist 35）")
            else:
                for t in ESTIMATE_TIERS:
                    rem, pct = g.remaining_hours(t), g.progress_pct(t)
                    if rem is None:
                        print(f"  {ESTIMATE_TIER_LABELS[t]}：未录入")
                    else:
                        print(f"  {ESTIMATE_TIER_LABELS[t]}：估计 {g.estimates()[t]:g}h，"
                              f"剩余 {rem:g}h" + (f"，进度 {pct:.0f}%" if pct is not None else ""))
        elif args.cmd == "backlog-plan":
            plan = lib.backlog_plan(max_hours=args.max_hours,
                                    hours_per_week=args.hours_per_week,
                                    tier=args.tier)
            label = ESTIMATE_TIER_LABELS[plan["tier"]]
            print(f"积压计划（按剩余{label}升序，估计为手动录入、离线计算）：")
            for i, x in enumerate(plan["items"], 1):
                line = (f"{i}. {x['name']} [{x['status']}] 已玩 {x['played_hours']:g}h / "
                        f"{label}估计 {x['estimate_hours']:g}h，剩余 {x['remaining_hours']:g}h")
                if x["progress_pct"] is not None:
                    line += f"，进度 {x['progress_pct']:g}%"
                if x["weeks"] is not None:
                    line += f"，约 {x['weeks']:g} 周"
                print(line)
            if not plan["items"]:
                print("（没有符合条件的已录入估计的积压游戏）")
            total = f"合计剩余 {plan['total_remaining_hours']:g}h"
            if plan["estimated_weeks"] is not None:
                total += f"，按每周 {plan['hours_per_week']:g}h 约 {plan['estimated_weeks']:g} 周清完"
            print(total)
            print(f"无{label}估计（未混排）：{plan['no_estimate_count']} 个"
                  + (f"（{', '.join(plan['no_estimate'])}）" if plan["no_estimate"] else ""))
        elif args.cmd == "gui":
            from .gui import run_gui; run_gui(lib)
        else:
            p.print_help(); return 2
    except (KeyError, ValueError, FileNotFoundError, PermissionError) as e:
        print(f"错误：{e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
