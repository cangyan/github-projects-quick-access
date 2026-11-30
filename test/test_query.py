# -*- coding: utf-8 -*-
"""查询层的行为契约。

⚠️ 关键前提：Flow Launcher 对**带触发词**的插件，会把「触发词 + 用户输入」整串传进
   ``parameters[0]``。所以插件必须自己剥触发词，否则「ghp」会被当成项目标题去搜
   ⇒ 搜不到 ⇒ 列表为空（用户看到的现象）。
"""
import json
import tempfile

import pytest

import main as plugin_main
from cache_manager import CacheManager


ACCOUNT = {
    "id": "acc1",
    "alias": "Personal",
    "token": "fake_token",
    "chrome_profile_path": "/tmp/Profile 1",
}

SAMPLE_PROJECT = {
    "number": 4,
    "title": "yuanshu",
    "url": "https://github.com/users/cangyan/projects/4",
    "owner_login": "cangyan",
    "owner_type": "User",
    "public": False,
    "short_description": "",
    "views": [
        {"number": 2, "name": "Status board",
         "url": "https://github.com/users/cangyan/projects/4/views/2"},
    ],
}


def _make_plugin(tmpdir, accounts=(ACCOUNT,), projects=None):
    settings = {
        "accounts_json": json.dumps(list(accounts)),
        "cache_ttl_minutes": 30,
        "max_results": 20,
        "language": "zh",
    }
    plugin = plugin_main.Main(rpc_settings=settings)
    plugin.cache_manager = CacheManager(cache_dir=tmpdir)
    if projects is not None:
        plugin.cache_manager.set_cache("acc1", projects)
    return plugin


@pytest.mark.parametrize("term", ["ghp", "ghp ", "GHP", " ghp ", "ghp\t"])
def test_bare_keyword_must_not_produce_empty_list(tmpdir, term):
    """只输入触发词 ⇒ 必须出提示行，绝不能是空列表"""
    plugin = _make_plugin(tmpdir, accounts=())
    rows = plugin.query(term)
    assert rows, "输入触发词本身必须出提示行，不能是空列表"


def test_keyword_prefix_is_stripped_before_search(tmpdir):
    plugin = _make_plugin(tmpdir, projects=[SAMPLE_PROJECT])
    rows = plugin.query("ghp yuanshu")
    assert len(rows) == 1
    assert rows[0]["Title"] == "yuanshu"


def test_no_account_shows_setup_hint(tmpdir):
    """没配账号时给设置指引，而不是空列表"""
    plugin = _make_plugin(tmpdir, accounts=())
    rows = plugin.query("yuanshu")
    assert rows
    blob = " ".join(r["Title"] + r["SubTitle"] for r in rows)
    assert "设置" in blob or "account" in blob.lower()


def test_no_match_shows_hint_row(tmpdir):
    """搜不到也要给提示行"""
    plugin = _make_plugin(tmpdir, projects=[SAMPLE_PROJECT])
    rows = plugin.query("zzz-not-exist")
    assert rows, "搜不到也要给提示行，不能是空列表"


def test_match_shows_project_row(tmpdir):
    plugin = _make_plugin(tmpdir, projects=[SAMPLE_PROJECT])
    rows = plugin.query("yuanshu")
    assert len(rows) == 1
    assert rows[0]["JsonRPCAction"]["method"] == "selectProject"


def test_empty_cache_shows_cache_hint(tmpdir):
    """账号在、缓存空 ⇒ 提示先 refresh（而不是空列表）"""
    plugin = _make_plugin(tmpdir, projects=None)
    rows = plugin.query("yuanshu")
    assert rows
    blob = " ".join(r["Title"] + r["SubTitle"] for r in rows)
    assert "缓存" in blob or "cache" in blob.lower()


def test_select_project_lists_views(tmpdir):
    plugin = _make_plugin(tmpdir, projects=[SAMPLE_PROJECT])
    rows = plugin.selectProject("acc1", "cangyan#4")
    urls = [r["JsonRPCAction"]["parameters"][1] for r in rows]
    assert "https://github.com/users/cangyan/projects/4/views/2" in urls


# ---------- v0.1.2：刷新必须同步落盘，且必须报真实结果 ----------

def test_refresh_writes_cache_before_responding(tmpdir, monkeypatch):
    """⚠️ Flow Launcher 读到响应就 kill 进程 ⇒ 刷新必须**同步**完成落盘。

    2026-12-01 实测：后台线程刷新时，插件 0.05s 就回了「刷新完成」，
    而 Flow Launcher 随即杀进程 ⇒ 缓存永远为空 ⇒ 每次搜都「缓存为空」。
    """
    calls = []

    class FakeClient:
        def __init__(self, token):
            calls.append(token)

        def fetch_projects(self, organizations=None):
            return {"projects": [SAMPLE_PROJECT], "errors": []}

    monkeypatch.setattr(plugin_main, "GitHubClient", FakeClient)

    plugin = _make_plugin(tmpdir, projects=None)
    rows = plugin.query("refresh")

    assert calls == ["fake_token"], "刷新必须真的发起拉取"
    cache = plugin.cache_manager.get_cache("acc1")
    assert cache is not None, "响应返回前缓存必须已落盘"
    assert len(cache["projects"]) == 1
    assert rows, "刷新要有结果行"


def test_refresh_reports_real_count(tmpdir, monkeypatch):
    class FakeClient:
        def __init__(self, token):
            pass

        def fetch_projects(self, organizations=None):
            return {"projects": [SAMPLE_PROJECT, SAMPLE_PROJECT], "errors": []}

    monkeypatch.setattr(plugin_main, "GitHubClient", FakeClient)
    plugin = _make_plugin(tmpdir)
    rows = plugin.query("refresh")
    blob = " ".join(r["Title"] + r["SubTitle"] for r in rows)
    assert "2" in blob, "刷新结果必须报出真实项目数，不能只说「完成」"


def test_refresh_reports_failure_instead_of_silent_pass(tmpdir, monkeypatch):
    class BoomClient:
        def __init__(self, token):
            pass

        def fetch_projects(self, organizations=None):
            raise Exception("boom: no read:project")

    monkeypatch.setattr(plugin_main, "GitHubClient", BoomClient)
    plugin = _make_plugin(tmpdir)
    rows = plugin.query("refresh")
    blob = " ".join(r["Title"] + r["SubTitle"] for r in rows)
    assert "boom" in blob, "刷新失败必须显示错误，不能静默吞掉"


def test_refresh_with_zero_projects_warns_about_scope(tmpdir, monkeypatch):
    class EmptyClient:
        def __init__(self, token):
            pass

        def fetch_projects(self, organizations=None):
            return {"projects": [], "errors": []}

    monkeypatch.setattr(plugin_main, "GitHubClient", EmptyClient)
    plugin = _make_plugin(tmpdir)
    rows = plugin.query("refresh")
    blob = " ".join(r["Title"] + r["SubTitle"] for r in rows).lower()
    assert "read:project" in blob or "scope" in blob, "0 个项目时要提示 scope 坑"
