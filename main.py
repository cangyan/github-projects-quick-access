# -*- coding: utf-8 -*-
"""Flow Launcher 插件：GitHub Projects Quick Access（触发词 ghp）

多 GitHub 账号 + Chrome Profile 隔离，快速搜索并打开 GitHub Projects (v2) 地址。
"""
import os
import json
import re
import webbrowser
import threading
import hashlib
from pathlib import Path
import sys
import logging

# ⚠️ **日志脱敏**：Flow Launcher 把整个请求（settings 里含**明文 token**）经 argv 传进来
#    ⇒ 直接把请求写进日志 ⇒ token 落盘泄露（2026-12-01 实测踩到）
_TOKEN_RE = re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})')

def _redact(text: str) -> str:
    """把 token 换成占位符"""
    return _TOKEN_RE.sub('***REDACTED***', text or '')


def _compact_error(message: str) -> str:
    """把 GitHub 的长错误压成一句人话（UI 的 SubTitle 只有一行）"""
    msg = (message or "").strip()
    if "read:org" in msg:
        return "token 缺 read:org scope ⇒ 读不到组织下的项目（个人项目不受影响）"
    if len(msg) > 180:
        msg = msg[:180] + "…"
    return msg

# 配置日志到文件
def _build_log_handler():
    """构造日志文件句柄。

    ⚠️ 目录不存在 / 无写权限 ⇒ ``logging.FileHandler`` 直接抛异常 ⇒
    插件在 **import 期**就死 ⇒ Flow Launcher 里表现为「完全没反应、列表空白」⇒ 必须兜底。
    """
    appdata = os.environ.get('APPDATA', '')
    if not appdata:
        return logging.NullHandler()
    try:
        log_dir = Path(appdata) / "FlowLauncher" / "Logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        return logging.FileHandler(log_dir / "github-projects-quick-access.log", encoding="utf-8")
    except Exception:
        return logging.NullHandler()

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(message)s',
    handlers=[_build_log_handler()]
)
logger = logging.getLogger(__name__)

# 设置 stdout 为 UTF-8
if sys.stdout is None:
    pass
else:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 插件根目录
plugin_root = Path(__file__).parent.resolve()

def _get_settings_path():
    """获取 settings.json 路径，兼容 Flow Launcher 的插件配置目录"""
    # 尝试 Flow Launcher 全局插件配置目录
    appdata = os.environ.get('APPDATA', '')
    if appdata:
        # C:\Users\<user>\AppData\Roaming\FlowLauncher\Settings\Plugins\GitHub Projects Quick Access
        settings_path = Path(appdata) / "FlowLauncher" / "Settings" / "Plugins" / "GitHub Projects Quick Access" / "settings.json"
        if settings_path.exists():
            return settings_path
    # 回退到插件目录
    return plugin_root / "settings.json"

from github_client import GitHubClient
from cache_manager import CacheManager
from chrome_profile import ChromeProfileManager
from plugin_common import ACTION_KEYWORD, strip_keyword

ICON_PATH = "assets/favicon.ico"

# --- i18n ---
_translations: dict = {}
_current_locale: str = "en"

def _load_translations():
    global _translations
    trans_dir = Path(__file__).parent / "plugin" / "translations"
    for f in trans_dir.glob("*.json"):
        with open(f, "r", encoding="utf-8") as fp:
            _translations[f.stem] = json.load(fp)

def t(key: str, locale: str = None) -> str:
    loc = locale or _current_locale
    return _translations.get(loc, {}).get(key, _translations.get("en", {}).get(key, key))

def _set_locale(locale: str):
    global _current_locale
    _current_locale = locale

# Load translations on module init
_load_translations()


def _project_key(project: dict) -> str:
    """项目在缓存里的稳定标识：owner_login#number"""
    return f"{project.get('owner_login', '')}#{project.get('number')}"


_PROJECT_KEY_RE = re.compile(r'^[\w.\-]+#\d+$')


def _looks_like_project_key(text: str) -> bool:
    """判断一个查询串是不是「项目键」（owner#number），用来区分「展开」与「搜索」"""
    return bool(_PROJECT_KEY_RE.match((text or "").strip()))


