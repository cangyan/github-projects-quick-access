# Flow.Launcher.Plugin.GitHubProjectsQuickAccess

Multi-GitHub account **GitHub Projects (v2)** quick access plugin with Chrome Profile isolation.

Sibling plugin: [cangyan/github-quick-access](https://github.com/cangyan/github-quick-access) (same
multi-account + Chrome Profile machinery, but targets repositories instead of projects).

## Features

- **Multi-account management**: Add multiple GitHub accounts, each with independent Token and Chrome Profile
- **Auto organization discovery**: Automatically fetch user's organizations via Token API, no manual config needed
- **Project search**: Enter `ghp <keyword>` to search Project v2 by title / owner / project number
- **View navigation**: Select a project → list every saved view → one click opens the view URL
  (e.g. `https://github.com/users/cangyan/projects/4/views/2`)
- **Chrome Profile isolation**: Each GitHub account maps to a separate Chrome Profile, no switching needed
- **Local cache**: Project list cached locally, search is instant
- **Multi-language**: Supports English, Chinese, Japanese (selectable in settings)

## Install

1. Download `GitHubProjectsQuickAccess-0.1.0.zip` and extract to Flow Launcher plugin directory
2. Restart Flow Launcher
3. Configure GitHub accounts in plugin settings

## Configuration

### 1. Generate GitHub Personal Access Token

Visit https://github.com/settings/tokens
- Generate a classic token
- Required scopes: `repo`, `read:user`, **`read:project`**

> ⚠️ `read:project` is the one people forget. Without it the GraphQL API returns an **empty list**
> instead of an error — the symptom looks like "this account has no projects".

### 2. Configure Account

Add accounts in the plugin settings (Account config JSON):

```json
[
  {
    "alias": "Personal",
    "token": "ghp_xxxxxxxxxxxx",
    "chrome_profile_path": "C:\\Users\\YourUser\\AppData\\Local\\Google\\Chrome\\User Data\\Profile 1"
  },
  {
    "alias": "Work",
    "token": "ghp_yyyyyyyyyyyy",
    "chrome_profile_path": "C:\\Users\\YourUser\\AppData\\Local\\Google\\Chrome\\User Data\\Profile 2"
  }
]
```

### 3. UI Language

Set `language` in settings to: `en`, `zh`, or `ja` (default: `en`)

### 4. Chrome Profile Creation

- Open Chrome Settings → Add person/profile
- Or create new profile at `chrome://settings/`
- Log in to the corresponding GitHub account

## Usage

```
ghp <keyword>   - Search projects
ghp refresh    - Refresh all accounts' project cache
ghp help       - Show help
```

### Interaction Flow

1. Enter `ghp <keyword>` to search projects
2. Select a project and press Enter → expands into the project's view list
3. Select a view → opens that view in the Chrome Profile bound to that account

### Search Results Example

```
# Search list (select project + Enter)
聚合汇众  Public project | juhehz #1 | 3 views | Live

# After selection, shows view options
Project home   Public project | juhehz #1 | Live
Table          view #1 | https://github.com/orgs/juhehz/projects/1/views/1
Kanban         view #2 | https://github.com/orgs/juhehz/projects/1/views/2
```

## Technical Highlights

- **Project v2 has no REST API**: everything goes through GraphQL
  (`viewer { projects }` + `organization(login:) { projects }`)
- **Zero external dependencies**: Pure Python stdlib (urllib, json)
- **Embedded Python compatible**: Optimized for Flow Launcher's embedded Python environment
- **Native JSON-RPC**: Direct stdin/stdout communication with Flow Launcher

## Development

```bash
# Local debug
python main.py

# Run tests
python -m pytest test/ -v
```

---

## Flow Launcher 插件开发要点（真机实测，2026-12-01）

这五条是本插件真机调试撞出来的，**每一条都对应一个版本修复**，写 Flow Launcher 插件基本都会遇到：

