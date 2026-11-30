# -*- coding: utf-8 -*-
"""GitHub Projects (v2) 客户端。

项目（Project v2）没有 REST 接口，只能走 GraphQL：
  - REST  : GET /user      -> 当前登录用户 login
            GET /user/orgs -> 当前用户所属的组织
  - GraphQL: viewer { projects(first:N) }         -> 用户自己的项目
             organization(login:X) { projects }   -> 组织下的项目

Project v2 的 URL 形态：
  用户级： https://github.com/users/{login}/projects/{number}
  组织级： https://github.com/orgs/{org}/projects/{number}
  视图级： {project_url}/views/{view_number}

⚠️ GraphQL 侧读 Project v2 需要 token 带 ``read:project`` scope；
   缺 scope 时 GitHub 不报错，而是返回空列表（看起来像「没有项目」）。
"""
import json
import re
import urllib.request
import urllib.parse
import urllib.error
from typing import List, Dict, Optional


# Project v2 + 其 views 的字段集
#
# ⚠️ 四个坑（2026-12-01 用 GraphQL introspection + 真 token 逐条实测）：
#  ① User/Organization 上的 Project v2 字段叫 **projectsV2**；
#     `projects` 是**经典 Project**（type `Project`），字段名完全不同 ⇒ 用错会报
#     "Field 'title' doesn't exist on type 'Project'"。
#  ② ProjectV2View **没有 url 字段** ⇒ view 的地址只能自己拼 {project_url}/views/{number}。
#  ③ ProjectV2.owner 的类型是接口 ProjectV2Owner（可能是 User / Organization / Issue / PullRequest）。
#  ④ ⭐⭐ **`Organization.login` 这个字段硬性要求 `read:org` scope** ⇒ token 只有
#     `project`/`repo` 时，整条查询直接报错：
#     "The 'login' field requires one of the following scopes: ['read:org']"
#     ⇒ **一律不要查 Organization.login**；owner 的 login 从**项目 URL 反推**
#     （https://github.com/users/{login}/projects/{n} 或 /orgs/{org}/projects/{n}）
#     ⇒ 实测（真 token，scopes=project,repo,workflow）：去掉 login 后查询正常返回项目。
PROJECT_FIELDS = """
                number
                title
                url
                shortDescription
                public
                owner { __typename }
                views(first: 50) { nodes { number name } }
"""


