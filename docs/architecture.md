# System Architecture — US Stock Market Macro Top/Bottom Dashboard (`us-market-tracker`)

## 1. Architectural Vision & Hard Constraints

`us-market-tracker`（**美股宏观抄底逃顶观测台**）是一套纯静态输出、支持 100% 离线重复构建、数据可日更的宏观周期复盘与极值监测系统，时间跨度覆盖 **2000 年前后的科网泡沫至今（20+ 年完整周期）**，聚焦 7 个经受过多次牛熊周期检验的核心宏观/估值/信用/波动率/流动性/杠杆指标。

系统严格遵循以下四条不可妥协的架构铁律：

1. **零 Node.js / 零前端打包巨石（Zero-Node Monolith）**：不引入 `node`、`npm`、`pnpm`、`webpack`、`vite` 或任何 JS 编译链。后端数据管道与静态站点生成器（SSG）全部由单一纯离线可运行的本地程序完成；前端采用原生现代 HTML5 + CSS3 + 模块化 Vanilla JS（配合本地托管的单一 UMD 图表库 `echarts.min.js`），运行期**零外部 CDN 请求**（无外部字体、无外部 JS、无第三方埋点）。
2. **100% 真实公开数据（Zero Mock / Zero Fabrication）**：任何时间序列、极值点位、分位数、Z-Score 与后续标普收益统计，**严禁伪造、插值编造或使用静态假数据占位**。每一条观测记录均可溯源至公开免费权威数据源的原始响应快照（含 SHA-256 摘要与抓取批次日志）。
3. **抓算构建三段解耦与 100% 离线可重现（Offline-First Reproducibility）**：网络请求仅允许出现在 Stage 1（`fetch`）。一旦原始数据落入本地原始快照仓（`data/raw/`）与本地 SQLite 数据库（`data/market_tracker.sqlite3`），后续指标计算、历史校验、复盘点评编辑与静态站点生成（`build --offline`）均可在**完全断网环境**下亚秒级重现。
4. **双模静态兼容（`file://` 本地直开 + 云端/Nginx 零配置托管）**：生成的 `dist/` 纯静态产物既可直接通过浏览器双击 `file:///.../dist/index.html` 离线浏览（规避浏览器对 `file://` 下 `fetch()` 与 `<script type="module">` 的 CORS 封锁），也可原样推送至 Cloudflare Pages、Cloudflare Workers Static Assets 或任意 Nginx 静态目录（支持根路径 `/` 与子路径 `/us-market/` 部署）。

---

## 2. Backend & Generator Language Selection: Python 3 vs Go

### 2.1 Local Environment Audit

经对当前工作机器环境实测盘点，工具链与系统库现状如下：

| 维度 | 实测环境状态 | 架构影响评估 |
| :--- | :--- | :--- |
| **操作系统** | Linux (`x86_64`, Fedora 系) | 标准 POSIX 环境，支持 `cron` / `systemd --user` 定时日更 |
| **Python 运行时** | `Python 3.15.2` (`/usr/bin/python3`)，内置 `venv` 与 `pip 26.1.2` | 前沿版本 Python（3.15）下，依赖 C/Cython 编译的重型科学计算包（如 `pandas` / `numpy`）缺失预编译轮子风险高；**纯 Python 栈最稳健** |
| **Python 预装库** | 标准库 `sqlite3` (3.54), `csv`, `json`, `zipfile`, `xml.etree.ElementTree`, `statistics`, `math`, `http.server`；系统级已预装 `httpx 0.28.1`, `requests 2.34.2`, `PyYAML 6.0.3`, `Jinja2 3.1.6`, `python-dateutil 2.9.0`, `olefile 0.47` | **开箱即具备** HTTP/2 客户端、SQLite 引擎、YAML 解析与 HTML 模板渲染能力 |
| **Excel `.xls` / `.xlsx` 支持** | `pip` + `venv` 在线可用，纯 Python 通用轮子 `xlrd 2.0.2`（解析 Shiller `.xls`）与 `openpyxl 3.1.5`（解析 FINRA `.xlsx`）秒级安装且零 C 编译 | 完美解析耶鲁 Shiller 动态发布的 `ie_data.xls`（BIFF8）与 FINRA `margin-statistics.xlsx` |
| **前端图表库本地化** | Apache ECharts `6.1.0`（Apache-2.0 协议）可直接通过 `curl` 从官方 npm tarball / jsDelivr 拉取单一 UMD `dist/echarts.min.js` 并做 SHA-256 锁定 | **零 Node.js**，运行期 100% 本地离线加载 |
| **Go 工具链** | `go1.27.3 linux/amd64` (`~/.local/bin/go`)，系统无独立 `sqlite3` CLI 二进制 | Go 操作 SQLite 需引入 CGO（`mattn/go-sqlite3`）或重型转译库（`modernc.org/sqlite`）；且 Go 主流库 `excelize` **不支持** Shiller 使用的旧版 `.xls`（BIFF8）格式 |

