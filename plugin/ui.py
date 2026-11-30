# -*- coding: utf-8 -*-
"""插件主逻辑（settings UI 入口用的那条路径）。

与根目录 main.py 的差别只在「账号/Token 从哪来」：
  - main.py      : Token 由 Flow Launcher 通过 rpc_settings 传进来（settings.json 里的 accounts_json）
  - plugin/ui.py : Token 从 settings.json 的 accounts + keyring_manager（base64）取
两边的项目语义完全一致（搜 Project v2 -> 列出 view -> 在对应 Chrome Profile 打开）。
"""
import webbrowser
import threading
import copy
import json
import re
from pathlib import Path
from typing import List

from plugin.settings import ICON_PATH
from github_client import GitHubClient
from cache_manager import CacheManager
from chrome_profile import ChromeProfileManager
from keyring_manager import KeyringManager
from plugin_common import ACTION_KEYWORD, strip_keyword

# --- i18n ---
_ui_translations: dict = {}
_ui_locale: str = "en"

def _load_ui_translations():
    global _ui_translations
    trans_dir = Path(__file__).parent / "translations"
    for f in trans_dir.glob("*.json"):
        with open(f, "r", encoding="utf-8") as fp:
            _ui_translations[f.stem] = json.load(fp)

def _t(key: str, locale: str = None) -> str:
    loc = locale or _ui_locale
    return _ui_translations.get(loc, {}).get(key, _ui_translations.get("en", {}).get(key, key))

def _detect_locale():
    settings_path = Path(__file__).parent.parent / "settings.json"
    if settings_path.exists():
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                lang = data.get("language", "en")
                if lang in ("en", "zh", "ja"):
                    return lang
        except:
            pass
    return "en"

_load_ui_translations()
_ui_locale = _detect_locale()


def _project_key(project: dict) -> str:
    """项目在缓存里的稳定标识：owner_login#number"""
    return f"{project.get('owner_login', '')}#{project.get('number')}"


_PROJECT_KEY_RE = re.compile(r'^[\w.\-]+#\d+$')


def _looks_like_project_key(text: str) -> bool:
    """判断一个查询串是不是「项目键」（owner#number）"""
    return bool(_PROJECT_KEY_RE.match((text or "").strip()))


