# AnyRouter Check-Pro

> Windows 桌面端的 **AnyRouter / AgentRouter 自动签到工具**，告别命令行脚本，告别黑窗口。
> pywebview + HTML/JS + Python + SQLite + Playwright，本地运行，数据不出本机。

---

感谢社区支持：[https://linux.do](https://linux.do)


## 一、项目简介

AnyRouter Check-Pro 是一个面向 [anyrouter.top](https://anyrouter.top) / [agentrouter.org](https://agentrouter.org) 等 New-API 系站点的**桌面可视化签到工具**。

它没有 Web 服务器，本质上是一个本地 App：用 pywebview 把 HTML 当作 GUI 渲染，后端用 Python 处理业务，数据落到本地 SQLite 文件。所有账号 Cookie 仅保存在 `%APPDATA%/anyrouter-check-pro/data.db`，**不会上传任何远端**。

### 解决了什么问题

| 痛点                                                | 本工具的做法                                              |
| --------------------------------------------------- | --------------------------------------------------------- |
| AnyRouter 登录页有阿里云 WAF JS 挑战，纯 httpx 直签会 403 | 用 Playwright 启动 headless Edge / Chrome 拿 WAF Cookie 后再签 |
| 多账号要写一堆脚本                                  | UI 里管理任意多账号，一键全部签到                          |
| 不想每天手动点                                      | 内置 Cron 定时调度器，可按表达式定时自动签到               |
| 想看历史余额涨跌                                    | 自动记录每次签到前后的额度，提供数据视图                   |
| 不想为了 Chromium 下载 200MB                        | 自动嗅探系统已安装的 Edge / Chrome 直接复用                |

---

## 二、核心功能

### 1. 账号管理
- 添加 / 编辑 / 删除 / 启停账号
- 支持多 Provider：内置 `anyrouter` 与 `agentrouter`，可在 UI 内自定义新站点
- 字段：账号备注名、站点、Cookie 字符串、`new-api-user` ID

### 2. 签到执行
- 单账号签到 / 批量签到所有已启用账号
- 实时日志推送（后台线程 → 前端 `appendLog`）
- 自动处理 WAF Cookie：缓存 + 失效重取
- 同时支持两种签到模式：
  - **手动模式**：POST 调签到接口（anyrouter 模式）
  - **被动模式**：仅访问用户信息接口由站点自动完成签到（agentrouter 模式）

### 3. 定时任务
- 自实现的五字段 Cron 表达式解析（支持 `*` / `N-M` / `*/N` / `N,M,K` 等所有标准语法）
- 单层哈希时间轮调度器，60 槽分钟级 tick，开销极低
- 可为每个任务指定执行的账号子集，或留空 = 所有已启用账号
- 记录每次任务的成功 / 失败统计与日志

### 4. 数据视图
- **签到历史**：分页 + 按账号、按状态筛选
- **余额数据**：每次签到前后自动写入快照，便于观察余额涨跌
- **定时任务日志**：每次自动签到的成败明细

### 5. Provider 站点配置
- UI 内可视化新增 / 编辑非内置站点（无需改代码、无需改 `.env`）
- 内置站点不可删除但可参考其字段
- 也支持 `.env` 中通过 `PROVIDERS` JSON 注入（适合脚本部署）

### 6. 环境检测
- 检测系统 Edge / Chrome 是否可用
- 若都没有，App 内一键 `python -m playwright install chromium`（后台执行，无黑窗）

---

## 三、应用截图

> 以下截图按 App 内左侧导航顺序展示，对应 `img/` 目录下 `1.png` ~ `7.png`。

### 1. 账号管理

![账号管理](img/1.png)

### 2. 签到执行

![签到执行](img/2.png)

### 3. 签到历史

![签到历史](img/3.png)

### 4. 余额数据

![余额数据](img/4.png)

### 5. 定时任务

![定时任务](img/5.png)

### 6. 站点配置

![站点配置](img/6.png)

### 7. 环境检测

![环境检测](img/7.png)

---

## 四、整体架构

```
┌──────────────────────────────────────────────┐
│   pywebview 窗口（单进程 / 单窗口）             │
│  ┌────────────────┐    ┌──────────────────┐  │
│  │  HTML/JS 前端  │◄──►│  Python Api 桥   │  │
│  │  (gui/html/*)  │    │  (gui/app.py)    │  │
│  └────────────────┘    └────────┬─────────┘  │
│                                  │             │
│            ┌─────────────────────┼─────────┐  │
│            ▼                     ▼         ▼  │
│       core/checkin.py    core/scheduler   SQLite
│       (httpx+Playwright)  (cron时间轮)    data.db │
└──────────────────────────────────────────────┘
```

### 三层职责

| 目录                       | 职责                                                                                                                                                                       |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `core/`                    | 纯业务后端：SQLite 封装、Provider 配置、签到流程、Cron 解析、时间轮调度器                                                                                                  |
| `gui/app.py`               | Python ↔ JS 桥。`Api` 类的 public 方法全部暴露为 `window.pywebview.api.xxx()`，返回值统一为 `json.dumps` 字符串。后台线程通过 `window.evaluate_js(...)` 回推 UI 更新。 |
| `gui/html/`                | 纯静态前端，无任何框架：`index.html` + `app.js` + `style.css`。原生 DOM 操作切页、调 API、渲染表格。                                                                       |

### WAF 绕过流程（anyrouter 关键路径）

1. `core/checkin.py` 先查注册表 `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\` 下的 Edge / Chrome，命中就直接用本机已有浏览器，避免下载 Chromium。
2. 未命中时 fallback 到 Playwright `channel='msedge'`；再失败才提示用户手动下载 Chromium。
3. Playwright 以 headless + `--disable-blink-features=AutomationControlled` 等参数访问登录页，等 `networkidle` 后从 context 抓取 `acw_tc` / `cdn_sec_tc` / `acw_sc__v2` 等 WAF Cookie。
4. 将 WAF Cookie 与用户业务 Cookie 合并后注入 httpx 客户端，调签到接口与用户信息接口。

### 数据存储

数据库文件：`%APPDATA%/anyrouter-check-pro/data.db`（启用 `journal_mode=WAL`，允许后台线程与 UI 线程并发读写）

| 表名              | 作用                                                       |
| ----------------- | ---------------------------------------------------------- |
| `accounts`        | 账号配置                                                   |
| `checkin_logs`    | 每次签到的状态、消息、前后额度                             |
| `balance_records` | 每次查询的额度快照                                         |
| `schedules`       | 定时任务（cron 表达式 + 账号子集）                          |
| `schedule_logs`   | 定时任务每次触发的执行结果                                 |
| `providers`       | 站点 Provider 配置（含内置 `anyrouter` / `agentrouter`） |

---

## 五、安装与运行

### 环境要求

- Windows 10 / 11
- Python ≥ 3.11
- 系统已安装 Edge 或 Chrome（推荐，可省 Chromium 下载）

### 开发运行

```bash
# 1. 安装依赖
pip install -e .

# 2. 安装 Playwright Chromium（系统已有 Edge / Chrome 可跳过）
python -m playwright install chromium

# 3. 启动
python main.py
```

### 打包为单文件 App

```bash
pyinstaller build.spec
# 产物：dist/AnyRouterCheckPro/AnyRouterCheckPro.exe
```

`build.spec` 已配置为 onedir + windowed，**不打包 Chromium**（运行时按需嗅探系统浏览器或下载）。

---

## 六、使用逻辑（一次跑通的最短路径）

```
启动 App
   │
   ▼
①「环境检测」页 ─── 确认 Edge / Chrome / Chromium 至少一个可用
   │（任意一个 OK 即可，没有的话点"下载 Chromium"）
   ▼
②「账号管理」页 ─── 新增账号
   │   ├─ 选择 Provider（anyrouter / agentrouter / 自定义）
   │   ├─ 名称：任意备注
   │   ├─ Cookie：从浏览器 DevTools 复制（要先登录目标站点）
   │   └─ api_user：登录后请求头里的 `new-api-user` 值
   ▼
③「签到执行」页 ─── 点"立即签到所有启用账号"
   │（首次会自动启动 Playwright 拿 WAF Cookie，可能需 10~20s）
   ▼
④「签到历史 / 余额数据」页 ─── 查看结果
   │
   ▼
⑤（可选）「定时任务」页 ─── 设置 cron 表达式，让程序自动签
       例：0 8 * * *   每天 8 点签
           30 9 * * 1  每周一 9:30 签
```

### 获取 Cookie 与 api_user 的方法

1. 浏览器登录 [anyrouter.top](https://anyrouter.top)
2. F12 打开 DevTools → Network 面板
3. 刷新页面，找到任意一个 `/api/user/self` 请求
4. **Cookie**：在请求头里复制 `Cookie:` 整行的值（不含 `Cookie:` 前缀）
5. **api_user**：在请求头里找 `new-api-user`，复制它的值（通常是用户数字 ID）

### Cron 表达式速查

```
┌──── 分钟 (0-59)
│ ┌── 小时 (0-23)
│ │ ┌── 日 (1-31)
│ │ │ ┌── 月 (1-12)
│ │ │ │ ┌── 周 (0-6，0=周日)
│ │ │ │ │
* * * * *
```

| 表达式        | 含义                          |
| ------------- | ----------------------------- |
| `0 8 * * *`   | 每天 8:00                     |
| `30 9 * * 1`  | 每周一 9:30                   |
| `0 */2 * * *` | 每隔 2 小时                   |
| `0 0,12 * * *`| 每天 0 点和 12 点             |

---

## 七、配置自定义站点

### 方式 A：UI 内添加（推荐）

「站点配置」页 → 新增 Provider → 填写域名、登录路径、签到接口路径、需要绕过的 WAF Cookie 名称。

### 方式 B：通过 `.env` 注入（适合脚本/批量部署）

在项目根目录创建 `.env`：

```dotenv
PROVIDERS={"my_site":{"domain":"https://example.com","login_path":"/login","sign_in_path":"/api/user/sign_in","user_info_path":"/api/user/self","api_user_key":"new-api-user","bypass_method":"waf_cookies","waf_cookie_names":["acw_tc"]}}
```

字段说明：

| 字段                | 含义                                                                                  |
| ------------------- | ------------------------------------------------------------------------------------- |
| `domain`            | 站点根 URL                                                                            |
| `login_path`        | 登录页路径，用于 Playwright 拿 WAF Cookie                                             |
| `sign_in_path`      | 签到接口路径；填 `null` 表示访问用户信息接口时由站点自动签到                          |
| `user_info_path`    | 用户信息接口路径                                                                      |
| `api_user_key`      | 请求头中携带用户 ID 的 Header 名（绝大多数 New-API 站点是 `new-api-user`）            |
| `bypass_method`     | 绕过方式，`waf_cookies` 或留空                                                        |
| `waf_cookie_names`  | 需要从浏览器拿到的 WAF Cookie 名列表                                                  |

---

## 八、目录结构

```
anyrouter-check-pro/
├── main.py                 # 入口：初始化 DB + 启动 pywebview
├── pyproject.toml          # 依赖与 ruff 配置
├── build.spec              # PyInstaller 打包配置
├── core/
│   ├── database.py         # SQLite 封装，所有表的 CRUD
│   ├── config.py           # ProviderConfig dataclass + 加载逻辑
│   ├── checkin.py          # 签到主流程（Playwright + httpx）
│   ├── cron.py             # 五字段 cron 解析（自实现，无第三方依赖）
│   └── scheduler.py        # 单层哈希时间轮调度器
├── gui/
│   ├── app.py              # pywebview 启动 + Api 桥
│   └── html/
│       ├── index.html      # 左侧导航 + 多页面
│       ├── app.js          # 原生 DOM 切页、调 API、渲染
│       └── style.css       # 自写样式
└── img/                    # README 截图素材
```

---

## 九、技术栈

| 层级       | 选型                                                         |
| ---------- | ------------------------------------------------------------ |
| GUI 容器   | [pywebview](https://pywebview.flowrl.com/) ≥ 4              |
| 前端       | 原生 HTML / CSS / JavaScript（无框架）                        |
| HTTP 客户端 | [httpx](https://www.python-httpx.org/) ≥ 0.24（HTTP/2）     |
| 浏览器自动化 | [Playwright](https://playwright.dev/python/) ≥ 1.40         |
| 存储       | SQLite（标准库 `sqlite3`，WAL 模式）                         |
| 配置       | [python-dotenv](https://github.com/theskumar/python-dotenv) |
| 打包       | PyInstaller（onedir + windowed）                             |
| Lint       | ruff（line-length = 120）                                    |

---

## 十、常见问题

**Q1：第一次签到为什么很慢？**

    A：需要启动 headless 浏览器拿 WAF Cookie，正常 10~20s。后续会复用 Cookie 直到失效。

**Q2：余额数据是怎么记录的？**
    
A：每次签到会查询前后两次额度并写入 `balance_records`，独立查询余额时也会写一条快照。

**Q3：删了 `data.db` 会怎样？**

    A：账号、签到历史、余额记录全丢，代码不受影响。`data.db` 在 `%APPDATA%/anyrouter-check-pro/` 下，迁移机器时拷贝过去即可。

**Q4：定时任务窗口关闭后还会跑吗？**

    A：不会。本工具是桌面 App，进程退出即停止调度。如需 7×24 跑，请放服务器跑命令行版脚本或保持 App 后台运行。

**Q5：cookie 和 api_user 会上传到哪里？**

    A：哪都不去。所有数据只在本地 SQLite 中，签到请求直接从你的机器发到目标站点。

---


## License

本仓库目前未声明开源许可证，默认所有权利保留。商用 / 二次分发请先联系作者。