### 2.2 Decision: Pure-Python 3 Architecture (`python3`, Zero C-Extension Stack)

**最终架构选型：Python 3（基于标准库 + `.venv --system-site-packages` 复用系统 `httpx`/`requests`/`PyYAML`/`Jinja2` + 安装纯 Python 轮子 `xlrd==2.0.2` 与 `openpyxl==3.1.5`）。**

| 对比维度 | Python 3（选定方案） | Go（备选方案） | 结论 |
| :--- | :--- | :--- | :--- |
| **SQLite 集成** | 标准库内置 `import sqlite3`，零外部依赖，支持事务、WAL 模式与窗口查询 | 需拉取第三方驱动并走 CGO 或体积庞大的纯 Go SQLite 转译包 | **Python 完胜** |
| **异构金融文件解析** | 原生 `csv`/`json`/`ElementTree`；标准库 `zipfile+XML` 直读 FINRA `.xlsx`；纯 Python `xlrd` 直读 Shiller `ie_data.xls`；预装 `PyYAML` 直读复盘点评 | CSV/JSON 优秀，但对旧版 BIFF8 `.xls`（Shiller CAPE 核心源）、不规则表头偏移及 YAML 解析需大量胶水代码与外部包 | **Python 完胜** |
| **时间序列与统计人体工学** | 混频对齐（日/周/月/季）、滚动分位数、Z-Score、倒挂持续期状态机代码紧凑直观、极易审计公式 | 强类型切片处理缺失值（`NaN`/`None`）与混频日期对齐代码冗长（约为 Python 的 3 倍） | **Python 更敏捷清晰** |
| **性能与计算规模** | 7 个指标 + 标普基准 × 25 年日频上限约 `50,000` 数据点，纯 Python + SQLite 全量重算仅需 `< 0.3s` | `< 0.05s`，但在日更离线批处理场景下 `0.3s` 与 `0.05s` 体感无差异 | **均完全满足** |
| **本地静态预览服务** | 内置 `http.server`（封装为 `python3 -m tracker serve`）一键启动 | 需额外编写 `net/http.FileServer` | **Python 开箱即用** |

> **关键工程护栏（Bleeding-Edge Python 3.15 Guardrail）**：
> 严禁在依赖中引入 `pandas`、`numpy`、`scipy`、`lxml` 等含 C/Fortran 编译扩展的重型包。虚拟环境统一通过 `python3 -m venv --system-site-packages .venv` 创建，直接复用系统已安装的 `httpx`、`requests`、`PyYAML`、`Jinja2`、`python-dateutil`，仅需按需安装纯 Python 轮子（如 `xlrd==2.0.2`），确保初始化 `< 2 秒` 且 100% 免编译。

---

## 3. Repository Directory Layout (Zero-Collision Parallel Boundary)

目录结构严格按职责正交切分，确保**后端数据管道（`tracker/`）**、**人类可编辑复盘内容（`content/`）**与**纯静态前端源码（`web/`）**互不侵入，支持多模块并行开发与独立验证：

