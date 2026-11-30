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

## Directory Structure

```
.
├── github_client.py         # GraphQL Project v2 client (urllib)
├── chrome_profile.py        # Chrome Profile detection + open + project URL builder
├── cache_manager.py         # Project cache management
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
