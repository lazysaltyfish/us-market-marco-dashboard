# 美股宏观抄底逃顶观测台 (`us-market-tracker`)

> **US Stock Market Macro Top/Bottom Observatory (2000–Present)**
> 纯静态输出 · 100% 真实公开数据 · 零 Node.js / 零外链 CDN · 100% 离线可重现 · 支持 `file://` 本地直开与 Cloudflare Pages / Nginx 零配置部署

---

## 核心特性

- **7 大跨周期宏观指标定制看板**（拒绝单一通用折线模板，每个指标配备专属顶栏微件与多窗格 ECharts 联动图）：
  | # | 指标 | 英文 / 核心公式 | 周期定位 |
  | :-: | :--- | :--- | :--- |
  | `#0` | **巴菲特指标** | `Wilshire 5000 (^W5000) / Nominal GDP × 100` + 动态回归趋势通道 & Fed Z.1 校验 | 跨周期长期估值总锚 |
  | `#1` | **席勒超额收益率** | `ECY = 1/CAPE − 10Y Real Rate`（含 TIPS 口径对照与后续 10 年回报实证表） | 估值与真实利率引力场 |
  | `#2` | **美债收益率曲线利差** | `10Y − 2Y` & `10Y − 3M`（四阶段状态时钟，重点突出**长期倒挂后的回正窗口**） | 经济衰退与周期大顶计时器 |
  | `#3` | **高收益债信用利差** | `ICE BofA US High Yield OAS`（`1996-12` 至今无缝拼接 + 分布直方图 + 拐头雷达） | 系统性危机大底之王 |
  | `#4` | **VIX 恐慌指数 & 期限结构** | `VIX` & `VIX / VIX3M`（两步狙击器：`≥ 1.05` 倒挂蓄能 → `< 1.00` 右侧洗盘买点） | 右侧恐慌坑波段狙击手 |
  | `#5` | **美联储净流动性** | `WALCL − TGA − ON RRP`（水池加减法面板 + `4W/13W Δ` 注水/抽水指示） | QE 时代中期市场水源 |
  | `#6` | **融资融券杠杆率** | `FINRA Margin Debt / GDP` & `YoY%`（`>+40%` 狂热冲高后回落 `<+30%` 逃顶拐头） | 巴菲特指标的杠杆双生子 |

- **100% 真实公开数据源（Zero Mock / Zero Fabrication）**：全部数据来自 FRED、Shiller (`shillerdata.com`)、CBOE、FINRA、Yahoo Finance 及 Internet Archive 归档的同源 FRED 历史 CSV，并内置经 SHA-256 校验的 `data/seed/` 历史基线。
- **8 道自动化数据真实性门禁（`G1–G8`）与 35 个历史地标断言（`L01–L35`）**：任何门禁失败自动阻断构建，完整保留上一版健康 `dist/`。
- **纯 Python 3 离线栈（零 Node.js / 零编译扩展）**：仅依赖 Python 标准库 + 系统 `httpx` / `PyYAML` / `Jinja2` + 纯 Python 轮子 `xlrd` / `openpyxl`，前端本地托管 Apache ECharts `6.1.0`（SHA-256 锁定），运行期严格 CSP `default-src 'self'` 零外联。
- **双模静态产物（`.json` + `.js` 孪生包装）**：
  - HTTP(S) 下通过 `fetch('./data/*.json')` 按需加载；
  - 双击本地 `file:///.../dist/index.html` 自动走 `<script src="./data/*.js">` 零跨域加载。
- **可扩展结构化复盘点评（`content/commentary/*.yaml`）**：支持 `{{value}}`、`{{pct}}`、`{{spx_close}}`、`{{spx_fwd_12m}}` 等占位符从 SQLite 自动注入真实历史数值，修改 YAML 后 **< 0.5 秒纯离线重建**。

---

## 三段式流水线架构

```text
Stage 1 (联网唯一阶段)           Stage 2 (100% 离线)                Stage 3 (100% 离线)
FRED / Shiller / CBOE /      ┌─> tracker compute                ┌─> tracker build --offline
FINRA / Yahoo / Wayback ─────┼─> SQLite (indicator_series &     ┼─> content/events.yaml &
  └─> tracker fetch          │           indicator_results)     │   content/commentary/*.yaml
      ├─> data/raw/          └─> tracker validate (G1-G8,       │   web/ (HTML/CSS/JS/ECharts)
      └─> data/market_tracker.sqlite3     L01-L35 门禁)          └─> dist/ (原子替换, .json+.js)
```

详细技术文档见：
- 系统架构：[docs/architecture.md](docs/architecture.md)
- 前端视觉与 7 视图蓝图：[docs/frontend-plan.md](docs/frontend-plan.md)
- 公开数据源实测审计：[docs/data-sources.md](docs/data-sources.md)
- 工程契约与验收规范：[docs/implementation-spec.md](docs/implementation-spec.md)