```text
us-market-tracker/
├── docs/                           # 架构、数据源审计、前端设计与实现规范文档
│   ├── architecture.md             # [本文件] 系统架构与工程蓝图
│   ├── frontend-plan.md            # 视觉规范与 7 大指标定制化交互蓝图
│   ├── data-sources.md             # 真实公开数据源实测契约 (@spec)
│   └── implementation-spec.md      # 模块接口、Schema 与验收测试规范 (@spec)
│
├── tracker/                        # [后端与静态生成器 — 纯 Python 包]
│   ├── __init__.py
│   ├── __main__.py                 # CLI 统一入口: python3 -m tracker <command>
│   ├── cli.py                      # 子命令路由: fetch | compute | validate | build | update | serve
│   ├── config.py                   # 路径常量、数据源注册表、阈值参数与运行配置
│   ├── db.py                       # SQLite 连接管理、Schema 迁移、原子事务封装
│   ├── fetchers/                   # Stage 1: 种子导入 + 公开数据源实时抓取 + 重叠窗口校验拼接
│   │   ├── __init__.py
│   │   ├── seed_loader.py          # 导入并校验 data/seed/ 历史长周期基线快照 (SHA-256 强校验)
│   │   ├── stitcher.py             # Seed 基线 + 实时增量窗口重叠比对与无缝拼接器 (如 HY OAS, VIX3M)
│   │   ├── http_client.py          # 统一重试、超时、ETag/Last-Modified 缓存与快照落盘
│   │   ├── fred_csv.py             # FRED 免 Key 公共 CSV 序列抓取与解析 (含 BAMLH0A0HYM2 3Y 增量、VXVCLS 等)
│   │   ├── shiller_xls.py          # 动态解析 shillerdata.com 最新 img1.wsimg.com UUID .xls 链接并解析 BIFF8
│   │   ├── cboe_csv.py             # CBOE 官方 VIX / VIX3M 历史日频 CSV (与 FRED VXVCLS 拼接覆盖 2007.12+)
│   │   ├── finra_xlsx.py           # FINRA 官方 Margin Statistics .xlsx 解析 (openpyxl)
│   │   ├── treasury_fiscal.py      # 美国财政部收益率曲线 / Fiscal Data API 补充源
│   │   └── yahoo_chart.py          # Yahoo v8 chart JSON (^GSPC 1927+, ^W5000 1989+) + FRED SP500/Shiller 降级保护
│   ├── indicators/                 # Stage 2: 7 大指标混频对齐、公式计算、分位数与状态机
│   │   ├── __init__.py
│   │   ├── math_stats.py           # 纯 Python 滚动/全历史分位数、Z-Score、回归趋势通道、YoY
│   │   ├── alignment.py            # 日/周/月/季无未来函数（No Look-Ahead）时间对齐工具
│   │   ├── ind0_buffett.py         # #0 巴菲特指标 (Total Market Cap / Nominal GDP + 趋势通道)
│   │   ├── ind1_shiller_ecy.py     # #1 席勒 CAPE & 超额收益率 ECY (1/CAPE - 10Y Real Rate)
│   │   ├── ind2_yield_curve.py     # #2 美债利差 (10Y-2Y & 10Y-3M + 倒挂→回正四阶段状态机)
│   │   ├── ind3_hy_oas.py          # #3 高收益债 OAS (<3.5% 自满 vs >8%/+2σ 冲高拐头)
│   │   ├── ind4_vix_term.py        # #4 VIX & VIX/VIX3M 期限结构 (倒挂 >1.05 后跌破 1.0 右侧买点)
│   │   ├── ind5_net_liquidity.py   # #5 美联储净流动性 (WALCL - TGA - ON RRP 水池拆解)
│   │   └── ind6_margin_debt.py     # #6 FINRA 融资杠杆 (Margin Debt/GDP & YoY >+40% 拐头逃顶)
│   ├── validation/                 # Stage 2 Gate: 数据真实性、完整性与历史地标断言引擎
│   │   ├── __init__.py
│   │   └── validator.py            # 7 道硬性校验门禁（跨度、单位、缺失、历史极值锚点比对）
│   └── builder/                    # Stage 3: 离线静态站点生成器 (SQLite + YAML -> dist/)
│       ├── __init__.py
│       ├── commentary_loader.py    # 加载并校验 content/ 下 YAML 复盘数据，自动补全历史极值读数
│       └── static_builder.py       # 生成 dist/data/*.json + dist/data/*.js 零跨域包装 + 拷贝静态资源
│
├── content/                        # [人类可编辑结构化知识库 — Git 版本管理]
│   ├── events.yaml                 # 跨指标共享的 2000–至今重大宏观牛熊事件时间锚点字典
│   └── commentary/                 # 各指标独立的结构化复盘点评文件（互不冲突，极易手工扩充）
│       ├── 0-buffett.yaml
│       ├── 1-shiller-ecy.yaml
│       ├── 2-yield-curve.yaml
│       ├── 3-hy-oas.yaml
│       ├── 4-vix-term.yaml
│       ├── 5-net-liquidity.yaml
│       └── 6-margin-debt.yaml
│
├── web/                            # [纯静态前端源码 — 零构建直出，经典 Script 兼容 file://]
│   ├── index.html                  # 主入口单页应用骨架（语义化 HTML5 + 顶层切换栏 + 视图容器）
│   ├── vendor/
│   │   └── echarts/                # 本地托管 Apache ECharts 6.1.0 (echarts.min.js, LICENSE, VERSION, SHA256SUMS)
│   ├── css/
│   │   ├── tokens.css              # 研报浅色 / 终端深色双主题设计变量、排版与语义色彩系统
│   │   ├── layout.css              # 全局响应式网格、顶层 7 卡片矩阵、通用百科/极值/复盘区布局
│   │   └── views.css               # 7 大指标专属定制微件样式（引力天平、四阶段时钟、水池公式等）
│   └── js/
│       ├── data-loader.js          # 双模加载器：HTTP(S) 走 fetch('.json')，file:// 自动走动态 <script>('.js')
│       ├── formatters.js           # 数值、基点(bps)、百分比、分位数、中文日期与状态徽章格式化
│       ├── sparkline-svg.js        # 顶层 7 卡片超轻量原生 SVG 迷你走势图 + 阈值线渲染器
│       ├── chart-helpers.js        # ECharts 主题注册、S&P 500 对数轴叠加、周期地标标注、区间缩放联动
│       ├── shared-panels.js        # 指标百科指南、历史极值对照表（点击定位图表）、复盘时间轴双向联动
│       ├── views/                  # 7 个完全独立的定制化视图渲染器（并行开发零文件冲突！）
│       │   ├── view-0-buffett.js
│       │   ├── view-1-shiller-ecy.js
│       │   ├── view-2-yield-curve.js
│       │   ├── view-3-hy-oas.js
│       │   ├── view-4-vix-term.js
│       │   ├── view-5-net-liquidity.js
│       │   └── view-6-margin-debt.js
│       └── app.js                  # 路由状态控制 (#0-buffett..#6-margin-debt)、卡片切换、快捷键(1-7)、主题切换
│
├── data/                           # [本地持久化数据仓 — 种子受 Git 保护，运行时库支持纯离线重现]
│   ├── seed/                       # [入库 Git 管理] 经 SHA-256 强校验的 20Y+ 权威历史基线种子快照
│   │   ├── SHA256SUMS              # 所有种子文件 SHA-256 校验和清单
│   │   ├── SOURCES.md              # 种子来源 URL、归档快照时间与拼接说明
│   │   └── *.csv                   # 如 HY OAS 1996–2025 归档快照、VXVCLS、^GSPC/^W5000 基线等
│   ├── raw/                        # [Git 忽略] 日更实时拉取的上游原始响应快照（CSV / XLS / XLSX / JSON）
│   └── market_tracker.sqlite3      # [Git 忽略] 本地权威数据库（Seed 基线 + 实时增量拼接后的完整序列）
│
├── dist/                           # [纯静态构建产物 — 可直接双击打开或部署至 CF Pages / Nginx]
│   ├── index.html
│   ├── _headers                    # Cloudflare Pages 缓存与安全响应头声明
│   ├── assets/
│   │   ├── vendor/echarts.min.js
│   │   ├── css/...
│   │   └── js/...
│   └── data/
│       ├── manifest.json           # 全局状态摘要 + 7 张顶层卡片实时读数与 5Y 迷你序列
│       ├── manifest.js             # file:// 零跨域同名包装: window.__REGISTER_MANIFEST__(...)
│       ├── benchmark.json          # 共享 S&P 500 25Y+ 历史序列（避免在 7 个指标文件中重复存储 7 遍）
│       ├── benchmark.js            # file:// 零跨域同名包装
│       └── indicators/
│           ├── 0-buffett.json      # 紧凑列式存储时间序列 + 统计快照 + 极值表 + 合并后的复盘点评
│           ├── 0-buffett.js        # file:// 按需动态 <script> 零跨域包装
│           └── ... (1..6)
│
├── scripts/
│   ├── vendor_assets.py            # 下载并校验 echarts.min.js SHA-256 的一次性/升级工具脚本
│   └── daily_refresh.sh            # 生产环境每日定时增量抓取、校验与原子发布脚本
└── tests/                          # 自动化单元、数据真实性地标校验与静态产物完整性测试
```

