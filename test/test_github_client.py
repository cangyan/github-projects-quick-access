# -*- coding: utf-8 -*-
import json
from github_client import GitHubClient, PROJECT_FIELDS

def test_github_client_init():
    client = GitHubClient("fake_token")
    assert client.token == "fake_token"
    assert client.BASE_URL == "https://api.github.com"
    assert client.GRAPHQL_URL == "https://api.github.com/graphql"

def test_projects_query_contains_viewer_and_orgs():
    client = GitHubClient("fake_token")
    viewer_query = client._viewer_query()
    org_query = client._org_query("juhehz")

    assert "viewer {" in viewer_query
    assert "organization(login: \"juhehz\")" in org_query
    # ⚠️ Project v2 的连接名是 projectsV2；`projects` 是经典 Project ⇒ 用错会在服务端报
    #    "Field 'title' doesn't exist on type 'Project'"
    assert "projectsV2(first: 100)" in viewer_query
    assert "projectsV2(first: 100)" in org_query
    assert "projects(first: 100)" not in viewer_query
    # project 字段里必须带 views，否则拿不到 /views/{n} 这种地址
    assert "views(first: 50)" in viewer_query
    assert "number" in viewer_query

def test_projects_query_owner_has_no_inline_fragment():
    """⚠️ owner 的 login **不能**用 inline fragment 取：`Organization.login` 要 read:org scope。

    实测：owner 是 User 时恰好不报错（分支没命中就不查），
    但 owner 是 Organization 的项目会炸 ⇒ 属于**潜伏**错误 ⇒ 一律用 URL 反推。
    """
    client = GitHubClient("fake_token")
    assert "... on Organization { login }" not in PROJECT_FIELDS
    assert "... on User { login }" not in PROJECT_FIELDS

def test_simplify_project_maps_fields():
    node = {
        "number": 4,
        "title": "聚合汇众",
        "url": "https://github.com/orgs/juhehz/projects/1",
        "shortDescription": "live 板",
        "public": False,
        "owner": {"__typename": "Organization", "login": "juhehz"},
        # ⚠️ ProjectV2View 没有 url 字段 ⇒ 地址由 {project_url}/views/{number} 拼出来
        "views": {"nodes": [
            {"number": 2, "name": "Kanban"}
        ]},
    }
    simplified = GitHubClient._simplify_project(node)
    assert simplified["number"] == 4
    assert simplified["title"] == "聚合汇众"
    assert simplified["owner_login"] == "juhehz"
    assert simplified["owner_type"] == "Organization"
    assert simplified["public"] is False
    assert len(simplified["views"]) == 1
    assert simplified["views"][0]["number"] == 2
    assert simplified["views"][0]["url"] == "https://github.com/orgs/juhehz/projects/1/views/2"

def test_simplify_project_handles_missing_views():
    simplified = GitHubClient._simplify_project({"number": 1, "title": "x"})
    assert simplified["views"] == []
    assert simplified["owner_login"] == ""

def test_get_projects_collects_viewer_and_orgs(monkeypatch):
    client = GitHubClient("fake_token")

    def fake_graphql(query, variables=None):
        if "organization(" in query:
            return {"organization": {"projectsV2": {"nodes": [
                {"number": 1, "title": "聚合汇众", "url": "https://github.com/orgs/juhehz/projects/1",
                 "owner": {"__typename": "Organization"}, "views": {"nodes": []}}
            ]}}}
        return {"viewer": {"projectsV2": {"nodes": [
            {"number": 4, "title": "yuanshu", "url": "https://github.com/users/cangyan/projects/4",
             "owner": {"__typename": "User"}, "views": {"nodes": []}}
        ]}}}

    monkeypatch.setattr(client, "_graphql", fake_graphql)
    projects = client.get_projects(["juhehz"])
    assert len(projects) == 2
    owners = sorted(p["owner_login"] for p in projects)
    assert owners == ["cangyan", "juhehz"]

