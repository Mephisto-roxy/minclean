# 极简清理 · Windows 版

一款本地运行的 Windows 清理工具：垃圾清理、大文件、重复文件、长期未用文件、磁盘分析、启动项管理、应用卸载、内存释放。

> 不想自己打包？到本仓库的 **Releases** 页面直接下载 `极简清理-v1.3.0.zip`（内含绿色单文件版和安装包）。

- 后端：纯 Python 标准库（`http.server` + `ctypes` 调 Windows API），零第三方依赖
- 前端：原生 HTML / CSS / JS 单页应用，启动后用 Edge / Chrome 的应用窗口模式打开，像一个独立的桌面软件
- 规则：`rules/win_rules.json`，结构照着原版 `garbage1_zh.xml` 来（分类 → 条目 → 路径 + 全局 filter + atom 表达式 + level 语义），路径全部改写为 Windows 版本

![垃圾清理](docs/screenshots/01-junk.png)

## 功能

| 模块 | 说明 |
| --- | --- |
| 垃圾清理 | 按规则扫描 4 大类 23 项垃圾（系统临时文件、错误报告、更新缓存、显卡着色器缓存、Chrome/Edge/Firefox 缓存、QQ/抖音/剪映/VS Code/网易云等应用缓存、pip/npm 缓存……），分类勾选、二次确认、一键清理，默认只勾选「推荐」项 |
| 大文件 | 选磁盘 + 阈值，列出大文件，支持「移入回收站」（可还原）或「永久删除」，删除前确认 |
| 重复文件 | 可选一个或多个磁盘一起扫描；大小分组 → 头部哈希 → 完整 SHA-256 三级比对，每组默认保留第一份、勾选其余副本，可节省空间一目了然 |
| 长期未用 | 扫描位置可多选（用户文件夹 + 各磁盘可同时选）；按「最后使用时间」（修改时间与访问时间取较晚者）+ 时间/大小阈值找出很久没动过的文件；逐条标注**文件作用**（分类 + 一句话说明）和**删除建议**（推荐删除 / 谨慎 / 建议保留 + 理由），支持按建议筛选、勾选后移入回收站或永久删除；默认只勾选「推荐删除」项 |
| 磁盘分析 | 矩形树图（squarified treemap）可视化目录占用，点击色块下钻，右侧列出最大文件 |
| 启动项 | 读取注册表 Run 键和启动文件夹，开关式禁用/启用；禁用会备份，随时恢复 |
| 应用卸载 | 读取注册表 Uninstall 信息，搜索、查看占用，一键启动应用自带的卸载程序 |
| 内存释放 | 调用 `EmptyWorkingSet` 整理各进程工作集，显示释放前后对比（和 LiteMonitor 里的清理内存同原理） |
| 清理历史 | 记录每次清理的时间、释放大小、明细，存在 `%LOCALAPPDATA%\MinClean\history.json` |
| 关于与规则 | 展示规则引擎原理、当前过滤器与规则集全部条目 |

| 磁盘分析 | 重复文件 | 内存释放 |
| --- | --- | --- |
| ![磁盘分析](docs/screenshots/05-disk.png) | ![重复文件](docs/screenshots/04-dup.png) | ![内存释放](docs/screenshots/08-memory.png) |

| 长期未用 | 长期未用·筛选 | 删除确认 |
| --- | --- | --- |
| ![长期未用](docs/screenshots/13-stale.png) | ![筛选](docs/screenshots/14-stale-filter.png) | ![删除确认](docs/screenshots/15-stale-confirm.png) |

## 运行

**方式一：运行 `dist\极简清理-安装包.exe`**（安装版，推荐）

![安装程序](docs/screenshots/17-installer.png)

- 双击打开安装向导：可以选择**安装位置**（默认 `%LOCALAPPDATA%\Programs\MinClean`，不需要管理员权限），勾选是否创建**桌面快捷方式**、开始菜单快捷方式，以及安装完成后是否立即运行
- 21.9MB 单文件安装包（内嵌主程序）；安装后会登记到 Windows「设置 → 应用」，可以在系统里或本软件的「应用卸载」页卸载；安装目录里也会放一个 `卸载.exe`
- 静默安装（自动化/命令行）：`极简清理-安装包.exe --silent [--dir "D:\Apps\MinClean"] [--no-desktop] [--no-startmenu] [--no-launch]`
- 静默卸载：`"<安装目录>\卸载.exe" --uninstall --silent [--remove-data | --keep-data]`
- 数据（清理历史、窗口配置）存在 `%LOCALAPPDATA%\MinClean`，卸载时默认保留，可勾选一并删除

