# -*- coding: utf-8 -*-
import json
from github_client import GitHubClient

def test_github_client_init():
    client = GitHubClient("fake_token")
    assert client.token == "fake_token"
    assert client.BASE_URL == "https://api.github.com"
    assert client.GRAPHQL_URL == "https://api.github.com/graphql"

def test_projects_query_contains_viewer_and_orgs():
    client = GitHubClient("fake_token")
    query = client._projects_query(["juhehz", "acme"])
    assert "viewer {" in query
    assert "organization(login: \"juhehz\")" in query
    assert "organization(login: \"acme\")" in query
    # alias 必须带序号，避免 org 名里的非法字符
    assert "org0: organization" in query
    assert "org1: organization" in query
    # ⚠️ Project v2 的连接名是 projectsV2；`projects` 是经典 Project ⇒ 用错会在服务端报
    #    "Field 'title' doesn't exist on type 'Project'"
    assert "projectsV2(first: 100)" in query
    assert "projects(first: 100)" not in query
    # project 字段里必须带 views，否则拿不到 /views/{n} 这种地址
    assert "views(first: 50)" in query
    assert "number" in query

def test_projects_query_owner_uses_inline_fragment():
    """ProjectV2.owner 是接口 ProjectV2Owner ⇒ login 必须走 inline fragment"""
    client = GitHubClient("fake_token")
    query = client._projects_query([])
    assert "... on User { login }" in query
    assert "... on Organization { login }" in query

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
        return {
            "viewer": {"login": "cangyan", "projectsV2": {"nodes": [
                {"number": 4, "title": "yuanshu", "url": "https://github.com/users/cangyan/projects/4",
                 "owner": {"__typename": "User", "login": "cangyan"}, "views": {"nodes": []}}
            ]}},
            "org0": {"login": "juhehz", "projectsV2": {"nodes": [
                {"number": 1, "title": "聚合汇众", "url": "https://github.com/orgs/juhehz/projects/1",
                 "owner": {"__typename": "Organization", "login": "juhehz"}, "views": {"nodes": []}}
            ]}},
        }

    monkeypatch.setattr(client, "_graphql", fake_graphql)
    projects = client.get_projects(["juhehz"])
    assert len(projects) == 2
    owners = sorted(p["owner_login"] for p in projects)
    assert owners == ["cangyan", "juhehz"]

def test_get_projects_dedups_same_project(monkeypatch):
    client = GitHubClient("fake_token")
    node = {"number": 4, "title": "yuanshu", "url": "https://github.com/users/cangyan/projects/4",
            "owner": {"__typename": "User", "login": "cangyan"}, "views": {"nodes": []}}

    def fake_graphql(query, variables=None):
        return {
            "viewer": {"projectsV2": {"nodes": [node]}},
            "org0": {"projectsV2": {"nodes": [node]}},
        }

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