def test_get_projects_dedups_same_project(monkeypatch):
    client = GitHubClient("fake_token")
    node = {"number": 4, "title": "yuanshu", "url": "https://github.com/users/cangyan/projects/4",
            "owner": {"__typename": "User"}, "views": {"nodes": []}}

    def fake_graphql(query, variables=None):
        return {"viewer": {"projectsV2": {"nodes": [node]}},
                "organization": {"projectsV2": {"nodes": [node]}}}

    monkeypatch.setattr(client, "_graphql", fake_graphql)
    projects = client.get_projects(["juhehz"])
    assert len(projects) == 1

def test_has_project_scope_reads_scopes():
    client = GitHubClient("fake_token")
    client.get_token_scopes = lambda: "gist, read:org, read:project, repo"
    assert client.has_project_scope() is True

def test_has_project_scope_false_without_read_project():
    client = GitHubClient("fake_token")
    client.get_token_scopes = lambda: "gist, read:org, repo"
    assert client.has_project_scope() is False

def test_validate_token_method_exists():
    client = GitHubClient("fake_token")
    assert hasattr(client, "validate_token")
    assert callable(client.validate_token)


# ---------- v0.1.3：Organization.login 要 read:org scope ⇒ 一律不查 ----------

def test_org_query_must_not_select_login():
    """⚠️ `Organization.login` 硬性要求 read:org scope ⇒ 查了整条查询就报错。

    实测（真 token，scopes=project,repo,workflow）：
      organization(login:"x") { login projectsV2 }  -> ERR「'login' field requires read:org」
      organization(login:"x") { projectsV2 }       -> OK
    """
    client = GitHubClient("fake_token")
    query = client._org_query("juhehz")
    assert "login projectsV2" not in query
    assert "{ projectsV2" in query


def test_viewer_query_has_no_login():
    client = GitHubClient("fake_token")
    assert "login" not in client._viewer_query()


def test_project_fields_owner_has_no_login():
    client = GitHubClient("fake_token")
    assert "login" not in PROJECT_FIELDS


def test_owner_derived_from_project_url():
    """owner 的 login 从 URL 反推（users/ vs orgs/）"""
    login, kind = GitHubClient._owner_from_url("https://github.com/users/cangyan/projects/4")
    assert (login, kind) == ("cangyan", "User")
    login, kind = GitHubClient._owner_from_url("https://github.com/orgs/juhehz/projects/1")
    assert (login, kind) == ("juhehz", "Organization")
    login, kind = GitHubClient._owner_from_url("", "User")
    assert (login, kind) == ("", "User")


def test_simplify_project_uses_url_for_owner():
    node = {
        "number": 4, "title": "yuanshu",
        "url": "https://github.com/users/cangyan/projects/4",
        "owner": {"__typename": "User"},
        "views": {"nodes": [{"number": 2, "name": "Status board"}]},
    }
    simplified = GitHubClient._simplify_project(node)
    assert simplified["owner_login"] == "cangyan"
    assert simplified["owner_type"] == "User"
    assert simplified["views"][0]["url"] == "https://github.com/users/cangyan/projects/4/views/2"


def test_one_owner_failure_does_not_kill_others(monkeypatch):
    """⚠️ 合并成一条查询时，一处 scope 错 ⇒ 全部阵亡 ⇒ 必须每个 owner 独立查询。"""
    client = GitHubClient("fake_token")
    seen_queries = []

    def fake_graphql(query, variables=None):
        seen_queries.append(query)
        if "organization(" in query:
            raise Exception("The 'login' field requires one of the following scopes: ['read:org']")
        return {"viewer": {"projectsV2": {"nodes": [
            {"number": 4, "title": "yuanshu", "url": "https://github.com/users/cangyan/projects/4",
             "owner": {"__typename": "User"}, "views": {"nodes": []}}
        ]}}}

    monkeypatch.setattr(client, "_graphql", fake_graphql)
    result = client.fetch_projects(["juhehz"])

    assert len(result["projects"]) == 1, "组织失败不能连累个人项目"
    assert len(result["errors"]) == 1
    assert result["errors"][0][0] == "juhehz"
    assert len(seen_queries) == 2, "每个 owner 一次独立查询"
