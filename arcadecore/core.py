"""小狗游戏厅核心：本地游戏库扫描/分类/标签/收藏/搜索/最近/时长/启动命令。

只管理用户自己已有的游戏文件，不内置 ROM、不内置模拟器、不下载盗版内容。
纯标准库。启动真实命令必须显式 confirm=True，且路径须通过沙箱校验。
"""
from __future__ import annotations
import csv, hashlib, io, json, math, os, random, re, shlex, subprocess, time
from dataclasses import dataclass, field, asdict
from pathlib import Path

VERSION = "1.0.0"
# 可执行/可启动文件（用户自有程序）。不收录 ROM 扩展名，避免变成盗版 ROM 库。
EXEC_EXTS = {".exe", ".bat", ".cmd", ".sh", ".appimage", ".lnk", ".url"}
COVER_NAMES = ("cover", "boxart", "poster", "folder", "icon", "artwork")
COVER_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
# 扫描时默认跳过的辅助程序（安装/卸载/崩溃上报等），include_all=True 可保留
SKIP_KEYWORDS = ("uninstall", "unins", "setup", "installer", "crash", "updater",
                 "update", "redist", "vcredist", "dxsetup", "config", "settings")
STATUSES = ["未玩", "在玩", "通关", "搁置", "弃坑"]  # 学 Backlog Zero/Gamery 的积压状态
# 通关时长三档（学 HowLongToBeat 的 Main / Main+Extras / Completionist 分档思路）：
# 只接受用户手动录入的估计小时，绝不联网抓取、绝不编造；未录入就是 None。
ESTIMATE_TIERS = ("main", "extra", "completionist")
ESTIMATE_TIER_LABELS = {"main": "主线", "extra": "主线+支线", "completionist": "全收集"}
CATEGORIES = ["未分类", "动作", "角色扮演", "策略", "模拟", "竞速", "体育",
              "冒险", "解谜", "射击", "休闲", "独立", "其他"]
# 从路径/名称关键词推断分类（学 Playnite/Steam 标签思路，自己实现）
_CATEGORY_HINTS = [
    ("角色扮演", ("rpg", "角色扮演", "jrpg")),
    ("竞速", ("racing", "race", "竞速", "赛车", "drift")),
    ("射击", ("fps", "shooter", "射击", "枪战")),
    ("策略", ("strategy", "策略", "rts", "tactics")),
    ("模拟", ("simulator", "simulation", "模拟", "farming", "农场")),
    ("体育", ("football", "soccer", "basketball", "体育", "足球", "篮球")),
    ("解谜", ("puzzle", "解谜", "益智")),
    ("冒险", ("adventure", "冒险")),
    ("动作", ("action", "动作", "platformer", "平台跳跃")),
    ("休闲", ("casual", "休闲", "party", "派对")),
    ("独立", ("indie", "独立")),
]
_PLACEHOLDER_COLORS = ["#e74c3c", "#e67e22", "#f1c40f", "#2ecc71", "#1abc9c",
                       "#3498db", "#9b59b6", "#e91e63", "#795548", "#607d8b"]


def default_store_path():
    base = os.environ.get("PUPPY_ARCADE_HOME")
    if base:
        return Path(base) / "library.json"
    return Path.home() / ".puppy-arcade" / "library.json"


def game_id_for(path) -> str:
    return hashlib.sha1(str(Path(path).expanduser().resolve()).encode("utf-8")).hexdigest()[:16]


def clean_name(stem: str) -> str:
    s = re.sub(r"[_\-.]+", " ", stem).strip()
    s = re.sub(r"\s+", " ", s)
    return s or stem


def infer_category(path) -> str:
    low = str(path).lower()
    for cat, hints in _CATEGORY_HINTS:
        if any(h in low for h in hints):
            return cat
    return "未分类"


def platform_of(path) -> str:
    ext = Path(path).suffix.lower()
    if ext in (".exe", ".bat", ".cmd", ".lnk"):
        return "Windows"
    if ext in (".sh", ".appimage"):
        return "Linux"
    if str(path).lower().endswith(".app"):
        return "macOS"
    return "本机"