---

## 4. Three-Stage Pipeline Architecture

```mermaid
flowchart LR
    subgraph S1["Stage 1: Online Fetch (唯一联网阶段)"]
        U["权威公开数据源\n(FRED / Shiller / CBOE / FINRA / Treasury)"] --> F["tracker fetch"]
        F --> RAW["data/raw/\n原始文件快照 + SHA256"]
        F --> DB_RAW[("SQLite\nraw_observations\n+ fetch_runs")]
    end

    subgraph S2["Stage 2: Offline ETL & Validation (100% 离线)"]
        DB_RAW --> C["tracker compute"]
        C --> DB_IND[("SQLite\nindicator_series\nindicator_snapshots\nindicator_extremes")]
        DB_IND --> V{"tracker validate\n7 道数据护栏"}
    end

    subgraph S3["Stage 3: Offline Static Site Generator (100% 离线)"]
        V -- "全部通过" --> B["tracker build --offline"]
        YAML["content/events.yaml\ncontent/commentary/*.yaml"] --> B
        WEB["web/\nHTML + CSS + JS + ECharts"] --> B
        B --> DIST["dist/\n纯静态产物 (.json + .js 双模)"]
    end
```

### 4.1 Stage 1: Seed Baseline + Incremental Fetch & Overlap Stitching (`tracker fetch`)

针对公开金融数据源在现实世界中的三大运维痛点（① FRED 对 ICE BofA 系列如 `BAMLH0A0HYM2` 仅保留滚动近 3 年窗口；② 非官方免费接口如 Yahoo v8 `^GSPC` / `^W5000` 可能偶发限流；③ 部分指数如 `VIX3M` 早期代号为 FRED `VXVCLS` 始于 `2007-12-04`，2009-09-18 起切换为 CBOE 官方 CSV；④ `shillerdata.com` 的 `ie_data.xls` 托管在每次更新均更换 UUID 路径的 `img1.wsimg.com` 上），系统采用 **“入库校验种子基线（`data/seed/`）+ 实时增量抓取（`data/raw/`）+ 重叠窗口零误差拼接（Overlap-Verified Stitching）”** 机制：

1. **入库历史种子保底（Committed Checksummed Seeds，`data/seed/`）**：
   仓库内置经实测验证并附带 `SHA256SUMS` 与 `SOURCES.md` 溯源清单的真实历史基线快照（例如：Internet Archive 归档的原版 FRED `BAMLH0A0HYM2.csv` 覆盖 `1996-12-31` 至 `2025-11-03` 共 7,622 行，与实时 FRED 重叠窗口最大绝对误差 `0.00`；以及全套序列基线备份）。即便在全新克隆且完全断网的机器上，仅凭 `data/seed/` 即可 100% 离线构建出跨越 25+ 年的真实历史看板！