class GitHubClient:
    BASE_URL = "https://api.github.com"
    GRAPHQL_URL = "https://api.github.com/graphql"

    def __init__(self, token: str):
        self.token = token

    # ---------- REST（只用于身份/组织这类 GraphQL 里不方便枚举的东西） ----------

    def _make_request(self, url: str, params: dict = None) -> dict:
        """发送 GET 请求并返回 JSON 数据"""
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        req = urllib.request.Request(url)
        req.add_header("Authorization", f"token {self.token}")
        req.add_header("Accept", "application/vnd.github.v3+json")

        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8") if e.fp else ""
            raise Exception(f"GitHub API error: {e.code} {error_body}")
        except Exception as e:
            raise Exception(f"Request failed: {str(e)}")

    def get_viewer_login(self) -> str:
        """当前 token 对应的用户 login"""
        data = self._make_request(f"{self.BASE_URL}/user")
        return data.get("login", "")

    def get_user_orgs(self) -> List[Dict]:
        """获取当前用户所属的组织列表"""
        orgs = []
        page = 1
        while True:
            data = self._make_request(
                f"{self.BASE_URL}/user/orgs",
                params={"per_page": 100, "page": page}
            )
            if not data:
                break
            orgs.extend(data)
            if len(data) < 100:
                break
            page += 1
        return orgs

    # ---------- GraphQL ----------

    def _graphql(self, query: str, variables: dict = None) -> dict:
        """发送 GraphQL 请求并返回 data 段"""
        payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
        req = urllib.request.Request(self.GRAPHQL_URL, data=payload, method="POST")
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("Content-Type", "application/json")

        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8") if e.fp else ""
            raise Exception(f"GitHub GraphQL error: {e.code} {error_body}")
        except Exception as e:
            raise Exception(f"Request failed: {str(e)}")

        errors = body.get("errors")
        if errors:
            messages = "; ".join(err.get("message", "") for err in errors)
            raise Exception(f"GitHub GraphQL error: {messages}")

        return body.get("data", {}) or {}

    def _viewer_query(self) -> str:
        """自己的项目。⚠️ 不查 login（Viewer.login 不需要 scope，但也不需要）"""
        return f"query {{ viewer {{ projectsV2(first: 100) {{ nodes {{ {PROJECT_FIELDS} }} }} }} }}"

    def _org_query(self, org: str) -> str:
        """某个组织下的项目。

        ⚠️ **不能带 `login`**：`Organization.login` 硬性要求 `read:org` scope ⇒
        token 只有 project/repo 时整条查询报错（2026-12-01 真 token 实测）。
        """
        return (
            f"query {{ organization(login: {json.dumps(org)}) "
            f"{{ projectsV2(first: 100) {{ nodes {{ {PROJECT_FIELDS} }} }} }} }}"
        )

    @staticmethod
    def _owner_from_url(url: str, owner_typename: str = "") -> tuple:
        """从项目 URL 反推 owner（避免查 Organization.login）。

        https://github.com/users/{login}/projects/{n}   -> (login, "User")
        https://github.com/orgs/{org}/projects/{n}       -> (org, "Organization")
        """
        match = re.search(r"github\.com/(users|orgs)/([^/]+)/projects/", url or "")
        if match:
            kind, login = match.group(1), match.group(2)
            return login, ("User" if kind == "users" else "Organization")
        return "", owner_typename or ""

    @staticmethod
    def _simplify_project(node: Dict) -> Dict:
        """把 GraphQL 的 project 节点压成缓存里的小结构"""
        owner = node.get("owner") or {}
        project_url = node.get("url") or ""
        owner_login, owner_type = GitHubClient._owner_from_url(project_url, owner.get("__typename") or "")
        views = []
        for view in ((node.get("views") or {}).get("nodes") or []):
            # ProjectV2View 没有 url 字段 ⇒ 按 {project_url}/views/{number} 拼
            view_number = view.get("number")
            views.append({
                "number": view_number,
                "name": view.get("name") or "",
                "url": f"{project_url}/views/{view_number}" if project_url and view_number is not None else "",
            })
        return {
            "number": node.get("number"),
            "title": node.get("title") or "",
            "url": project_url,
            "short_description": node.get("shortDescription") or "",
            "public": bool(node.get("public")),
            "owner_login": owner_login,
            "owner_type": owner_type,
            "views": views,
        }

    def fetch_projects(self, organizations: List[str] = None) -> Dict:
        """拉取可见的 Project v2 列表。

        返回 {"projects": [...], "errors": [(owner, message), ...]}。

        ⚠️ **每个 owner 一次独立查询** ⇒ 某个 owner 缺 scope / 无权限时，
        **不影响**其它 owner 的结果（合并成一条查询时，一处 scope 错 ⇒ 全部阵亡）。
        """
        errors = []

        if organizations is None:
            try:
                organizations = [org.get("login", "") for org in self.get_user_orgs()]
            except Exception as e:
                errors.append(("organizations", str(e)))
                organizations = []
        organizations = [o for o in organizations if o]

        projects = []
        seen = set()

        def _collect(container):
            for node in ((container or {}).get("projectsV2") or {}).get("nodes") or []:
                simplified = self._simplify_project(node)
                key = (simplified["owner_login"], simplified["number"])
                if key in seen:
                    continue
                seen.add(key)
                projects.append(simplified)

        try:
            data = self._graphql(self._viewer_query())
            _collect(data.get("viewer"))
        except Exception as e:
            errors.append(("viewer", str(e)))

        for org in organizations:
            try:
                data = self._graphql(self._org_query(org))
                _collect(data.get("organization"))
            except Exception as e:
                errors.append((org, str(e)))

        return {"projects": projects, "errors": errors}

    def get_projects(self, organizations: List[str] = None) -> List[Dict]:
        """获取当前账号可见的 Project v2 列表（用户自己的 + 组织的）"""
        return self.fetch_projects(organizations)["projects"]

    def get_all_projects_for_account(self, organizations: List[str] = None) -> List[Dict]:
        """别名：语义与老插件的 get_all_repos_for_account 对齐"""
        return self.get_projects(organizations)

    def validate_token(self) -> bool:
        """验证 Token 是否有效"""
        try:
            self._make_request(f"{self.BASE_URL}/user")
            return True
        except Exception:
            return False

    def get_token_scopes(self) -> str:
        """读 token 的 scope 列表（读 Project v2 需要 read:project）"""
        try:
            req = urllib.request.Request(f"{self.BASE_URL}/user")
            req.add_header("Authorization", f"token {self.token}")
            req.add_header("Accept", "application/vnd.github.v3+json")
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.headers.get("X-OAuth-Scopes", "") or ""
        except Exception:
            return ""

    def has_project_scope(self) -> bool:
        """探测 token 是否带 read:project scope。

        ⚠️ 缺 scope 时 GraphQL 返回空列表而不是报错 ⇒ 只能靠 /user 的 X-OAuth-Scopes 头判断。
        """
        scopes = self.get_token_scopes()
        parts = [s.strip() for s in scopes.split(",") if s.strip()]
        return "read:project" in parts or "project" in parts
