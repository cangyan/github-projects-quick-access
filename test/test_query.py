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