2. **动态链接发现与多级回退（Dynamic Href Discovery & Fallback）**：
   - **Shiller `ie_data.xls`**：实时抓取 `https://shillerdata.com/` 主页 HTML 提取最新 `.xls` 下载链接（规避耶鲁旧站静态链接停更问题），并识别月末前当月“不完整月（partial month）”标记；
   - **标普 500 与美股总市值**：主源使用免 Key 的 Yahoo v8 Chart JSON（`^GSPC` 日频自 1927 起、`^W5000` Wilshire 5000 日频自 1989-01-03 起），辅以 `data/seed/` 历史底座及 FRED `SP500`（近 10 年日频）/ Shiller 月频序列作为应急校验与降级保护。
3. **重叠窗口一致性拼接（Overlap-Verified Stitching）**：
   当将历史种子（或早期序列如 `VXVCLS`）与实时增量序列（如 FRED 滚动 3 年 `BAMLH0A0HYM2` 或 CBOE `VIX3M`）合并时，`stitcher.py` 自动提取两者的日期交集窗口（Overlap Window），校验交集内数值差异（对无历史修正的市场行情/利差序列要求重叠误差在容差阈值内；对有官方季调修正的 GDP 等宏观序列以最新官方发布覆盖重叠期），无缝衔接成完整 20Y+ 连续序列。
4. **原始快照优先落盘与单源故障隔离**：
   每次实时拉取先校验 HTTP `200` 与文件格式特征（拦截伪装成 `200` 的反爬/维护 HTML），落盘 `data/raw/<source_id>/latest.<ext>` 及 `meta.json`（含 `ETag`/`Last-Modified`/SHA-256），独立事务写入 SQLite。单一源日更偶发网络波动时绝不覆盖或清空本地已验证序列。
5. **纯离线重建数据库支持（`tracker fetch --offline` / `--from-seed`）**：
   支持零网络请求直接从 `data/seed/` + 本地已缓存的 `data/raw/` 重建完整 SQLite 数据库。

### 4.2 Stage 2: Normalization, Indicator Engine & Validation (`tracker compute` & `validate`)

1. **严格的单位归一化边界（Unit Normalization at Ingestion）**：
   所有金额型宏观指标在进入计算层前统一归一化为**十亿美元（`$ Billions`）或万亿美元（`$ Trillions`）**，所有利率与利差统一归一化为**百分点（`Percentage Points, %`，如 `4.25` 代表 `4.25%`）**：
   - 美联储总资产 `WALCL` 与财政部 `WTREGEN`（TGA）原始单位均为**百万美元（`$M`）**，$\div 1,000,000 \rightarrow \$T$；
   - 隔夜逆回购 `RRPONTSYD`（ON RRP）原始单位为**十亿美元（`$B`）**，$\div 1,000 \rightarrow \$T$，三者量纲严格对齐后再执行 `WALCL - TGA - RRP`；
   - FINRA 融资余额（原始百万美元 `$M`）与美国名义 GDP（十亿美元 `$B`）统一换算至相同量纲后再计算 `Margin Debt / GDP (%)`。
2. **混频时间对齐与零未来函数原则（Strict Point-in-Time / Step-Forward Alignment）**：
   - **禁止前视偏差（No Look-Ahead Bias）**：当高频序列（如日频市值或月频融资额）除以低频序列（如季频名义 GDP）时，采用**阶梯前向保持（Step-Forward / Last Known Value）**或明确标注的期中对齐规则，绝不使用尚未发生的未来季度数据平滑过去极值。
   - **缺失交易日处理**：节假日不齐的多日频序列（如债市假期与股市假期微差，或每周三发布的 `WALCL` 与日频 `RRP` 组合）在主轴交易日历上执行有限窗口前向填充（Forward-Fill，最多允许填充 7–10 个自然日，防止停更序列无限横盘伪装最新值）。
3. **统一统计量与定制信号状态机**：
   - 为每个指标计算**全历史（2000–至今）分位数（Percentile `0–100`）**、**均值与标准差（Mean, $\pm 1\sigma, \pm 2\sigma$, Z-Score）**；
   - 运行专属信号状态机（例如：#2 收益率曲线追踪“连续倒挂达阈值后首次回正 `Un-inversion`”；#3 高收益债 OAS 追踪“`>8%` 或 `+2σ` 极值后的拐头回落”；#4 `VIX/VIX3M` 追踪“突破 `1.05~1.08` 倒挂极值后跌破 `1.00` 的右侧洗盘点”；#6 融资同比追踪“冲破 `+40%` 狂热红线后的高位钝化拐头”）。

### 4.3 Stage 3: Pure Static Site Generator (`tracker build`)