class Main:
    """GitHub Projects Quick Access 插件主类"""

    def __init__(self, rpc_settings=None):
        self.cache_manager = CacheManager()
        self.chrome_manager = ChromeProfileManager()
        self._settings = self._load_settings(rpc_settings)
        _set_locale(self._settings.get("language", "en"))

    def _load_settings(self, rpc_settings=None):
        # 优先使用 Flow Launcher 传递的 settings
        if rpc_settings:
            settings = dict(rpc_settings)
            settings["cache_ttl_minutes"] = int(settings.get("cache_ttl_minutes") or 30)
            settings["max_results"] = int(settings.get("max_results") or 20)
            settings.setdefault("language", "en")
            return settings
        # 回退到文件
        settings_path = _get_settings_path()
        if settings_path.exists():
            try:
                with open(settings_path, "r", encoding="utf-8") as f:
                    settings = json.load(f)
                    settings["cache_ttl_minutes"] = int(settings.get("cache_ttl_minutes") or 30)
                    settings["max_results"] = int(settings.get("max_results") or 20)
                    return settings
            except Exception:
                pass
        return {"cache_ttl_minutes": 30, "max_results": 20, "accounts_json": "[]", "language": "en"}

    @property
    def settings(self):
        return self._settings

    def _get_accounts(self):
        """从 accounts_json 解析账号列表"""
        accounts_json = self.settings.get("accounts_json", "[]")
        try:
            accounts = json.loads(accounts_json)
        except json.JSONDecodeError:
            return []

        # 确保每个账号有稳定的 id（基于 token 生成）
        for acc in accounts:
            if "id" not in acc:
                token = acc.get("token", "")
                acc["id"] = hashlib.md5(token.encode()).hexdigest()[:8]

        return accounts

    def query(self, param: str):
        # ⚠️ Flow Launcher 会把「触发词 + 输入」整串传进来 ⇒ 必须自己剥（见 plugin_common）
        q = strip_keyword(param)

        if not q:
            return [
                {"Title": t("plugin_name"), "SubTitle": t("search_placeholder"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} <keyword>", "SubTitle": t("help_search"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} refresh", "SubTitle": t("help_refresh"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} help", "SubTitle": t("help_show"), "IcoPath": ICON_PATH},
            ]

        if q.lower() == "help":
            return [
                {"Title": f"{ACTION_KEYWORD} <keyword>", "SubTitle": t("help_search"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} refresh", "SubTitle": t("help_refresh"), "IcoPath": ICON_PATH},
                {"Title": f"{ACTION_KEYWORD} help", "SubTitle": t("help_show"), "IcoPath": ICON_PATH},
            ]

        if q.lower() == "refresh":
            return self._refresh_all()

        # ⚠️ **展开下一层**：`ghp {owner}#{number}` ⇒ 列出该项目的各个 view
        #    （这是 Flow.Launcher.ChangeQuery 改写查询后重新进来的一条路径）
        if _looks_like_project_key(q):
            return self._expand_project(q)

        accounts = self._get_accounts()
        if not accounts:
            # 一个账号都没配 ⇒ 给设置指引（而不是空列表）
            return [{
                "Title": t("no_accounts_hint"),
                "SubTitle": t("no_accounts_hint_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        results = []
        keyword_lower = q.lower()

        for account in accounts:
            token = account.get("token", "")
            if not token:
                results.append({
                    "Title": f"[{account.get('alias', 'unknown')}] {t('token_unconfigured')}",
                    "SubTitle": t("token_hint"),
                    "IcoPath": ICON_PATH,
                })
                continue

            cache = self.cache_manager.get_cache(account["id"], self.settings.get("cache_ttl_minutes", 30))
            if not cache:
                results.append({
                    "Title": f"[{account.get('alias', 'unknown')}] {t('cache_empty')}",
                    "SubTitle": t("cache_hint"),
                    "IcoPath": ICON_PATH,
                })
                continue

            for project in cache.get("projects", []):
                title = project.get("title", "")
                owner_login = project.get("owner_login", "")
                number = project.get("number")
                views = project.get("views", [])
                # 标题 / owner / 项目号 任一命中即算匹配
                haystack = f"{title} {owner_login} {number}".lower()
                if keyword_lower not in haystack:
                    continue

                account_alias = account.get("alias", "unknown")
                chrome_profile_path = account.get("chrome_profile_path", "")
                visibility = t("public_project") if project.get("public") else t("private_project")
                results.append({
                    "Title": f"{title}",
                    "SubTitle": f"{visibility} | {owner_login} #{number} | {len(views)} {t('views')} | {account_alias}",
                    "IcoPath": ICON_PATH,
                    # ⚠️ 用**内置**的 Flow.Launcher.ChangeQuery 展开下一层
                    #    （2026-12-01 实测：自定义方法 selectProject **确实被调用了**，
                    #     但它返回的行**不会替换列表** ⇒ 表现为「回车没反应、列表不变」）
                    #    兄弟插件 github-quick-access 用的就是这个机制（已验证可用）
                    "JsonRPCAction": {
                        "method": "Flow.Launcher.ChangeQuery",
                        "parameters": [f"{ACTION_KEYWORD} {_project_key(project)}", True],
                        "dontHideAfterAction": True
                    },
                })

        # 按项目去重（同一项目在多个账号下可见时保留第一条）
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
                "Title": t("no_match"),
                "SubTitle": t("no_match_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        return unique_results[:self.settings.get("max_results", 20)]

    def _expand_project(self, project_key: str):
        """把某个项目展开成「项目主页 + 各个 view」的行。

        这是 `Flow.Launcher.ChangeQuery` 把查询改成 `ghp {owner}#{number}` 之后
        重新进来的一条路径 ⇒ **必须走 query()**（自定义 action 返回的行不会替换列表）。
        """
        accounts = self._get_accounts()
        if not accounts:
            return [{
                "Title": t("no_accounts_hint"),
                "SubTitle": t("no_accounts_hint_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        for account in accounts:
            cache = self.cache_manager.get_cache(account["id"], self.settings.get("cache_ttl_minutes", 30))
            if not cache:
                continue
            for project in cache.get("projects", []):
                if _project_key(project) != project_key:
                    continue
                account_alias = account.get("alias", "unknown")
                chrome_profile_path = account.get("chrome_profile_path", "")
                visibility = t("public_project") if project.get("public") else t("private_project")
                owner_login = project.get("owner_login", "")
                owner_type = project.get("owner_type", "")
                number = project.get("number")
                project_url = project.get("url") or self.chrome_manager.build_project_url(
                    owner_type, owner_login, number)

                rows = [{
                    "Title": f"{project.get('title', '')} {t('project_home')}",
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
                        "SubTitle": f"{t('view')} #{view.get('number')} | {view_url}",
                        "IcoPath": ICON_PATH,
                        "JsonRPCAction": {
                            "method": "openUrl",
                            "parameters": [account["id"], view_url, chrome_profile_path, account_alias]
                        },
                    })
                return rows

        return [{
            "Title": t("no_match"),
            "SubTitle": t("cache_hint"),
            "IcoPath": ICON_PATH,
        }]

    def _refresh_one(self, account):
        """拉取一个账号的项目并写缓存。返回 (项目数, 错误信息)。

        ⚠️ 不许再放后台线程：Flow Launcher **读到响应就杀进程** ⇒ 后台线程的写入
        永远来不及落盘（2026-12-01 实测：响应 0.05s 返回 ⇒ 缓存始终为空 ⇒ 一直「缓存为空」）

        ⚠️ 错误信息要**如实上报**：部分 owner 失败（例如 token 缺 read:org ⇒
        组织下的项目读不到）时，**个人项目照样要落盘**，并把失败原因报出来。
        """
        token = account.get("token", "")
        if not token:
            return 0, "token missing"
        try:
            client = GitHubClient(token)
            result = client.fetch_projects()
            projects = result["projects"]
            self.cache_manager.set_cache(account["id"], projects)
            errors = result.get("errors") or []
            if errors:
                detail = "; ".join(f"{owner}: {_compact_error(msg)}" for owner, msg in errors)
                return len(projects), detail
            return len(projects), None
        except Exception as e:
            return 0, _compact_error(str(e))

    def _refresh_all(self):
        """刷新所有账号的缓存，并**报真实结果**。

        用线程并发多个账号以省时间，但**返回前全部 join** ⇒ 既快又保证已落盘。
        """
        accounts = self._get_accounts()
        if not accounts:
            return [{
                "Title": t("no_accounts_hint"),
                "SubTitle": t("no_accounts_hint_subtitle"),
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
                title = t("refresh_done_count").format(n=count)
                subtitle = t("refresh_done_subtitle")
                if error:
                    title = t("refresh_partial").format(n=count)
                    subtitle = error
                rows.append({"Title": f"[{alias}] {title}", "SubTitle": subtitle, "IcoPath": ICON_PATH})
            elif error:
                rows.append({
                    "Title": f"[{alias}] {t('refresh_failed')}",
                    "SubTitle": error,
                    "IcoPath": ICON_PATH,
                })
            else:
                rows.append({
                    "Title": f"[{alias}] {t('refresh_empty')}",
                    "SubTitle": t("refresh_empty_subtitle"),
                    "IcoPath": ICON_PATH,
                })
        return rows

    def openUrl(self, account_id: str, url: str, chrome_profile_path: str = "", alias: str = ""):
        """JSON-RPC action: 在对应 Chrome Profile 中打开 URL。

        ⚠️ **不许因为「找不到账号」就静默返回**（那在 UI 上表现为「回车没反应」）。
        ⇒ 账号信息（Chrome Profile 路径）**由 action 参数自带**，不依赖请求里的 settings
        ⇒ 找不到账号时**照样用参数里的路径打开**，再不行退到默认浏览器
        """
        account = next((a for a in self._get_accounts() if a.get("id") == account_id), None)
        if account:
            profile_path = account.get("chrome_profile_path", "") or chrome_profile_path
            alias = account.get("alias", "") or alias
        else:
            profile_path = chrome_profile_path
            logger.warning("openUrl: account not found in settings, using action params "
                           f"(account_id={account_id}, profile={profile_path!r})")

        logger.info(f"openUrl: url={url} account_id={account_id} alias={alias} profile={profile_path!r}")

        try:
            self.chrome_manager.open_url(profile_path, url)
            return
        except Exception as e:
            logger.warning(f"openUrl: chrome open failed ({e}); falling back to default browser")

        try:
            webbrowser.open(url)
        except Exception as e:
            logger.error(f"openUrl: default browser fallback also failed: {e}")

    def selectProject(self, account_id: str, project_key: str, chrome_profile_path: str = "", alias: str = ""):
        """JSON-RPC action: 选中项目后列出它的各个 view。

        ⚠️ **不许因为「找不到账号」就返回空列表** ⇒ 空列表在 UI 上 =「回车没反应」。
        ⇒ 项目信息在**磁盘缓存**里（按 account_id 命名）⇒ 不需要 settings 也能查到
        ⇒ 动作里的缓存读取**不受 TTL 限制**（TTL 是搜索策略，不是「这行还能不能展开」的闸门）
        """
        account = next((a for a in self._get_accounts() if a.get("id") == account_id), None)
        if account:
            chrome_profile_path = account.get("chrome_profile_path", "") or chrome_profile_path
            alias = account.get("alias", "") or alias

        # 动作读缓存：只要文件在就用（TTL 对动作不适用）
        cache = self.cache_manager.get_cache(account_id, ttl_minutes=10 * 365 * 24 * 60)
        if not cache:
            logger.warning(f"selectProject: no cache for account_id={account_id}")
            return [{
                "Title": t("cache_empty"),
                "SubTitle": t("cache_hint"),
                "IcoPath": ICON_PATH,
            }]

        project = None
        for candidate in cache.get("projects", []):
            if _project_key(candidate) == project_key:
                project = candidate
                break
        if not project:
            logger.warning(f"selectProject: project {project_key!r} not found in cache")
            return [{
                "Title": t("no_match"),
                "SubTitle": t("no_match_subtitle"),
                "IcoPath": ICON_PATH,
            }]

        account_alias = alias or "unknown"
        visibility = t("public_project") if project.get("public") else t("private_project")
        owner_login = project.get("owner_login", "")
        owner_type = project.get("owner_type", "")
        number = project.get("number")

        project_url = project.get("url") or self.chrome_manager.build_project_url(owner_type, owner_login, number)

        rows = [{
            "Title": f"{project.get('title', '')} {t('project_home')}",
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
                "SubTitle": f"{t('view')} #{view.get('number')} | {view_url}",
                "IcoPath": ICON_PATH,
                "JsonRPCAction": {
                    "method": "openUrl",
                    "parameters": [account_id, view_url, chrome_profile_path, account_alias]
                },
            })

        return rows


def json_rpc_response(results: list, request_id=None) -> str:
    """生成 JSON-RPC 响应"""
    response = {"result": results}
    if request_id is not None:
        response["id"] = request_id
    return json.dumps(response, ensure_ascii=False)


def json_rpc_error(error_message: str, request_id=None) -> str:
    """生成 JSON-RPC 错误响应"""
    response = {"error": {"code": -32603, "message": error_message}}
    if request_id is not None:
        response["id"] = request_id
    return json.dumps(response, ensure_ascii=False)


def main():
    """插件入口 - 从 stdin 读取 JSON-RPC 请求，输出到 stdout"""
    try:
        # 从 stdin 读取请求
        request = sys.stdin.read() if sys.stdin else ""
        safe_request = _redact(request)
        logger.debug(f"stdin request: '{safe_request[:200]}...' " if len(request) > 200 else f"stdin request: '{safe_request}'")
        request_id = None  # 初始化 request_id
        if not request:
            # 尝试从命令行参数读取
            if len(sys.argv) > 1:
                request = sys.argv[1]
                logger.debug(f"Using argv[1]: '{_redact(request)}'")
            else:
                logger.debug("No input, returning empty")
                print(json_rpc_response([]))
                return

        # 解析请求
        try:
            req_data = json.loads(request)
            logger.debug(f"Parsed JSON, keys: {list(req_data.keys())}")
        except json.JSONDecodeError as e:
            logger.error(f"JSON decode error: {e}")
            print(json_rpc_error("Invalid JSON"))
            return

        # Flow Launcher JSON-RPC 格式: {"method":"query","parameters":[search_term],"settings":{...},"id":0}
        method = req_data.get("method", "")
        params = req_data.get("parameters", [])
        request_id = req_data.get("id")
        rpc_settings = req_data.get("settings", {}) or {}
        logger.debug(f"Method: {method}, params: {params}, id: {request_id}")
        logger.debug(f"RPC settings keys: {list(rpc_settings.keys()) if isinstance(rpc_settings, dict) else type(rpc_settings)}")

        if method == "query" and len(params) >= 1:
            # 查询请求，搜索参数在 parameters[0]
            param = params[0] if params[0] else ""
            logger.debug(f"Query search param: '{param}'")
            plugin = Main(rpc_settings=rpc_settings)
            results = plugin.query(param)
            logger.debug(f"Query returning {len(results)} results")
            response = json_rpc_response(results, request_id)
            logger.info(f"Query response: {response[:500]}...")
            print(response)
        elif method == "openUrl" and len(params) >= 2:
            # 打开 URL action（参数自带 Chrome Profile 路径 ⇒ 不依赖 settings）
            logger.info(f"ACTION openUrl: params={params}")
            plugin = Main(rpc_settings=rpc_settings)
            plugin.openUrl(params[0], params[1],
                           params[2] if len(params) > 2 else "",
                           params[3] if len(params) > 3 else "")
            print(json_rpc_response([{"type": "ok"}], request_id))
        elif method == "selectProject" and len(params) >= 2:
            # 选中项目 -> 列出各个 view
            logger.info(f"ACTION selectProject: params={params}")
            plugin = Main(rpc_settings=rpc_settings)
            results = plugin.selectProject(params[0], params[1],
                                           params[2] if len(params) > 2 else "",
                                           params[3] if len(params) > 3 else "")
            logger.debug(f"selectProject returning {len(results)} results")
            response = json_rpc_response(results, request_id)
            logger.info(f"selectProject response: {response[:500]}...")
            print(response)
        else:
            # ⚠️ 未知方法**不许静默** ⇒ 记日志（下次排查有证据）+ 回一行可见提示
            logger.warning(f"UNHANDLED method={method!r} params={params} "
                           f"settings_keys={list(rpc_settings.keys()) if isinstance(rpc_settings, dict) else '?'}")
            print(json_rpc_response([{
                "Title": t("unhandled_action"),
                "SubTitle": f"method={method}",
                "IcoPath": ICON_PATH,
            }], request_id))

    except Exception as e:
        logger.error(f"Exception: {e}", exc_info=True)
        print(json_rpc_error(str(e), request_id))


if __name__ == "__main__":
    main()
