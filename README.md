# 小狗游戏厅 puppy-arcade v1.0.0

本地游戏库管理：把你自己电脑上已有的游戏扫进来，分类、打标签、收藏、
搜得到、看最近玩了什么、记游玩时长、一键启动（启动前先预览确认）。
**不内置 ROM、不内置模拟器、不下载盗版内容**，只管理你自己的游戏。
无广告、无会员、无弹窗营销、无遥测。纯标准库 + tkinter。

## 功能
- 扫描：递归扫描文件夹，识别 .exe/.bat/.cmd/.sh/.AppImage/.lnk/.app 与
  Unix 可执行文件；跳过隐藏目录与 uninstall/setup 等辅助程序（`--all` 可保留）；
  `Games/<游戏名>/game.exe` 布局自动用文件夹名当游戏名；重扫保留收藏/标签/时长。
- 封面：游戏目录放 `cover.png`（或 boxart/poster/folder.jpg 等）自动识别；
  没有则用首字+配色占位，不联网抓图。
- 分类/标签：按路径关键词粗推分类（竞速/角色扮演/解谜…），可手动改；
  标签自由添加，按分类/标签/关键词搜索。
- 收藏/最近：收藏列表、最近游玩列表，按名称/时长/最近排序。
- 时长：启动后自动计时（GUI 后台等待进程结束；CLI `launch --wait`），
  也可 `record` 手动补记；统计总时长/启动次数。
- 启动安全：先预览完整命令，确认后才运行（GUI 弹窗 / CLI `--yes`）；
  无 shell 执行；路径沙箱校验（须在扫描根目录内，防符号链接逃逸）；
  危险启动参数拦截。移除条目不删游戏文件，失效条目可 `prune` 清理。

## 用法
```bash
python3 puppy_arcade.py                 # 打开图形界面
python3 puppy_arcade.py scan D:/Games   # 扫描入库
python3 puppy_arcade.py list --sort recent
python3 puppy_arcade.py search 星露 --favorite
python3 puppy_arcade.py favorite 星露谷
python3 puppy_arcade.py category 星露谷 模拟
python3 puppy_arcade.py tag 星露谷 种田,治愈
python3 puppy_arcade.py preview 星露谷          # 只看命令，不运行
python3 puppy_arcade.py launch 星露谷 --yes --wait
python3 puppy_arcade.py record 星露谷 45        # 补记 45 分钟
python3 puppy_arcade.py recent / favorites / stats
```
库文件默认 `~/.puppy-arcade/library.json`（`--store` 或环境变量
`PUPPY_ARCADE_HOME` 可改）。打包：`python build.py`（PyInstaller onefile）。

## 诚实短板
- 不接 Steam/Epic/GOG 账号导入，不联网抓封面/元数据（封面靠自己放图）。
- 分类推断只是关键词粗猜，冷门游戏需手动改；无手柄/电视大屏模式。
- 时长以启动进程存活为准：游戏若用启动器拉起子进程后立刻退出，时长会偏短。
- tkinter 界面朴素，无封面墙网格视图（列表+占位标签）。

## 2026-12-23 新增
```bash
python3 puppy_arcade.py status 星露谷 通关     # 未玩/在玩/通关/搁置/弃坑
python3 puppy_arcade.py rate 星露谷 4.5        # 0~5 半星，0 清除
python3 puppy_arcade.py note 星露谷 "二周目种杨桃"
python3 puppy_arcade.py pick --seed 7          # 从未玩积压随机挑一款
python3 puppy_arcade.py duplicates             # 疑似重复（只报告不删）
python3 puppy_arcade.py health                 # 缺封面/未分类/积压等分项
python3 puppy_arcade.py export 清单.csv        # 或 --format json
python3 puppy_arcade.py list --status 未玩 --sort rating
```
记录时长会自动把「未玩」转「在玩」。

## 2026-12-27 新增：三档通关估计与积压计划
时长只能手动录入（离线、不联网抓 HowLongToBeat、不编造）；未录入的游戏
在计划里单独计数，不会混进排序。
```bash
python3 puppy_arcade.py estimate 星露谷 --main 50 --extra 80 --completionist 150
python3 puppy_arcade.py estimate 星露谷            # 查看三档估计/剩余/进度
python3 puppy_arcade.py estimate 星露谷 --clear    # 清除三档（--clear-main 只清一档）
python3 puppy_arcade.py backlog-plan               # 未通关按剩余主线升序，短的在前
python3 puppy_arcade.py backlog-plan --max-hours 8 --hours-per-week 5
                                                   # 只看剩余≤8h 的短游戏，并算预计周数
python3 puppy_arcade.py list --max-main-hours 10   # 主线估计≤10h 的游戏
```
三档可只填部分，须非负且主线≤主线+支线≤全收集，填错会报错且不改原值。
剩余=估计−已玩时长（封底 0），进度=已玩/估计（无估计时不显示百分比）。
GUI 详情能看估计/剩余/进度，但录入/清除目前只能用 CLI（诚实短板）。