1. **列式紧凑 JSON 契约（Columnar Payload Compression）**：
   放弃低效的对象数组 `[{"date":"2000-01-03","val":1.23}, ...]`（键名重复数千次），全部采用紧凑列式结构：
   ```json
   {
     "dates": ["2000-01-03", "2000-01-04"],
     "series": {
       "spread_10y2y": [0.18, 0.15],
       "spread_10y3m": [1.05, 1.01]
     }
   }
   ```
   单指标 25 年日频体积压缩 60%+，7 个指标 + 共享标普基准总数据体积控制在 `~700 KB` 原始大小（Gzip/Brotli 传输仅 `~180 KB`）。
2. **`file://` 与 HTTP(S) 双模零跨域输出**：
   生成器为每一份 `.json` 数据文件同步输出同名 `.js` 轻量包装文件（例如 `dist/data/indicators/0-buffett.js` 内容仅为一行 `window.__USMT_LOAD__("0-buffett", <JSON_PAYLOAD>);`）：
   - 当部署在 **Cloudflare Pages / Nginx / 本地 HTTP 服务**（`protocol` 为 `http:` 或 `https:`）时，前端 `DataLoader` 使用原生 `fetch('./data/indicators/0-buffett.json')` 按需异步拉取；
   - 当用户直接离线双击打开 **`file:///.../dist/index.html`**（`protocol === 'file:'`）时，浏览器禁止 `fetch()` 本地文件，前端 `DataLoader` 自动退化为动态插入 `<script src="./data/indicators/0-buffett.js">` 标签回调加载！同时前端所有脚本采用经典命名空间组织（`window.USMT.*` + `<script defer>`），不使用在 `file://` 下触发 CORS 报错的 `<script type="module">`，实现**零服务器双击即看且支持按需懒加载**。
3. **原子构建切换（Atomic `dist/` Swap）**：
   构建过程先写入临时目录 `dist.build_tmp/`，全部文件落盘并校验 JSON 语法及引用完整性后，通过目录重命名原子替换 `dist/`，杜绝 Nginx 在日更瞬间读取到半成品页面。

---

## 5. Data Integrity Guardrails (7 Hard Gates)

为兑现“100% 真实数据”承诺，`tracker validate` 在每次生成静态站前强制执行 7 道自动化门禁，任一门禁失败即阻断发布（返回非零退出码）：

1. **Gate 1 — 真实溯源门禁（Provenance Gate）**：检查 SQLite 中所有激活指标序列均关联有效的 `fetch_runs` 记录与非空 `raw_sha256` 快照文件，严禁存在无源孤儿数据。
2. **Gate 2 — 20 年历史跨度门禁（Historical Span Gate）**：断言每个主序列最早观测日期不晚于 `2000–2003`（对于官方指数本身诞生较晚的子序列如 `VIX3M` 始于 2007 年底、`ON RRP` 常态化始于 2013 年，严格按精确公开起始日断言并在前端界面透明标注）。
3. **Gate 3 — 时间单调性与连续性门禁（Monotonicity & Gap Gate）**：断言日期严格递增无重复；日频序列非周末/法定假期不得出现异常断档（如连续缺失超过阈值天），且无 `NaN` / `Infinity` / 字符串残留。
4. **Gate 4 — 量纲突变防呆门禁（Unit-Shift Outlier Gate）**：自动检测相邻观测值是否发生 `10x` / `1000x` 量级跳变（防范百万与十亿单位混用或百分比未乘 100）。
5. **Gate 5 — 历史牛熊地标实测断言（Historical Landmark Gate）**：用真实金融史铁证校验计算结果，防止公式写反或列偏移！包括但不限于：
   - **#0 巴菲特指标**：2000 年科网顶显著高于 2009 年次贷底（2009Q1 低谷 `< 75%`，2021Q4 峰值 `> 180%`）；
   - **#1 席勒 CAPE & ECY**：2000 年初 CAPE `> 40` 且 ECY 跌至极低/负值区间；2009 年 3 月 CAPE `< 15` 且 ECY 升至高安全垫区间；
   - **#2 美债利差**：2000、2006–2007、2022–2024 均出现 `10Y-2Y < 0` 倒挂，且 2023 年 `10Y-2Y` 深度倒挂曾跌破 `-0.90%`，2024 年下半年完成回正；
   - **#3 高收益债 OAS**：2008 年 12 月峰值突破 `20%`（`2008-12-15` 达 `21.82%`）；2020 年 3 月峰值突破 `10%`；2022 年加息周期高点于 `2022-07-05` 达 `5.99%`；平静期可低于 `3.5%`；
   - **#4 VIX & 期限结构**：2008 年四季度与 2020 年 3 月 `VIX` 峰值均突破 `80`，且危机顶峰 `VIX / VIX3M > 1.15`；
   - **#5 美联储净流动性**：2020–2021 大扩表后净流动性曾达 `$6T` 量级，且 `ON RRP` 在 2022–2023 峰值突破 `$2.2T`；
   - **#6 FINRA 融资杠杆**：2000、2007、2021（及 2026 年 5 月 `+53.7%`）牛市顶部前 `Margin Debt YoY` 同比增速均突破 `+40%` 狂热阈值，随后在熊市去杠杆期跌破 `-25%`（2001-03 `-41.7%`、2009-02 `-47.1%`、2022-12 `-33.3%`）。
