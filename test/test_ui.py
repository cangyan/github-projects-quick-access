# -*- coding: utf-8 -*-
import pytest
import ast


def test_ui_module_structure():
    """Test that ui.py has expected class structure via source inspection"""
    with open('plugin/ui.py', 'r') as f:
        source = f.read()

    tree = ast.parse(source)

    main_class = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == 'Main':
            main_class = node
            break

    assert main_class is not None, "Main class not found"

    methods = [n.name for n in main_class.body if isinstance(n, ast.FunctionDef)]

    assert 'query' in methods, "query method not found"
    assert 'openUrl' in methods, "openUrl method not found"
    assert 'selectProject' in methods, "selectProject method not found"


def test_ui_imports():
    """Test that ui.py has correct imports"""
    with open('plugin/ui.py', 'r') as f:
        content = f.read()

    assert 'from flowlauncher import FlowLauncher' not in content
    assert 'import webbrowser' in content
    assert 'import threading' in content
    assert 'from github_client import GitHubClient' in content
    assert 'from cache_manager import CacheManager' in content
    assert 'from chrome_profile import ChromeProfileManager' in content
    assert 'from keyring_manager import KeyringManager' in content


def test_ui_uses_projects_cache_key():
    """缓存里的 key 必须是 projects（不是老插件的 repositories）"""
    with open('plugin/ui.py', 'r') as f:
        content = f.read()

    assert 'cache.get("projects", [])' in content
    assert 'repositories' not in content


def test_main_entry_uses_projects_cache_key():
    with open('main.py', 'r') as f:
        content = f.read()

    assert 'cache.get("projects", [])' in content
    assert '"selectProject"' in content
    assert 'strip_keyword' in content


def test_keyword_has_single_source():
    """触发词只能有一份：plugin_common 是唯一真值源，两个入口都从它取。

    ⚠️ 2026-12-01 实测：两处各写一份剥词逻辑 ⇒ 一处漏改 ⇒
       「输入 ghp 出不来列表」复发。
    """
    with open('plugin_common.py', 'r') as f:
        common = f.read()
    assert 'ACTION_KEYWORD = "ghp"' in common

    for path in ('main.py', 'plugin/ui.py'):
        with open(path, 'r') as f:
            content = f.read()
        assert 'from plugin_common import' in content
        # 不许各自硬编码触发词
        assert '"ghp ' not in content

    with open('plugin.json', 'r') as f:
        assert '"ActionKeyword": "ghp"' in f.read()