def find_cover(exe_path):
    """同目录找 cover/boxart/poster/folder 等封面图；找不到返回 None（用占位）。"""
    d = Path(exe_path).parent
    if not d.is_dir():
        return None
    try:
        files = {p.name.lower(): p for p in d.iterdir() if p.is_file()}
    except OSError:
        return None
    for name in COVER_NAMES:
        for ext in COVER_EXTS:
            if name + ext in files:
                return str(files[name + ext])
    stem = Path(exe_path).stem.lower()
    for ext in COVER_EXTS:
        if stem + ext in files:
            return str(files[stem + ext])
    return None


def cover_placeholder(name: str) -> dict:
    """无封面时的占位：首字/首字母 + 确定性配色（学 LaunchBox/Playnite 封面墙的降级）。"""
    n = (name or "?").strip()
    initials = n[:2].upper() if n else "?"
    idx = int(hashlib.md5(n.encode("utf-8")).hexdigest(), 16) % len(_PLACEHOLDER_COLORS)
    return {"initials": initials, "color": _PLACEHOLDER_COLORS[idx],
            "label": f"[{initials}] {n}"}


def is_launchable(p: Path) -> bool:
    if p.is_dir():
        return p.suffix.lower() == ".app"  # macOS .app 包
    ext = p.suffix.lower()
    if ext in EXEC_EXTS:
        return True
    # Unix 无扩展名且有可执行位
    if not ext and os.name != "nt":
        try:
            return p.is_file() and os.access(p, os.X_OK)
        except OSError:
            return False
    return False


def scan_directory(root, max_depth=4, include_all=False):
    """递归扫描目录，返回 Game 列表（不落盘）。跳过隐藏目录与辅助程序。"""
    root = Path(root).expanduser()
    if not root.exists():
        raise FileNotFoundError(f"扫描目录不存在：{root}")
    found, seen = [], set()
    if root.is_file():
        candidates = [root]
        for p in candidates:
            g = _game_from_path(p, root.parent)
            if g:
                found.append(g)
        return found
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        try:
            depth = len(d.resolve().relative_to(root_res).parts)
        except ValueError:
            depth = 99
        # 剪枝：隐藏目录、过深、.app 包内部
        dirnames[:] = [x for x in dirnames
                       if not x.startswith(".") and depth < max_depth]
        for name in list(dirnames):
            if name.lower().endswith(".app"):
                g = _game_from_path(d / name, root)
                if g and g.id not in seen:
                    seen.add(g.id); found.append(g)
                dirnames.remove(name)
        for fn in filenames:
            p = d / fn
            if not is_launchable(p):
                continue
            low = p.stem.lower()
            if not include_all and any(k in low for k in SKIP_KEYWORDS):
                continue
            g = _game_from_path(p, root)
            if g and g.id not in seen:
                seen.add(g.id); found.append(g)
    found.sort(key=lambda g: g.name.lower())
    return found


def _game_from_path(p: Path, root):
    try:
        rp = p.resolve()
    except OSError:
        rp = p
    # 目录识别：游戏名优先取父目录名（常见 Games/<游戏名>/game.exe 布局），
    # 但 exe 本身名字更具体时用 exe 名。此处规则：父目录 != 扫描根且 exe 名
    # 是泛称（game/launcher/main/play）时用父目录名。
    stem = p.stem
    if stem.lower() in ("game", "launcher", "main", "play", "start", "client") \
            and p.parent.resolve() != Path(root).resolve():
        name = clean_name(p.parent.name)
    else:
        name = clean_name(stem)
    return Game(id=game_id_for(rp), name=name, path=str(rp),
                category=infer_category(rp), platform=platform_of(rp),
                cover=find_cover(rp), source_root=str(Path(root).resolve()))


@dataclass
class Game:
    id: str
    name: str
    path: str
    category: str = "未分类"
    platform: str = "本机"
    tags: list = field(default_factory=list)
    favorite: bool = False
    cover: object = None
    args: str = ""
    source_root: str = ""
    playtime_seconds: float = 0.0
    launch_count: int = 0
    last_played: object = None  # epoch 秒或 None
    added_at: float = field(default_factory=time.time)
    sessions: list = field(default_factory=list)  # [{started, seconds}]
    status: str = "未玩"        # STATUSES 之一（旧库文件无此字段时取默认）
    rating: float = 0.0         # 0=未评分，0.5~5 半星步进
    note: str = ""              # 个人笔记（学 Segame 的 notes，纯本地）
    # 手动录入的通关估计小时（旧库无此字段时取 None=未录入，不编造）
    estimate_main_hours: object = None
    estimate_extra_hours: object = None
    estimate_completionist_hours: object = None

    @property
    def exists(self):
        return Path(self.path).exists()

    def cover_info(self):
        if self.cover and Path(self.cover).exists():
            return {"type": "image", "path": self.cover}
        ph = cover_placeholder(self.name)
        return {"type": "placeholder", **ph}

    def playtime_text(self):
        return format_duration(self.playtime_seconds)

    def estimates(self):
        return {t: getattr(self, f"estimate_{t}_hours") for t in ESTIMATE_TIERS}

    def estimate_hours(self, tier="main"):
        return estimate_hours(self, tier)

    def remaining_hours(self, tier="main"):
        return remaining_hours(self, tier)

    def progress_pct(self, tier="main"):
        return progress_pct(self, tier)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