| # | 机制 | 后果 | 本插件的处置 |
|---|---|---|---|
| 1 | **Flow Launcher 自己剥触发词**：`parameters[0]` 是「用户输入」，不含 `ghp` | 插件若再自己剥一次、或用 `startswith("ghp ")` 判（尾部空格已被 `strip()` 吃掉），裸 `ghp` 会被当成项目标题去搜 → 搜不到 → **空列表**（=「插件没反应」）| `plugin_common.strip_keyword()` 统一处理；触发词**只有一份真值源** |
| 2 | **Flow Launcher 读到响应就杀进程** | 后台线程做的异步刷新**永远写不进缓存**，而 UI 已经显示「刷新完成」 | 刷新**同步**完成（多账号并发但 join 完再返回），并报**真实**结果 |
| 3 | **action 请求带 `"settings": null`** | 只靠请求里的 settings 找账号的 action → 账号查不到 → **静默 return** → 「回车没反应」 | action 参数**自带** Chrome Profile 路径与别名，不依赖 settings |
| 4 | **自定义 action 的返回行不替换结果列表** | 用自定义方法展开下一层 → 列表不变 → 用户反复按回车 | 展开走**内置** `Flow.Launcher.ChangeQuery`（改写搜索词 → `query()` 再查一次）；自定义 action 只用来做**副作用**（开浏览器） |
| 5 | **`Organization.login` 字段硬性要求 `read:org` scope** | 查了它 → 整条 GraphQL 查询报错 → 一个项目都读不到 | 一律不查 `Organization.login`；owner 从**项目 URL 反推**；每个 owner **独立查询**（一处失败不连累其它）|

> ⚠️ **日志别落 token**：Flow Launcher 经 argv 传整个请求（`settings.accounts_json` 里含明文 token）
> ⇒ 本插件的日志把 token 替换成 `***REDACTED***`。

### 排查用的日志

`%APPDATA%\FlowLauncher\Logs\github-projects-quick-access.log`

| 日志行 | 含义 |
|---|---|
| `ACTION openUrl: params=[...]` | 插件收到了「打开」action |
| `ACTION selectProject: params=[...]` | 插件收到了「展开」action |
| `UNHANDLED method=...` | Flow Launcher 发的方法名我们没实现 |
| `openUrl: chrome open failed (...)` | 浏览器没被拉起，原因在括号里 |
| `Query returning N results` | 搜索返回了几行 |

### 故障速查

| 症状 | 多半是 |
|---|---|
| 输入 `ghp` 完全没反应 | 插件没被加载 → 看 `%APPDATA%\FlowLauncher\Logs\FlowLauncher.log` |
| 提示「缓存为空」 | 没跑过 `ghp refresh`，或刷新失败了（看刷新那一行的 SubTitle） |
| 提示「刷新失败 / read:org」 | token 缺 `read:org` ⇒ 读不到**组织下**的项目（个人项目不受影响）|
| 回车后列表不变 | 展开要用 `Flow.Launcher.ChangeQuery`，别用自定义 action 返回行 |
| 回车后浏览器没开 | 看日志里 `chrome open failed (...)` 的括号内容（路径 / Profile 名）|

## Directory Structure

```
.
├── github_client.py         # GraphQL Project v2 client (urllib)
├── chrome_profile.py        # Chrome Profile detection + open + project URL builder
├── cache_manager.py         # Project cache management
├── plugin_common.py         # 触发词唯一真值源 + strip_keyword
├── main.py                  # Plugin entry point
├── SettingsTemplate.yaml    # Settings UI template
├── plugin.json              # Plugin manifest
├── plugin/
│   ├── __init__.py          # JSON-RPC protocol handler
│   ├── ui.py                # Query logic (settings-UI entry path)
│   └── translations/        # i18n (en.json, zh.json, ja.json)
└── assets/                  # Icon resources
```

## License

MIT
