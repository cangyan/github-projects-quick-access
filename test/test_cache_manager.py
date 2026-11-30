# -*- coding: utf-8 -*-
import pytest
import tempfile
import shutil
from datetime import datetime
from cache_manager import CacheManager

def test_cache_manager_set_and_get():
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CacheManager(cache_dir=tmpdir)
        projects = [{"number": 4, "title": "test-project", "owner_login": "cangyan", "views": []}]
        manager.set_cache("acc_1", projects)
        cache = manager.get_cache("acc_1")
        assert cache is not None
        assert len(cache["projects"]) == 1
        assert cache["projects"][0]["title"] == "test-project"

def test_cache_manager_expiry():
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CacheManager(cache_dir=tmpdir)
        manager.set_cache("acc_1", [{"number": 1}])
        cache = manager.get_cache("acc_1", ttl_minutes=0)
        assert cache is None

def test_cache_manager_clear():
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CacheManager(cache_dir=tmpdir)
        manager.set_cache("acc_1", [{"number": 1}])
        manager.clear_cache("acc_1")
        cache = manager.get_cache("acc_1")
        assert cache is None

def test_get_project_count():
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CacheManager(cache_dir=tmpdir)
        manager.set_cache("acc_1", [{"number": 1}, {"number": 2}])
        count = manager.get_project_count("acc_1")
        assert count == 2