def _check_tier(tier):
    if tier not in ESTIMATE_TIERS:
        raise ValueError(f"未知估计档位：{tier}（可选：{'/'.join(ESTIMATE_TIERS)}）")
    return tier


def validate_estimates(main=None, extra=None, completionist=None):
    """校验三档估计小时，返回 (main, extra, completionist) 规范化三元组。

    允许只填部分档位（其余 None=未录入）；已填的须是非负有限数字，且按
    主线 ≤ 主线+支线 ≤ 全收集 递增（跨档比较，跳过未填档）。非法抛 ValueError。
    """
    vals = []
    for tier, v in zip(ESTIMATE_TIERS, (main, extra, completionist)):
        if v is None:
            vals.append(None)
            continue
        if isinstance(v, bool):
            raise ValueError(f"{ESTIMATE_TIER_LABELS[tier]}估计须是非负小时数")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{ESTIMATE_TIER_LABELS[tier]}估计须是非负小时数：{v!r}")
        if not math.isfinite(f) or f < 0:
            raise ValueError(f"{ESTIMATE_TIER_LABELS[tier]}估计须是非负小时数：{v!r}")
        vals.append(f)
    present = [(t, v) for t, v in zip(ESTIMATE_TIERS, vals) if v is not None]
    for (t1, v1), (t2, v2) in zip(present, present[1:]):
        if v2 < v1:
            raise ValueError(
                f"估计时长应递增：{ESTIMATE_TIER_LABELS[t2]}（{v2:g}h）"
                f"不能小于{ESTIMATE_TIER_LABELS[t1]}（{v1:g}h）")
    return tuple(vals)


def estimate_hours(game, tier="main"):
    """该档手动估计小时；未录入返回 None（不编造）。"""
    _check_tier(tier)
    v = getattr(game, f"estimate_{tier}_hours", None)
    return None if v is None else float(v)


def remaining_hours(game, tier="main"):
    """剩余估计 = 估计 - 已玩时长，封底 0；无估计返回 None。"""
    est = estimate_hours(game, tier)
    if est is None:
        return None
    return max(0.0, est - float(game.playtime_seconds or 0) / 3600.0)


def progress_pct(game, tier="main"):
    """已玩时长占该档估计的百分比（可超 100，表示已超估计）；
    无估计或估计为 0 时返回 None，明示无法计算。"""
    est = estimate_hours(game, tier)
    if not est:
        return None
    return 100.0 * (float(game.playtime_seconds or 0) / 3600.0) / est


