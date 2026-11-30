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
import urllib.request
import urllib.parse
import urllib.error
from typing import List, Dict, Optional


# Project v2 + 其 views 的字段集
#
# ⚠️ 三个坑（2026-12-01 用 GraphQL introspection 实测）：
#  ① User/Organization 上的 Project v2 字段叫 **projectsV2**；
#     `projects` 是**经典 Project**（type `Project`），字段名完全不同 ⇒ 用错会报
#     "Field 'title' doesn't exist on type 'Project'"。
#  ② ProjectV2View **没有 url 字段** ⇒ view 的地址只能自己拼 {project_url}/views/{number}。
#  ③ ProjectV2.owner 的类型是接口 ProjectV2Owner（可能是 User / Organization / Issue / PullRequest）
#     ⇒ `login` 必须走 inline fragment 才问得到。
PROJECT_FIELDS = """
                number
                title
                url
                shortDescription
                public
                owner {
                    __typename
                    ... on User { login }
                    ... on Organization { login }
                }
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

    def _projects_query(self, organizations: List[str]) -> str:
        """构造「用户自己的项目 + 各组织下的项目」的 GraphQL 查询"""
        parts = [f"viewer {{ login projectsV2(first: 100) {{ nodes {{ {PROJECT_FIELDS} }} }} }}"]
        for idx, org in enumerate(organizations):
            # alias 只用序号，避免 org 名里的非法字符
            parts.append(
                f"org{idx}: organization(login: {json.dumps(org)}) "
                f"{{ login projectsV2(first: 100) {{ nodes {{ {PROJECT_FIELDS} }} }} }}"
            )
        return "query { " + " ".join(parts) + " }"

    @staticmethod
    def _simplify_project(node: Dict) -> Dict:
        """把 GraphQL 的 project 节点压成缓存里的小结构"""
        owner = node.get("owner") or {}
        project_url = node.get("url") or ""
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
            "owner_login": owner.get("login") or "",
            "owner_type": owner.get("__typename") or "",
            "views": views,
        }

    def get_projects(self, organizations: List[str] = None) -> List[Dict]:
        """获取当前账号可见的 Project v2 列表（用户自己的 + 组织的）"""
        if organizations is None:
            organizations = [org.get("login", "") for org in self.get_user_orgs()]
        organizations = [o for o in organizations if o]

        data = self._graphql(self._projects_query(organizations))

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

        _collect(data.get("viewer"))
        for value in data.values():
            if isinstance(value, dict) and "projectsV2" in value:
                _collect(value)

        return projects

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