**方式二：直接运行 `dist\极简清理.exe`**（绿色单文件版，不依赖 Python）

- 9.4MB 单文件 exe，双击即用，无需安装；可复制到任意目录或 U 盘
- 自带图标和版本信息，窗口由内置的 Edge 应用模式承载，关闭窗口约 12 秒后后台进程自动退出

**方式三：双击 `MinClean.bat`**（源码运行，无黑框）

**方式四：命令行**

```bat
python app.py                :: 启动本地服务 + 打开应用窗口
python app.py --no-window    :: 只启动服务，用浏览器访问 http://127.0.0.1:8765/
```

- 源码运行需要 Python 3.10+（本机 3.13 / 3.14 均验证通过），不需要 `pip install` 任何东西
- 优先用 Edge / Chrome 的 `--app` 模式打开独立窗口；都没有则退回默认浏览器
- 同一时间只跑一个实例；关掉窗口后服务端约 2 分钟无请求会自动退出（也可以点左下角「退出程序」立即退出）
- 普通权限即可运行；左下角有「以管理员身份重启」按钮，提权后「需管理员」标记的项目（Windows 更新缓存、系统日志等）才能清干净

### 重新打包

```bat
build_exe.bat
```

脚本会先跑 `tools\make_icon.py` 生成图标（纯标准库，无需 Pillow），再用 PyInstaller 依次打出 `dist\极简清理.exe` 和 `dist\极简清理-安装包.exe`。需要先 `pip install pyinstaller`。

## 规则集设计