---

## 快速开始（Setup）

### 1. 创建虚拟环境（复用系统预装库，零 C 编译）

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
```

### 2. 一键联网抓取、计算、校验并构建静态站

```bash
.venv/bin/python -m tracker update
```

### 3. 本地查看静态看板

- **方式 A — 零服务器双击直开**：直接用浏览器打开 `dist/index.html`（`file://` 模式自动加载 `.js` 孪生数据文件）。
- **方式 B — 本地 HTTP 预览服务**：
  ```bash
  .venv/bin/python -m tracker serve --port 8080
  # 访问 http://127.0.0.1:8080
  ```

---

## CLI 子命令速查

| 命令 | 联网 | 说明 |
| :--- | :---: | :--- |
| `.venv/bin/python -m tracker update` | 是 | 完整日更流水线：`fetch` → `compute` → `validate` → `build`（任一门禁失败自动保留旧 `dist/`） |
| `.venv/bin/python -m tracker fetch [--only fred,cboe]` | 是 | 增量抓取上游数据、落盘 `data/raw/` 原始快照、执行重叠窗口拼接 |
| `.venv/bin/python -m tracker fetch --from-raw` | **否** | 纯离线从 `data/raw/` 最新快照重建 SQLite 原始表 |
| `.venv/bin/python -m tracker seed import` | **否** | 校验 `data/seed/SHA256SUMS` 并导入入库真实历史种子基线（绝不覆盖已有实时行） |
| `.venv/bin/python -m tracker seed export` | **否** | 从当前 SQLite 导出种子 CSV、更新 `SHA256SUMS` 与 `SOURCES.md` |
| `.venv/bin/python -m tracker compute [--as-of YYYY-MM-DD]` | **否** | 重算标普基准、7 大指标序列、统计分位、极值、周期事件与信号状态机 |
| `.venv/bin/python -m tracker validate [--json report.json]` | **否** | 执行 8 道数据真实性门禁与 35 项历史地标断言（失败返回退出码 `2`） |
| `.venv/bin/python -m tracker build [--offline] [--out dist] [--force]` | **否** | 校验 Schema、渲染复盘占位符、拷贝前端资源并原子替换 `dist/` |
| `.venv/bin/python -m tracker serve [--port 8080] [--dir dist]` | **否** | 启动本地静态 HTTP 服务器 |
| `.venv/bin/python -m tracker status` | **否** | 查看 33 条序列的时间跨度、最新观测日与上游状态 |

---

## 100% 离线重建与种子模式

即使在完全断网或全新克隆仓库的环境下，也能直接凭借入库的 `data/seed/` 真实历史基线构建完整 25+ 年看板：

```bash
.venv/bin/python -m tracker seed import
.venv/bin/python -m tracker compute
.venv/bin/python -m tracker validate
.venv/bin/python -m tracker build --offline
```

若本机已有 `data/raw/` 缓存，也可离线从原始文件重建：

```bash
.venv/bin/python -m tracker fetch --from-raw
.venv/bin/python -m tracker compute
.venv/bin/python -m tracker validate
.venv/bin/python -m tracker build --offline
```

---

## 每日定时自动更新（Cron / Systemd）

脚本 [scripts/daily_refresh.sh](scripts/daily_refresh.sh) 内置 `flock` 并发防重入锁、UTC 日志时间戳与退出码保护（校验失败时绝不覆盖线上 `dist/`）。

### Crontab 示例（每日 08:30 运行）

```cron
30 8 * * * /path/to/us-market-tracker/scripts/daily_refresh.sh >> /path/to/us-market-tracker/data/refresh.log 2>&1
```

### Systemd User Timer 示例

`~/.config/systemd/user/us-market-tracker.service`：
```ini
[Unit]
Description=Daily refresh for US Market Tracker

[Service]
Type=oneshot
WorkingDirectory=/path/to/us-market-tracker
ExecStart=/path/to/us-market-tracker/scripts/daily_refresh.sh
```

`~/.config/systemd/user/us-market-tracker.timer`：
```ini
[Unit]
Description=Run US Market Tracker daily refresh

[Timer]
OnCalendar=*-*-* 08:30:00
Persistent=true

[Install]
WantedBy=timers.target
```

启用：`systemctl --user enable --now us-market-tracker.timer`

---

## 纯静态部署指南

所有 HTML/JS/CSS 引用均采用相对路径（`./assets/...`、`./data/...`），支持根路径 `/` 与任意子目录部署。构建产物自动包含 `dist/_headers`（严格 CSP + 边缘缓存策略）与 `dist/robots.txt`。