def format_duration(seconds) -> str:
    s = int(round(float(seconds or 0)))
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分钟"
    h, m = divmod(s // 60, 60)
    return f"{h} 小时 {m} 分钟" if m else f"{h} 小时"


class SandboxError(ValueError):
    pass


def check_sandbox(path, allowed_roots=None):
    """路径沙箱：文件须存在；若给了允许根目录，解析后路径必须在其中（防 ../ 逃逸/符号链接逃逸）。"""
    p = Path(path).expanduser()
    if not p.exists():
        raise SandboxError(f"游戏文件不存在：{path}")
    rp = p.resolve()
    if allowed_roots:
        roots = [Path(r).expanduser().resolve() for r in allowed_roots]
        if not any(rp == r or r in rp.parents for r in roots):
            raise SandboxError(f"路径不在允许的游戏目录内，已拦截：{rp}")
    return rp


def build_launch_command(game: Game, allowed_roots=None):
    """构造启动命令（不执行）。返回 dict: argv/cwd/preview。无 shell，参数经 shlex 切分。"""
    roots = allowed_roots
    if roots is None and game.source_root:
        roots = [game.source_root]
    rp = check_sandbox(game.path, roots)
    extra = shlex.split(game.args) if game.args else []
    # 拦截明显危险的参数注入（shell 元字符在无 shell 时本无害，但仍拒绝以免误导）
    for a in extra:
        if any(ch in a for ch in (";", "&&", "||", "`", "$(")):
            raise SandboxError(f"启动参数含不允许的字符：{a}")
    if rp.suffix.lower() == ".app":
        argv = ["open", str(rp)] + (["--args"] + extra if extra else [])
        cwd = str(rp.parent)
    elif rp.suffix.lower() == ".sh":
        argv = ["bash", str(rp)] + extra
        cwd = str(rp.parent)
    elif rp.suffix.lower() in (".bat", ".cmd"):
        argv = ["cmd", "/c", str(rp)] + extra
        cwd = str(rp.parent)
    else:
        argv = [str(rp)] + extra
        cwd = str(rp.parent)
    preview = " ".join(shlex.quote(a) for a in argv)
    return {"argv": argv, "cwd": cwd, "preview": preview, "game_id": game.id,
            "name": game.name}


class GameLibrary:
    """本地 JSON 存储：游戏、收藏、标签、分类、时长、最近游玩。"""

    def __init__(self, store_path=None):
        self.store_path = Path(store_path) if store_path else default_store_path()
        self.games = {}  # id -> Game
        self.roots = []
        self.load()

    # ---------- 存储 ----------
    def load(self):
        if self.store_path.exists():
            try:
                data = json.loads(self.store_path.read_text(encoding="utf-8"))
                self.games = {g["id"]: Game.from_dict(g) for g in data.get("games", [])}
                self.roots = data.get("roots", [])
            except (ValueError, KeyError, TypeError):
                self.games, self.roots = {}, []
        return self

    def save(self):
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": VERSION, "roots": self.roots,
                "games": [g.to_dict() for g in self.games.values()]}
        tmp = self.store_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.store_path)
        return self.store_path

    # ---------- 入库 ----------
    def add_game(self, path, name=None, category=None, tags=None, args=""):
        p = Path(path).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"游戏文件不存在：{path}")
        g = _game_from_path(p, p.parent)
        if g.id in self.games:
            g = self.games[g.id]
        else:
            self.games[g.id] = g
        if name:
            g.name = name
        if category:
            self.set_category(g.id, category, save=False)
        if tags:
            g.tags = sorted(set(tags))
        if args:
            g.args = args
        self.save()
        return g

    def scan_and_add(self, root, max_depth=4, include_all=False):
        """扫描并合并：已有游戏保留收藏/标签/时长等用户数据，只更新封面/平台。"""
        root_res = str(Path(root).expanduser().resolve())
        if root_res not in self.roots:
            self.roots.append(root_res)
        added, updated = 0, 0
        for g in scan_directory(root, max_depth=max_depth, include_all=include_all):
            if g.id in self.games:
                old = self.games[g.id]
                old.cover = g.cover or old.cover
                old.platform = g.platform
                old.source_root = g.source_root
                updated += 1
            else:
                self.games[g.id] = g
                added += 1
        self.save()
        return {"added": added, "updated": updated, "total": len(self.games),
                "root": root_res}

    def remove(self, game_id):
        g = self.get(game_id)
        del self.games[g.id]
        self.save()
        return g

    def prune_missing(self):
        gone = [g for g in self.games.values() if not g.exists]
        for g in gone:
            del self.games[g.id]
        if gone:
            self.save()
        return gone

    # ---------- 查询 ----------
    def get(self, key):
        """按 id 或名称（不区分大小写、唯一子串）取游戏。"""
        if key in self.games:
            return self.games[key]
        low = str(key).lower()
        exact = [g for g in self.games.values() if g.name.lower() == low]
        if len(exact) == 1:
            return exact[0]
        part = [g for g in self.games.values() if low in g.name.lower()]
        if len(part) == 1:
            return part[0]
        if not part and not exact:
            raise KeyError(f"找不到游戏：{key}")
        raise KeyError(f"名称不唯一，请用 id：{key}（匹配 {len(part or exact)} 个）")

    def search(self, query="", category=None, tag=None, favorite_only=False,
               sort="name", status=None, min_rating=None, max_main_hours=None):
        if max_main_hours is not None and (
                isinstance(max_main_hours, bool)
                or not math.isfinite(float(max_main_hours))
                or float(max_main_hours) < 0):
            raise ValueError("max_main_hours 须是非负小时数")
        q = (query or "").lower().strip()
        out = []
        for g in self.games.values():
            if category and g.category != category:
                continue
            if tag and tag not in g.tags:
                continue
            if favorite_only and not g.favorite:
                continue
            if status and g.status != status:
                continue
            if min_rating is not None and (g.rating or 0) < float(min_rating):
                continue
            if max_main_hours is not None:
                # 按主线估计筛短游戏：无估计的不混进来（不编造时长）
                est = estimate_hours(g, "main")
                if est is None or est > float(max_main_hours):
                    continue
            if q and q not in g.name.lower() and q not in g.path.lower() \
                    and not any(q in t.lower() for t in g.tags) \
                    and q not in g.category.lower():
                continue
            out.append(g)
        if sort == "playtime":
            out.sort(key=lambda g: -g.playtime_seconds)
        elif sort == "recent":
            out.sort(key=lambda g: -(g.last_played or 0))
        elif sort == "rating":
            out.sort(key=lambda g: (-(g.rating or 0), g.name.lower()))
        elif sort == "added":
            out.sort(key=lambda g: -g.added_at)
        else:
            out.sort(key=lambda g: g.name.lower())
        return out

    def favorites(self):
        return self.search(favorite_only=True, sort="recent")

    def recent(self, limit=10):
        played = [g for g in self.games.values() if g.last_played]
        played.sort(key=lambda g: -g.last_played)
        return played[:limit]

    def categories(self):
        counts = {}
        for g in self.games.values():
            counts[g.category] = counts.get(g.category, 0) + 1
        return counts

    def all_tags(self):
        counts = {}
        for g in self.games.values():
            for t in g.tags:
                counts[t] = counts.get(t, 0) + 1
        return counts

    def stats(self):
        return {"total": len(self.games),
                "favorites": sum(1 for g in self.games.values() if g.favorite),
                "total_playtime_seconds": sum(g.playtime_seconds for g in self.games.values()),
                "total_playtime": format_duration(
                    sum(g.playtime_seconds for g in self.games.values())),
                "total_launches": sum(g.launch_count for g in self.games.values()),
                "categories": self.categories(), "tags": self.all_tags(),
                "missing": sum(1 for g in self.games.values() if not g.exists),
                "statuses": {st: sum(1 for g in self.games.values() if g.status == st)
                             for st in STATUSES},
                "backlog": sum(1 for g in self.games.values() if g.status == "未玩"),
                "rated": sum(1 for g in self.games.values() if g.rating),
                "avg_rating": (round(sum(g.rating for g in self.games.values() if g.rating)
                               / max(1, sum(1 for g in self.games.values() if g.rating)), 2)
                               if any(g.rating for g in self.games.values()) else 0),
                "completion_pct": (round(100.0 * sum(1 for g in self.games.values()
                                   if g.status == "通关") / len(self.games), 1)
                                   if self.games else 0),
                "with_main_estimate": sum(1 for g in self.games.values()
                                          if estimate_hours(g, "main") is not None)}

    # ---------- 整理 ----------
    def toggle_favorite(self, key):
        g = self.get(key)
        g.favorite = not g.favorite
        self.save()
        return g

    def set_favorite(self, key, value=True):
        g = self.get(key)
        g.favorite = bool(value)
        self.save()
        return g

    def set_category(self, key, category, save=True):
        if category not in CATEGORIES:
            raise ValueError(f"未知分类：{category}（可选：{'/'.join(CATEGORIES)}）")
        g = self.get(key)
        g.category = category
        if save:
            self.save()
        return g

    def add_tags(self, key, tags):
        g = self.get(key)
        for t in tags:
            t = str(t).strip()
            if t and t not in g.tags:
                g.tags.append(t)
        g.tags.sort()
        self.save()
        return g

    def remove_tags(self, key, tags):
        g = self.get(key)
        g.tags = [t for t in g.tags if t not in tags]
        self.save()
        return g

    def rename(self, key, name):
        g = self.get(key)
        if not str(name).strip():
            raise ValueError("名称不能为空")
        g.name = str(name).strip()
        self.save()
        return g

    def set_status(self, key, status):
        if status not in STATUSES:
            raise ValueError(f"未知状态：{status}（可选：{'/'.join(STATUSES)}）")
        g = self.get(key); g.status = status; self.save(); return g

    def set_rating(self, key, rating):
        try:
            r = float(rating)
        except (TypeError, ValueError):
            raise ValueError("评分须是 0~5 的数字（0=清除评分）")
        if not 0 <= r <= 5 or abs(r * 2 - round(r * 2)) > 1e-9:
            raise ValueError("评分须在 0~5 且为 0.5 的倍数")
        g = self.get(key); g.rating = r; self.save(); return g

    def set_note(self, key, note):
        g = self.get(key); g.note = str(note)[:2000]; self.save(); return g

    def set_estimates(self, key, main=None, extra=None, completionist=None):
        """手动录入/更新三档估计小时（学 HLTB 三档，纯手动、离线、不编造）。

        传 None 的档位保持原值（只更新给了的档）；校验合并后的三档
        （非负、递增），非法抛 ValueError 且不改动原值。清除用 clear_estimates。
        """
        if main is None and extra is None and completionist is None:
            raise ValueError("至少给一档估计小时（main/extra/completionist），清除请用 clear_estimates")
        g = self.get(key)
        merged = validate_estimates(
            g.estimate_main_hours if main is None else main,
            g.estimate_extra_hours if extra is None else extra,
            g.estimate_completionist_hours if completionist is None else completionist)
        (g.estimate_main_hours, g.estimate_extra_hours,
         g.estimate_completionist_hours) = merged
        self.save()
        return g

    def clear_estimates(self, key, tier=None):
        """清除估计：tier 给定只清该档，否则三档全清。"""
        g = self.get(key)
        tiers = [_check_tier(tier)] if tier else list(ESTIMATE_TIERS)
        for t in tiers:
            setattr(g, f"estimate_{t}_hours", None)
        self.save()
        return g

    def backlog_plan(self, max_hours=None, hours_per_week=None, tier="main"):
        """积压计划（学 HLTB 按时长筛积压/短游戏周末可通关）：未通关且未弃坑的
        游戏按该档剩余估计升序排；max_hours 只留剩余 ≤ 该值的短游戏；
        hours_per_week 给定则算每款与总计预计周数。无估计的单独计数列名，
        不混排、不编造时长。"""
        _check_tier(tier)
        if max_hours is not None and (isinstance(max_hours, bool)
                                      or not math.isfinite(float(max_hours))
                                      or float(max_hours) < 0):
            raise ValueError("max_hours 须是非负小时数")
        if hours_per_week is not None and (isinstance(hours_per_week, bool)
                                           or not math.isfinite(float(hours_per_week))
                                           or float(hours_per_week) <= 0):
            raise ValueError("hours_per_week 须是正数")
        items, no_estimate = [], []
        for g in self.games.values():
            if g.status in ("通关", "弃坑"):
                continue
            rem = remaining_hours(g, tier)
            if rem is None:
                no_estimate.append(g.name)
                continue
            if max_hours is not None and rem > float(max_hours):
                continue
            items.append({
                "id": g.id, "name": g.name, "status": g.status,
                "estimate_hours": estimate_hours(g, tier),
                "played_hours": round(float(g.playtime_seconds or 0) / 3600.0, 2),
                "remaining_hours": round(rem, 2),
                "progress_pct": (round(progress_pct(g, tier), 1)
                                 if progress_pct(g, tier) is not None else None),
                "weeks": (round(rem / float(hours_per_week), 2)
                          if hours_per_week is not None else None),
            })
        items.sort(key=lambda x: (x["remaining_hours"], x["name"].lower()))
        no_estimate.sort(key=str.lower)
        total = round(sum(x["remaining_hours"] for x in items), 2)
        return {"tier": tier, "items": items,
                "no_estimate_count": len(no_estimate),
                "no_estimate": no_estimate,
                "total_remaining_hours": total,
                "hours_per_week": (float(hours_per_week)
                                   if hours_per_week is not None else None),
                "estimated_weeks": (round(total / float(hours_per_week), 2)
                                    if hours_per_week is not None else None)}

    def pick_random(self, status="未玩", category=None, seed=None):
        """随机挑一款（学 Backlog Zero 的 Backlog Picker / ZGameLib 转盘）：
        默认只从未玩积压里挑；seed 给定则结果可复现（便于测试/分享）。"""
        pool = [g for g in self.games.values() if g.exists
                and (not status or g.status == status)
                and (not category or g.category == category)]
        if not pool:
            raise KeyError("没有符合条件的游戏可挑（试试换个状态/分类，或先扫描入库）")
        pool.sort(key=lambda g: g.id)
        return random.Random(seed).choice(pool)

    def duplicates(self):
        """疑似重复：名称归一化（去空格/标点/大小写）相同但路径不同。
        只报告不自动合并/删除，避免误删（学 Backlog Zero/ZGameLib 重复检测）。"""
        groups = {}
        for g in self.games.values():
            key = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", g.name.lower())
            if key:
                groups.setdefault(key, []).append(g)
        return [{"name": v[0].name, "games": [g.to_dict() for g in v]}
                for v in groups.values() if len({g.path for g in v}) > 1]

    def health(self):
        """库健康检查（学 Backlog Zero Library Health）：分项列出待整理项。"""
        gs = list(self.games.values())
        return {"total": len(gs),
                "missing": [g.name for g in gs if not g.exists],
                "no_cover": [g.name for g in gs if g.cover_info()["type"] != "image"],
                "uncategorized": [g.name for g in gs if g.category == "未分类"],
                "unplayed": [g.name for g in gs if g.status == "未玩"],
                "unrated_finished": [g.name for g in gs if g.status == "通关" and not g.rating],
                "duplicate_groups": len(self.duplicates())}

    def export_library(self, path, fmt="csv"):
        """导出清单 CSV/JSON（学 ZGameLib CSV export），只写用户指定路径。"""
        rows = [{k: g.to_dict()[k] for k in
                 ("name", "category", "platform", "status", "rating", "favorite",
                  "playtime_seconds", "launch_count", "tags", "note",
                  "estimate_main_hours", "estimate_extra_hours",
                  "estimate_completionist_hours", "path")}
                for g in self.search(sort="name")]
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "json":
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        elif fmt == "csv":
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(rows[0]) if rows else
                               ["name", "category", "platform", "status", "rating",
                                "favorite", "playtime_seconds", "launch_count",
                                "tags", "note", "estimate_main_hours",
                                "estimate_extra_hours",
                                "estimate_completionist_hours", "path"])
            w.writeheader()
            for r in rows:
                w.writerow({**r, "tags": ",".join(r["tags"])})
            path.write_text(buf.getvalue(), encoding="utf-8-sig")  # BOM 便于 Excel 打开
        else:
            raise ValueError("导出格式只支持 csv / json")
        return {"path": str(path), "count": len(rows), "format": fmt}

    # ---------- 时长 / 会话 ----------
    def record_session(self, key, seconds, started=None):
        """记录一次游玩会话（真实启动结束或手动补记都走这里）。"""
        if seconds < 0:
            raise ValueError("时长不能为负")
        g = self.get(key)
        started = float(started if started is not None else time.time() - seconds)
        g.playtime_seconds += float(seconds)
        g.launch_count += 1
        g.last_played = started + float(seconds)
        g.sessions.append({"started": started, "seconds": float(seconds)})
        g.sessions = g.sessions[-200:]  # 只留最近 200 次，避免文件无限膨胀
        if g.status == "未玩":
            g.status = "在玩"  # 玩过就自动离开积压（学 Game Hub 的自动流转）
        self.save()
        return g

    def preview_launch(self, key, allowed_roots=None):
        return build_launch_command(self.get(key), allowed_roots)

    def launch(self, key, confirm=False, wait=False, allowed_roots=None, _popen=None):
        """启动游戏。confirm 必须为 True（GUI 弹窗/CLI --yes），否则拒绝。
        wait=True 时等进程结束并自动记录时长；否则返回进程对象并由调用方
        在结束时调用 finish_session。_popen 仅供测试注入。"""
        if not confirm:
            raise PermissionError("启动游戏需要先确认（预览命令后确认）")
        g = self.get(key)
        cmd = build_launch_command(g, allowed_roots)
        popen = _popen or subprocess.Popen
        started = time.time()
        proc = popen(cmd["argv"], cwd=cmd["cwd"], shell=False)
        if wait:
            proc.wait()
            seconds = max(0.0, time.time() - started)
            self.record_session(g.id, seconds, started=started)
            return {"game": g, "command": cmd, "seconds": seconds,
                    "returncode": getattr(proc, "returncode", None)}
        return {"game": g, "command": cmd, "process": proc, "started": started}

    def finish_session(self, launch_result):
        seconds = max(0.0, time.time() - launch_result["started"])
        return self.record_session(launch_result["game"].id, seconds,
                                   started=launch_result["started"])