清理规则是数据驱动的：`rules/win_rules.json` 用「分类 → 条目 → 路径 + 过滤器」描述要清什么（规则结构设计时参考了 [Tencent/lemon-cleaner](https://github.com/Tencent/lemon-cleaner) 的 XML 规则格式，路径与清理项均为 Windows 平台重新编写）：

| 原版（garbage1_zh.xml） | 本项目（win_rules.json） |
| --- | --- |
| `<category>` → `<item>` → `<action>` → `<path>` | `categories[] → items[] → paths[]`（每个 item 即一个可勾选的清理单元） |
| 全局 `<filters>`，`column` / `relation` / `value` / `action` | 同名同义，`column` 支持 filename / filepath / filesize / age |
| `filters="(7+68+69+72)"` atom 表达式，`+` 与、`|` 或、括号分组 | 递归下降解析同一套语法，`action=exclude` 的过滤器取反 |
| `level`：0 路径本身 / 1 直接子项 / -1 递归匹配 `filename` 正则 | 完全一致的语义 |
| macOS 路径（`~/Library/Caches/...`、`.app` 等） | Windows 路径：`%TEMP%`、`%LOCALAPPDATA%`、`%APPDATA%`、`%WINDIR%`…，`*` 匹配多个浏览器配置目录 |
| 废纸篓、Xcode 缓存、iOS 备份等条目 | 回收站（`SHQueryRecycleBin` / `SHEmptyRecycleBin`）、着色器缓存、浏览器/应用缓存等条目 |

功能映射：深度清理 → 垃圾清理；大文件清理 → 大文件；重复文件清理 → 重复文件；磁盘空间分析 → 磁盘分析；开机启动项管理 → 启动项；应用卸载 → 应用卸载；状态栏内存/硬件监控 → 顶部 CPU/内存实时胶囊 + 内存释放页（硬件监控可以配合 LiteMonitor 用）。

## 目录结构

```
minclean/
├─ app.py                  # 启动入口：起本地服务 + 打开应用窗口
├─ installer.py            # 安装程序 / 卸载程序（tkinter 向导，也支持 --silent 静默参数）
├─ build_exe.bat           # 一键打包：主程序 + 安装包
├─ MinClean.bat            # 双击启动（源码运行）
├─ packaging/              # exe 版本信息（供 PyInstaller --version-file 使用）
├─ server/
│  ├─ rules.py             # 规则引擎（atom 解析、过滤器、level 枚举、安全删除）
│  ├─ winapi.py            # ctypes 封装：磁盘/内存/CPU、回收站、SHFileOperation、EmptyWorkingSet、提权
│  ├─ bigfiles.py          # 大文件扫描/删除
│  ├─ duplicates.py        # 重复文件三级哈希比对
│  ├─ stale.py             # 长期未用文件扫描 + 文件作用/删除建议推断 + 用户常用文件夹
│  ├─ diskmap.py           # 目录大小树（前端画 treemap）
│  ├─ startup.py           # 启动项管理 + 应用卸载（winreg）
│  ├─ httpd.py             # HTTP 服务 + JSON API + 后台任务/进度/取消
│  ├─ core.py              # 数据目录、历史记录、JSON 读写
│  └─ fsutil.py            # 遍历工具（跳过 junction/系统目录/无权限）
├─ web/                    # index.html / style.css / app.js（原生前端）
├─ rules/win_rules.json    # Windows 规则集
├─ tests/
│  ├─ test_rules.py        # 规则引擎单元测试（unittest）
│  ├─ test_stale.py        # 长期未用文件分类与扫描单元测试
│  └─ ui_test.js           # Playwright 端到端界面测试（可选）
├─ tools/make_icon.py      # 纯标准库生成图标（.ico / .png）
├─ assets/                 # 图标
└─ docs/screenshots/       # 界面截图
```

`build/`（PyInstaller 中间目录）和 `dist/`（打包产物）由 `build_exe.bat` 自动生成，已在 `.gitignore` 中忽略，不会进仓库。

## 自己加一条清理规则

编辑 `rules/win_rules.json`，往对应分类的 `items` 里加一项即可，重启生效：

```json
{
  "id": "3099",
  "title": "某软件缓存",
  "tips": "说明文字，会显示在界面上",
  "recommend": true,
  "type": "files",
  "paths": [
    { "value": "%LOCALAPPDATA%\\SomeApp\\Cache", "level": 1, "filters": "(1+3)" }
  ]
}
```

- `level: 1` 清理该目录下的直接子项（保留目录本身）；`level: -1` 配合 `filename` 正则递归匹配；`level: 0` 路径本身是清理单元
- `filters` 写 atom 表达式，引用 `filters` 数组里的 id；也可以给 `paths` 里单个路径写 `filters` 覆盖
- `recommend: false` 的项默认不勾选（如回收站、下载文件夹）

## 安全设计

- 扫描全程只读；所有删除都发生在用户勾选并二次确认之后
- 大文件 / 重复文件 / 长期未用默认走回收站（`SHFileOperationW` + `FOF_ALLOWUNDO`），永久删除有额外红色警告；勾选里含「建议保留」的个人文件时确认弹窗会额外提醒
- 长期未用的「文件作用 / 删除建议」是按扩展名 + 所在目录（下载、桌面、聊天记录、缓存、游戏目录等）推断的，仅供参考，不会自动替你做决定
- 整盘扫描长期未用时跳过 `Windows`、`Program Files`、`ProgramData` 等系统目录以及 `node_modules`、`.git`、`venv`、`__pycache__` 等开发依赖目录
- 规则引擎带 `is_safe_to_delete` 护栏：拒绝删除盘符根目录、`Windows` / `Users` / `ProgramData` 等系统目录及其一级目录
- 不跟随符号链接 / junction；跳过 `$Recycle.Bin`、`System Volume Information` 等系统目录
- 正在使用或无权限的文件自动跳过，并在结果里如实报告「跳过 N 项」
- 启动项禁用采用「备份后删除」策略，备份存在 `%LOCALAPPDATA%\MinClean\startup_backups.json`，随时可恢复
- 完全本地运行，只监听 `127.0.0.1`，不联网、不上传任何数据

## 测试

```bash
python -m unittest discover -s tests -v     # 规则引擎 + 长期未用文件，共 24 个用例
```

端到端界面测试（可选，需要 `playwright-core` 和本机 Edge）：

```bash
node tests/ui_test.js                        # 需先启动 python app.py --no-window --port 8799
```

## 已知限制

- 非管理员运行时，Windows 更新缓存、`C:\Windows\Temp`、系统日志等需要提权的项目会被跳过（界面有「需管理员」标记）
- 相似照片清理、浏览器隐私清理、文件搬家等原版功能没有做，属于后续可扩展方向
- 重复文件扫描整盘大目录时较慢（受磁盘 IO 限制），可先用较大的最小文件阈值
- 长期未用按「最后修改 / 访问时间」判断；如果某台电脑关闭了 NTFS 访问时间记录，就只能以修改时间为准（界面上有说明）
- 长期未用清单按大小列出前 400 个（`found` 统计的是全部命中数）
- 前端依赖 Edge/Chrome 的 `--app` 窗口模式；没有的话会退回普通浏览器标签页

## 致谢与协议

- 规则结构与功能设计参考 [Tencent/lemon-cleaner](https://github.com/Tencent/lemon-cleaner)（GPL-3.0），本项目的代码、规则文件和界面均为 Windows 平台重新编写，未使用原项目的 Objective-C 源码与图片资源
- 本项目同样以 GPL-3.0 协议开源，可自由使用、修改与分发