6. **Gate 6 — 派生公式恒等门禁（Formula Identity Gate）**：随机抽样 50 个历史截面，重新验算官方席勒超额收益率恒等式 `ECY = 1/CAPE - (GS10/100 - ((CPI_t / CPI_{t-120})^(1/10) - 1))`（即采用 Shiller 原表第 16 列十年期历史年化通胀调整后的实际利率口径；TIPS `DFII10` 2003+ 仅作为可选辅助对照线）、`NetLiq = WALCL - TGA - RRP`、`Ratio = VIX / VIX3M`，误差须 `< 1e-4`。
7. **Gate 7 — 新鲜度透明披露门禁（Freshness Disclosure Gate）**：记录每条底层序列的真实最新观测日期（例如日频更新至前一日收盘、月频更新至上月末、季频 GDP 更新至最新官方公布季），前端精确展示各分项真实截止日，绝不将上季/上月静态值伪标为“今日实测”。

---

## 6. Daily Update Workflow & Offline Reproducibility

### 6.1 CLI Subcommands (`python3 -m tracker`)

| 命令 | 联网需求 | 核心职责与使用场景 |
| :--- | :---: | :--- |
| `python3 -m tracker update` | 需要 | **一键日更全流程**：顺序执行 `fetch` $\rightarrow$ `compute` $\rightarrow$ `validate` $\rightarrow$ `build` |
| `python3 -m tracker fetch` | 需要 | 增量拉取上游最新公开数据，更新 `data/raw/` 快照与 SQLite 原始表 |
| `python3 -m tracker fetch --from-raw` | **纯离线** | 不联网，从本地 `data/raw/` 缓存文件重建 SQLite 原始表 |
| `python3 -m tracker compute` | **纯离线** | 从 SQLite 原始表重算 7 大指标、分位数、Z-Score、历史极值与信号状态机 |
| `python3 -m tracker validate` | **纯离线** | 执行 7 道数据真实性与历史地标断言门禁，输出审计报告 |
| `python3 -m tracker build --offline` | **纯离线** | 读取已验证 SQLite + `content/commentary/*.yaml` + `web/`，原子生成 `dist/`（`< 0.5s`） |
| `python3 -m tracker serve --port 8080` | **纯离线** | 启动本地静态 HTTP 服务器预览 `dist/` |

### 6.2 Automated Daily Refresh (`scripts/daily_refresh.sh`)

美股收盘及 FRED / CBOE / 财政部日频序列通常在美东时间傍晚至次日凌晨完成归档。推荐通过 Linux `systemd --user` Timer 或 `crontab` 每日定时执行一次（例如北京时间每日 `08:30` / 东京时间 `09:30`）：

```bash
# crontab 示例：每天早上执行增量抓取 + 校验 + 静态构建
30 8 * * * cd /path/to/us-market-tracker && ./scripts/daily_refresh.sh >> data/refresh.log 2>&1
```

`daily_refresh.sh` 流程：
1. 执行 `python3 -m tracker update`；
2. 若 `validate` 通过，`dist/` 已原子更新（Nginx 本地挂载目录即刻生效；若部署于 Cloudflare Pages，脚本末尾可选追加 `npx wrangler pages deploy dist` 或推送静态分支）；
3. 若上游数据异常触发门禁拦截，保留上一版健康的 `dist/` 不变，并写入明确错误摘要。

---

## 7. Deployment Guide (Local / Cloudflare Pages / Workers / Nginx)

为保证在任何路径深度下零配置运行，`dist/index.html` 及脚本中的所有静态引用一律使用**相对路径**（`./assets/...`、`./data/...`），严禁硬编码绝对根路径 `/assets/...`。

### 7.1 Local Viewing（本地零成本查看）
- **方式 A（零服务直开）**：直接在文件管理器双击打开 `dist/index.html`（Firefox / Chrome 均自动走 `.js` 数据包装零跨域加载）。
- **方式 B（本地 HTTP 预览）**：运行 `python3 -m tracker serve --port 8080`，浏览器访问 `http://127.0.0.1:8080`。

### 7.2 Cloudflare Pages / Cloudflare Workers Static Assets
- **Cloudflare Pages 直接发布**：无需在云端配置任何 Node 构建命令，构建输出目录直接指定 `dist`（或本地构建后使用 CLI 直接上传静态包：`wrangler pages deploy dist --project-name us-market-tracker`）。
- **Cloudflare Workers Static Assets**：在 `wrangler.toml` 中仅需声明纯静态目录即可全球边缘分发：
  ```toml
  name = "us-market-tracker"
  compatibility_date = "2026-01-01"
  [assets]
  directory = "./dist"
  ```