### 1. Cloudflare Workers Static Assets + GitHub Actions（推荐）

仓库已内置 [cloudflare.config.ts](cloudflare.config.ts)（Worker 名称：`us-market-marco-dashboard`）与 [.github/workflows/deploy.yml](.github/workflows/deploy.yml)，通过 Cloudflare 官方 `cf` CLI 部署纯静态 `dist/`：

- **自动化触发**：推送到 `main`、每个美股交易日收盘后（周二至周六 `01:30 UTC`）定时运行，或手动触发 `workflow_dispatch`。
- **门禁保护**：每次运行先执行 `pytest` 与 `G1–G8` 数据校验门禁，校验失败自动中止而不覆盖线上站点；PR 上仅跑离线构建与 `cf deploy ./dist --dry-run`。
- **仓库 Secrets 配置**（GitHub `Settings → Secrets and variables → Actions`）：
  - `CLOUDFLARE_API_TOKEN`：具备 Workers 写权限的 API Token（首次创建 Worker 需 Workers product `Admin`，后续可缩权至该 Worker 的 `Editor`）。
  - `CLOUDFLARE_ACCOUNT_ID`：Cloudflare 账号 ID。
  - `FRED_API_KEY`（推荐）：免费 FRED 官方 API Key；配置后自动走 `api.stlouisfed.org` 官方 JSON 接口，避免 `fredgraph.csv` 在云机房 IP 上触发 Akamai 限流或挂起（未配置时自动回退至 `fredgraph.csv`）。
- **本地手动部署**（需 Node.js ≥ 22.18 与 `npm i -g cf`）：
  ```bash
  cf deploy ./dist --dry-run   # 免登录本地预检
  cf deploy ./dist             # 发布到 Cloudflare Workers Static Assets
  ```

### 2. Cloudflare Pages（备选）

- **方式 A（Dashboard 直连静态产物）**：构建命令留空，输出目录填 `dist`。
- **方式 B（CLI 推送）**：
  ```bash
  wrangler pages deploy dist --project-name us-market-tracker
  ```
  或在定时脚本中设置环境变量 `CF_PAGES_PROJECT=us-market-tracker ./scripts/daily_refresh.sh`。

### 3. Nginx 静态托管（支持根域名或子路径 `/macro/`）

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

## 扩充与维护复盘点评（Review Commentary）

复盘内容与代码完全解耦，存放于：
- 全局事件时间锚点：[content/events.yaml](content/events.yaml)
- 7 个指标独立复盘文件：`content/commentary/0-buffett.yaml` … `content/commentary/6-margin-debt.yaml`

### 编写规范与数据占位符

为保证 100% 真实数据口径一致，复盘正文（`headline_zh` / `body_zh`）中描述历史读数时**必须使用占位符**，严禁手写小数；构建器会自动从 SQLite 查表替换并填充 `auto` 统计胶囊：

| 占位符 | 渲染含义 |
| :--- | :--- |
| `{{value}}` | 该复盘日期（或最近前值）的主指标真实读数 |
| `{{pct}}` | 该读数在全历史统计窗口中的分位数（0–100） |
| `{{metric:<name>}}` | 同指标其他分项在该日期的真实读数（如 `{{metric:cape}}`、`{{metric:vix}}`、`{{metric:margin_gdp}}`） |
| `{{spx_close}}` | 当日（或最近交易日）标普 500 收盘点位 |
| `{{spx_fwd_3m}}` / `{{spx_fwd_6m}}` / `{{spx_fwd_12m}}` / `{{spx_fwd_24m}}` | 此后 3 / 6 / 12 / 24 个月标普 500 真实涨跌幅（%） |
| `{{date}}` | 实际匹配到的观测日期 |

示例（新增一条复盘到 `content/commentary/3-hy-oas.yaml`）：

```yaml
  - event_id: covid_bottom        # 可选，引用 content/events.yaml 中的事件 ID
    date: "2020-03-26"            # 必填 YYYY-MM-DD
    signal_type: bottom_fish      # bottom_fish | top_escape | watch_warning | lesson
    headline_zh: "信用危机拐头确认：OAS 回落至 {{value}}%"
    body_zh: "当日标普 {{spx_close}}，此后 12 个月标普表现 {{spx_fwd_12m}}%。"
    tags: ["流动性救援", "右侧拐头"]
    user_notes_zh:
      - "个人复盘心得可随时追加在此列表。"
```

保存 YAML 后运行离线构建即可生效（`< 0.5s`）：

```bash
.venv/bin/python -m tracker build --offline
```

---

## 运行自动化测试

```bash
# 全量离线测试套件（自动拦截所有外网 socket 连接）
.venv/bin/pytest -q

# 仅测试在线数据源连通性与格式（需联网）
.venv/bin/pytest -m live -q
```