class Main:
    """GitHub Projects Quick Access 插件主类"""

    def __init__(self):
        self.cache_manager = CacheManager()
        self.keyring_manager = KeyringManager()
        self.chrome_manager = ChromeProfileManager()
        self._settings = self._load_settings()

    def _load_settings(self):
        settings_path = Path(__file__).parent.parent / "settings.json"
        if settings_path.exists():
            with open(settings_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {"accounts": [], "cache_ttl_minutes": 30, "max_results": 20}

    @property
    def accounts(self):
        return self._settings.get("accounts", [])

    @property
    def cache_ttl_minutes(self):
        return self._settings.get("cache_ttl_minutes", 30)

    @property
    def max_results(self):
        return self._settings.get("max_results", 20)

    def query(self, query: str) -> List[dict]:
        # ⚠️ Flow Launcher 会把「触发词 + 输入」整串传进来 ⇒ 必须自己剥（见 plugin_common）
        q = strip_keyword(query)

        if not q:
            return [
                {"Title": _t("plugin_name"), "SubTitle": _t("search_placeholder"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} <keyword>", "SubTitle": _t("help_search"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} refresh", "SubTitle": _t("help_refresh"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} help", "SubTitle": _t("help_show"), "IcoPath": ICON_PATH},
            ]

        if q.lower() == "help":
            return [
                {"Title": f"{ACTION_KEYWORD} <keyword>", "SubTitle": _t("help_search"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} refresh", "SubTitle": _t("help_refresh"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} help", "SubTitle": _t("help_show"), "IcoPath": ICON_PATH},
            ]

        if q.lower() == "refresh":
            return self._refresh_all()

        # ⚠️ **展开下一层**：`ghp {owner}#{number}` ⇒ 列出该项目的各个 view
        if _looks_like_project_key(q):
            return self._expand_project(q)

        if not self.accounts:
            # 一个账号都没配 ⇒ 给设置指引（而不是空列表）
            return [{
                "Title": _t("no_accounts_hint"),
                "SubTitle": _t("no_accounts_hint_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        results = []
        keyword_lower = q.lower()

        for account in self.accounts:
            token = self.keyring_manager.get_token(account.get("token_ref", ""))
            if not token:
                results.append({
                    "Title": f"[{account.get('alias', 'unknown')}] {_t('token_unconfigured')}",
                    "SubTitle": _t("token_hint"),
                    "IcoPath": ICON_PATH,
                })
                continue

            cache = self.cache_manager.get_cache(account["id"], self.cache_ttl_minutes)
            if not cache:
                results.append({
                    "Title": f"[{account.get('alias', 'unknown')}] {_t('cache_empty')}",
                    "SubTitle": _t("cache_hint"),
                    "IcoPath": ICON_PATH,
                })
                continue

            for project in cache.get("projects", []):
                title = project.get("title", "")
                owner_login = project.get("owner_login", "")
                number = project.get("number")
                views = project.get("views", [])
                haystack = f"{title} {owner_login} {number}".lower()
                if keyword_lower not in haystack:
                    continue

                account_alias = account.get("alias", "unknown")
                chrome_profile_path = account.get("chrome_profile_path", "")
                visibility = _t("public_project") if project.get("public") else _t("private_project")
                results.append({
                    "Title": f"{title}",
                    "SubTitle": f"{visibility} | {owner_login} #{number} | {len(views)} {_t('views')} | {account_alias}",
                    "IcoPath": ICON_PATH,
                    # ⚠️ 用**内置**的 Flow.Launcher.ChangeQuery 展开下一层
                    #    （自定义 action 返回的行不会替换列表 ⇒ 表现为「回车没反应」）
                    "JsonRPCAction": {
                        "method": "Flow.Launcher.ChangeQuery",
                        "parameters": [f"{ACTION_KEYWORD} {_project_key(project)}", True],
                        "dontHideAfterAction": True
                    },
                })

        # ⚠️ 提示行（Token 未配置 / 缓存为空）**没有 JsonRPCAction** ⇒ 不能被去重逻辑吃掉
        seen = set()
        unique_results = []
        for r in results:
            action = r.get("JsonRPCAction") or {}
            params = action.get("parameters") or []
            key = params[1] if len(params) > 1 else ""
            if not key:
                unique_results.append(r)
                continue
            if key not in seen:
                seen.add(key)
                unique_results.append(r)

        if not unique_results:
            # 搜不到 ⇒ 给提示行（空列表在 Flow Launcher 里 =「插件没反应」）
            return [{
                "Title": _t("no_match"),
                "SubTitle": _t("no_match_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        return unique_results[:self.max_results]

    def _expand_project(self, project_key: str):
        """把某个项目展开成「项目主页 + 各个 view」的行（ChangeQuery 改写查询后重新进来）"""
        for account in self.accounts:
            cache = self.cache_manager.get_cache(account["id"], self.cache_ttl_minutes)
            if not cache:
                continue
            for project in cache.get("projects", []):
                if _project_key(project) != project_key:
                    continue
                account_alias = account.get("alias", "unknown")
                chrome_profile_path = account.get("chrome_profile_path", "")
                visibility = _t("public_project") if project.get("public") else _t("private_project")
                owner_login = project.get("owner_login", "")
                owner_type = project.get("owner_type", "")
                number = project.get("number")
                project_url = project.get("url") or self.chrome_manager.build_project_url(
                    owner_type, owner_login, number)

                rows = [{
                    "Title": f"{project.get('title', '')} {_t('project_home')}",
                    "SubTitle": f"{visibility} | {owner_login} #{number} | {account_alias}",
                    "IcoPath": ICON_PATH,
                    "JsonRPCAction": {
                        "method": "openUrl",
                        "parameters": [account["id"], project_url, chrome_profile_path, account_alias]
                    },
                }]

                for view in project.get("views", []):
                    view_url = view.get("url") or self.chrome_manager.build_project_url(
                        owner_type, owner_login, number, view.get("number"))
                    view_name = view.get("name") or f"view #{view.get('number')}"
                    rows.append({
                        "Title": f"{view_name}",
                        "SubTitle": f"{_t('view')} #{view.get('number')} | {view_url}",
                        "IcoPath": ICON_PATH,
                        "JsonRPCAction": {
                            "method": "openUrl",
                            "parameters": [account["id"], view_url, chrome_profile_path, account_alias]
                        },
                    })
                return rows

        return [{
            "Title": _t("no_match"),
            "SubTitle": _t("cache_hint"),
            "IcoPath": ICON_PATH,
        }]

    def _refresh_one(self, account):
        """拉取一个账号的项目并写缓存。返回 (项目数, 错误信息)。

        ⚠️ 不许再放后台线程：Flow Launcher **读到响应就杀进程** ⇒ 后台线程的写入
        永远来不及落盘（2026-12-01 实测）
        """
        token = self.keyring_manager.get_token(account.get("token_ref", ""))
        if not token:
            return 0, "token missing"
        try:
            client = GitHubClient(token)
            result = client.fetch_projects()
            projects = result["projects"]
            self.cache_manager.set_cache(account["id"], projects)
            errors = result.get("errors") or []
            if errors:
                detail = "; ".join(f"{owner}: {msg}" for owner, msg in errors)
                return len(projects), detail
            return len(projects), None
        except Exception as e:
            return 0, str(e)

    def _refresh_all(self):
        """刷新所有账号的缓存，并报真实结果（并发但返回前全部 join）"""
        accounts = self.accounts
        if not accounts:
            return [{
                "Title": _t("no_accounts_hint"),
                "SubTitle": _t("no_accounts_hint_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        results = [None] * len(accounts)

        def _worker(index, account):
            results[index] = self._refresh_one(account)

        threads = [threading.Thread(target=_worker, args=(i, a)) for i, a in enumerate(accounts)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        rows = []
        for account, outcome in zip(accounts, results):
            alias = account.get("alias", "unknown")
            count, error = outcome if outcome else (0, "unknown error")
            if count > 0:
                title = _t("refresh_done_count").format(n=count)
                subtitle = _t("refresh_done_subtitle")
                if error:
                    title = _t("refresh_partial").format(n=count)
                    subtitle = error
                rows.append({"Title": f"[{alias}] {title}", "SubTitle": subtitle, "IcoPath": ICON_PATH})
            elif error:
                rows.append({
                    "Title": f"[{alias}] {_t('refresh_failed')}",
                    "SubTitle": error,
                    "IcoPath": ICON_PATH,
                })
            else:
                rows.append({
                    "Title": f"[{alias}] {_t('refresh_empty')}",
                    "SubTitle": _t("refresh_empty_subtitle"),
                    "IcoPath": ICON_PATH,
                })
        return rows

    def openUrl(self, account_id: str, url: str, chrome_profile_path: str = "", alias: str = ""):
        """JSON-RPC action: 在对应 Chrome Profile 中打开 URL（不依赖请求里的 settings）"""
        account = next((a for a in self.accounts if a.get("id") == account_id), None)
        if account:
            profile_path = account.get("chrome_profile_path", "") or chrome_profile_path
            alias = account.get("alias", "") or alias
        else:
            profile_path = chrome_profile_path

        try:
            self.chrome_manager.open_url(profile_path, url)
            return
        except Exception:
            pass

        try:
            webbrowser.open(url)
        except Exception:
            pass

    def selectProject(self, account_id: str, project_key: str, chrome_profile_path: str = "", alias: str = ""):
        """JSON-RPC action: 选中项目后列出它的各个 view（不依赖请求里的 settings）"""
        account = next((a for a in self.accounts if a.get("id") == account_id), None)
        if account:
            chrome_profile_path = account.get("chrome_profile_path", "") or chrome_profile_path
            alias = account.get("alias", "") or alias

        # 动作读缓存：只要文件在就用（TTL 是搜索策略，不是「这行还能不能展开」的闸门）
        cache = self.cache_manager.get_cache(account_id, ttl_minutes=10 * 365 * 24 * 60)
        if not cache:
            return [{
                "Title": _t("cache_empty"),
                "SubTitle": _t("cache_hint"),
                "IcoPath": ICON_PATH,
            }]

        project = None
        for candidate in cache.get("projects", []):
            if _project_key(candidate) == project_key:
                project = candidate
                break
        if not project:
            return [{
                "Title": _t("no_match"),
                "SubTitle": _t("no_match_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        account_alias = alias or "unknown"
        visibility = _t("public_project") if project.get("public") else _t("private_project")
        owner_login = project.get("owner_login", "")
        owner_type = project.get("owner_type", "")
        number = project.get("number")

        project_url = project.get("url") or self.chrome_manager.build_project_url(owner_type, owner_login, number)

        rows = [{
            "Title": f"{project.get('title', '')} {_t('project_home')}",
            "SubTitle": f"{visibility} | {owner_login} #{number} | {account_alias}",
            "IcoPath": ICON_PATH,
            "JsonRPCAction": {
                "method": "openUrl",
                "parameters": [account_id, project_url, chrome_profile_path, account_alias]
            },
        }]

        for view in project.get("views", []):
            view_url = view.get("url") or self.chrome_manager.build_project_url(
                owner_type, owner_login, number, view.get("number"))
            view_name = view.get("name") or f"view #{view.get('number')}"
            rows.append({
                "Title": f"{view_name}",
                "SubTitle": f"{_t('view')} #{view.get('number')} | {view_url}",
                "IcoPath": ICON_PATH,
                "JsonRPCAction": {
                    "method": "openUrl",
                    "parameters": [account_id, view_url, chrome_profile_path, account_alias]
                },
            })

        return rows