- **`dist/_headers` 边缘缓存策略**（由构建器自动生成）：
  - `/assets/vendor/*`：长效不可变缓存 `Cache-Control: public, max-age=31536000, immutable`
  - `/index.html` 与 `/data/*`：适配每日更新 `Cache-Control: public, max-age=300, must-revalidate`
  - 附加严格离线自证 CSP 头：`Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'`（从浏览器底层证明零外部请求）。

### 7.3 Nginx Static Hosting
支持直接挂载根域名或任意子目录（如 `https://example.com/macro/`）：

```nginx
server {
    listen 80;
    server_name macro.example.com;
    root /var/www/us-market-tracker/dist;
    index index.html;

    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;

    location /assets/vendor/ {
        expires 365d;
        add_header Cache-Control "public, immutable";
    }

    location /data/ {
        expires 5m;
        add_header Cache-Control "public, must-revalidate";
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

---

## 8. Extensible Review Commentary Architecture (复盘点评可扩展设计)

宏观复盘的核心价值在于**“客观历史极值数据”与“人类实战周期洞察”的结合**。系统将复盘内容完全从前端代码中剥离，存放在 `content/` 下的纯文本 YAML 文件中，既保留出厂自带的高质量事实复盘，又让用户日后能像写笔记一样轻松扩充。

### 8.1 Two-Tier YAML Content Model

1. **全局历史事件锚点字典（`content/events.yaml`）**：
   统一维护 2000 年以来重大宏观牛熊节点（如 `2000-03` 科网泡沫见顶、`2002-10` 科网泡沫出清底、`2007-10` 次贷前夜大顶、`2008-11 / 2009-03` 次贷系统性大底、`2011-08` 美债降级与欧债冲击、`2016-02` 原油与高收益债信用冲击、`2018-12` 缩表恐慌底、`2020-03` 新冠流动性熔断坑、`2021-11` 放水牛大顶、`2022-10` 激进加息熊市底、`2024-08 / 近期` 周期节点）。主图表上的历史事件标注针（Event Pins）直接引用此标准事件 ID，保证 7 个指标视角下的历史坐标严丝合缝。
2. **单指标专属复盘文件（`content/commentary/<id>.yaml`）**：
   每个指标拥有独立 YAML 文件，包含三大结构化区块：
   ```yaml
   indicator_id: "3-hy-oas"
   methodology:
     core_logic: "股票投资者常死于叙事幻觉，而高收益债（垃圾债）机构投资者只关心企业能否活下去还本付息..."
     buy_discipline: "当 OAS 突破 8%（或超越历史均值 +2σ）且不再创新高、出现周线级拐头回落时，往往对应系统性危机最恐慌的黄金击球区。"
     sell_discipline: "当 OAS 长期压制在 3.0%–3.5% 以下，代表信用市场极度自满、风险补偿极薄，不宜激进加杠杆追高，但需配合利差走阔确认而非单凭低位做空。"
     blind_spots:
       - "2022 年激进加息熊市中，企业资产负债表因 2020-2021 低息锁长债而较健康，OAS 最高仅于 2022-07-05 升至 5.99%（10月股市见底时约 5.3%）未触及 8%，此时需结合 VIX 期限结构与席勒 ECY 辅助判断。"

   current_note: ""  # 可选：用户随时填写的当期主观跟踪研判，留空则仅展示系统客观状态解读

   reviews:
     - event_id: "gfc_2008_bottom"
       date: "2008-12-15"            # 构建器会自动从 SQLite 查询该日期附近真实指标读数与标普点位！
       signal_type: "bottom_fish"    # bottom_fish | top_escape | watch_warning | lesson
       headline: "雷曼破产后信用冰封极值（OAS 达 21.82%），拐头确认世代大底"
       summary: "2008 年 12 月 15 日高收益债 OAS 飙升至历史极值 21.82% 后率先见顶回落，比标普 500 最终低点（2009 年 3 月 676 点）提前约两个半月发出信用修复先行信号。"
       user_notes:                   # 用户可随时追加多条个人复盘感悟
         - "核心启示：信用利差见顶往往领先或同步于股市大底；左侧最黑时刻不必猜绝对最低点，等利差从峰值回落 150-200 bps 右侧上车依然能吃下完整主升浪。"
       tags: ["系统性危机", "信用先行", "右侧拐头"]
   ```

### 8.2 Auto-Enrichment & Zero-Friction Authoring Workflow
- **真实数据自动注入（Auto-Lookup Enrichment）**：用户在 YAML 中新增一条历史或未来复盘记录时，**只需填写 `date`、`signal_type`、`headline` 和文字点评**，无需手工查表抄写数字！`tracker build` 会自动根据 `date` 从已验证的 SQLite 中提取当时的**真实指标精确值、历史分位数、标普 500 收盘价，以及此后 6 个月 / 1 年 / 2 年的标普真实涨跌幅**，自动拼装到前端复盘卡片上。
- **0.3 秒离线热更新**：修改任意 `content/commentary/*.yaml` 后，只需运行 `python3 -m tracker build --offline`，无需联网、无需重抓数据，静态页即刻呈现最新复盘。
