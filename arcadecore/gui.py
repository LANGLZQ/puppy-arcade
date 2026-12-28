"""tkinter GUI：中文、按钮分组、深浅色一致。启动前弹窗确认并预览命令，
游戏进程结束后在后台线程记录时长。无广告/会员/弹窗营销。"""
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from .core import GameLibrary, CATEGORIES, ESTIMATE_TIERS, ESTIMATE_TIER_LABELS

LIGHT = {"bg": "#f5f6f8", "fg": "#1c1e21", "panel": "#ffffff", "accent": "#2f7cf6"}
DARK = {"bg": "#1e2126", "fg": "#e8eaed", "panel": "#2a2e35", "accent": "#5aa2ff"}


def build_app(root, lib=None):
    """构造界面并返回控件字典（便于无头冒烟测试，不进入 mainloop）。"""
    lib = lib or GameLibrary()
    root.title("小狗游戏厅")
    root.geometry("1080x640")
    state = {"dark": False, "ids": []}
    q, cat, view = tk.StringVar(), tk.StringVar(value="全部"), tk.StringVar(value="全部游戏")
    status = tk.StringVar(value="")

    top = ttk.Frame(root); top.pack(fill="x", padx=8, pady=6)
    ttk.Label(top, text="搜索：").pack(side="left")
    ttk.Entry(top, textvariable=q, width=24).pack(side="left", padx=4)
    ttk.Label(top, text="分类：").pack(side="left")
    ttk.Combobox(top, textvariable=cat, values=["全部"] + CATEGORIES,
                 width=10, state="readonly").pack(side="left", padx=4)
    ttk.Label(top, text="视图：").pack(side="left")
    ttk.Combobox(top, textvariable=view, values=["全部游戏", "我的收藏", "最近游玩"],
                 width=10, state="readonly").pack(side="left", padx=4)

    body = ttk.Frame(root); body.pack(fill="both", expand=True, padx=8)
    lst = tk.Listbox(body, width=42); lst.pack(side="left", fill="y")
    right = ttk.Frame(body); right.pack(side="left", fill="both", expand=True, padx=8)
    detail = tk.Text(right, height=16, wrap="word"); detail.pack(fill="both", expand=True)

    def selected():
        sel = lst.curselection()
        return lib.get(state["ids"][sel[0]]) if sel else None

    def refresh(*_):
        lst.delete(0, "end"); state["ids"] = []
        if view.get() == "我的收藏":
            games = lib.favorites()
        elif view.get() == "最近游玩":
            games = lib.recent(50)
        else:
            games = lib.search(q.get(), None if cat.get() == "全部" else cat.get())
        if view.get() != "全部游戏" and q.get():
            games = [g for g in games if q.get().lower() in g.name.lower()]
        for g in games:
            state["ids"].append(g.id)
            lst.insert("end", f"{'★' if g.favorite else ' '} {g.cover_info().get('label', g.name)}"
                              f"  [{g.category}] {g.playtime_text()}")
        st = lib.stats()
        status.set(f"共 {st['total']} 个游戏 · 收藏 {st['favorites']} · "
                   f"累计时长 {st['total_playtime']} · 启动 {st['total_launches']} 次")

    def show(_=None):
        g = selected()
        detail.delete("1.0", "end")
        if not g:
            return
        cover = g.cover if g.cover_info()["type"] == "image" else \
            f"（无封面图，占位 {g.cover_info()['label']}，把 cover.png 放到游戏目录即可）"
        if any(v is not None for v in g.estimates().values()):
            est_lines = []
            for t in ESTIMATE_TIERS:
                rem, pct = g.remaining_hours(t), g.progress_pct(t)
                if rem is None:
                    est_lines.append(f"{ESTIMATE_TIER_LABELS[t]}未录入")
                else:
                    est_lines.append(f"{ESTIMATE_TIER_LABELS[t]}估计{g.estimates()[t]:g}h"
                                     f"/剩余{rem:g}h"
                                     + (f"/进度{pct:.0f}%" if pct is not None else ""))
            est_text = "　".join(est_lines)
        else:
            est_text = "未录入（CLI: estimate <游戏> --main 小时）"
        detail.insert("end",
                      f"{g.name}\n分类：{g.category}　平台：{g.platform}\n"
                      f"标签：{', '.join(g.tags) or '无'}\n收藏：{'是' if g.favorite else '否'}\n"
                      f"状态：{g.status}　评分：{g.rating:g}\n"
                      f"累计时长：{g.playtime_text()}　启动：{g.launch_count} 次\n"
                      f"通关估计：{est_text}\n"
                      f"封面：{cover}\n路径：{g.path}\n启动参数：{g.args or '无'}")

    # ---- 按钮分组 ----
    bar = ttk.Frame(root); bar.pack(fill="x", padx=8, pady=6)

    def group(title):
        f = ttk.LabelFrame(bar, text=title); f.pack(side="left", padx=4, pady=2)
        return f

    def scan_dir():
        d = filedialog.askdirectory(title="选择游戏所在文件夹")
        if d:
            r = lib.scan_and_add(d)
            messagebox.showinfo("扫描完成", f"新增 {r['added']}，更新 {r['updated']}，共 {r['total']} 个")
            refresh()

    def add_one():
        f = filedialog.askopenfilename(title="选择游戏可执行文件")
        if f:
            lib.add_game(f); refresh()

    def launch():
        g = selected()
        if not g:
            return messagebox.showinfo("提示", "先选一个游戏")
        try:
            cmd = lib.preview_launch(g.id)
        except Exception as e:
            return messagebox.showerror("不能启动", str(e))
        if not messagebox.askyesno("确认启动",
                                   f"将运行：\n{cmd['preview']}\n工作目录：{cmd['cwd']}\n\n确认启动？"):
            return
        try:
            res = lib.launch(g.id, confirm=True, wait=False)
        except Exception as e:
            return messagebox.showerror("启动失败", str(e))
        status.set(f"正在游玩：{g.name}（结束后自动记录时长）")

        def watch():
            res["process"].wait()
            lib.finish_session(res)
            root.after(0, refresh); root.after(0, show)
        threading.Thread(target=watch, daemon=True).start()

    def preview():
        g = selected()
        if g:
            try:
                cmd = lib.preview_launch(g.id)
                messagebox.showinfo("启动命令预览（未运行）",
                                    f"{cmd['preview']}\n工作目录：{cmd['cwd']}")
            except Exception as e:
                messagebox.showerror("预览失败", str(e))

    def fav():
        g = selected()
        if g:
            lib.toggle_favorite(g.id); refresh(); show()

    def edit_category():
        g = selected()
        if not g:
            return
        v = simpledialog.askstring("设置分类", f"可选：{'/'.join(CATEGORIES)}",
                                   initialvalue=g.category)
        if v:
            try:
                lib.set_category(g.id, v.strip()); refresh(); show()
            except ValueError as e:
                messagebox.showerror("分类错误", str(e))

    def edit_tags():
        g = selected()
        if not g:
            return
        v = simpledialog.askstring("编辑标签", "逗号分隔多个标签",
                                   initialvalue=",".join(g.tags))
        if v is not None:
            g.tags = []; lib.add_tags(g.id, v.split(",")); refresh(); show()

    def remove():
        g = selected()
        if g and messagebox.askyesno("移除", f"从库中移除「{g.name}」？（不删游戏文件）"):
            lib.remove(g.id); refresh(); show()

    def toggle_theme():
        state["dark"] = not state["dark"]
        t = DARK if state["dark"] else LIGHT
        root.configure(bg=t["bg"])
        lst.configure(bg=t["panel"], fg=t["fg"])
        detail.configure(bg=t["panel"], fg=t["fg"])
        style = ttk.Style(root)
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        style.configure("TLabelframe", background=t["bg"], foreground=t["fg"])
        style.configure("TLabelframe.Label", background=t["bg"], foreground=t["fg"])
        style.configure("TButton", background=t["panel"], foreground=t["fg"])

    g1 = group("游戏库")
    ttk.Button(g1, text="扫描文件夹", command=scan_dir).pack(side="left", padx=2, pady=2)
    ttk.Button(g1, text="手动添加", command=add_one).pack(side="left", padx=2, pady=2)
    ttk.Button(g1, text="刷新", command=refresh).pack(side="left", padx=2, pady=2)
    g2 = group("游玩")
    ttk.Button(g2, text="启动游戏", command=launch).pack(side="left", padx=2, pady=2)
    ttk.Button(g2, text="预览命令", command=preview).pack(side="left", padx=2, pady=2)
    ttk.Button(g2, text="收藏/取消", command=fav).pack(side="left", padx=2, pady=2)
    g3 = group("整理")
    ttk.Button(g3, text="设置分类", command=edit_category).pack(side="left", padx=2, pady=2)
    ttk.Button(g3, text="编辑标签", command=edit_tags).pack(side="left", padx=2, pady=2)
    ttk.Button(g3, text="移除条目", command=remove).pack(side="left", padx=2, pady=2)
    g4 = group("外观")
    ttk.Button(g4, text="深色/浅色", command=toggle_theme).pack(side="left", padx=2, pady=2)

    ttk.Label(root, textvariable=status).pack(fill="x", padx=8, pady=4)
    lst.bind("<<ListboxSelect>>", show)
    q.trace_add("write", refresh); cat.trace_add("write", refresh)
    view.trace_add("write", refresh)
    toggle_theme(); toggle_theme()  # 应用浅色主题（深浅一致）
    refresh()
    return {"root": root, "list": lst, "detail": detail, "status": status,
            "refresh": refresh, "lib": lib, "state": state}


def run_gui(lib=None):
    root = tk.Tk()
    build_app(root, lib)
    root.mainloop()
