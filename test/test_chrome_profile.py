# -*- coding: utf-8 -*-
import pytest
from chrome_profile import ChromeProfileManager

def test_chrome_profile_manager_init():
    manager = ChromeProfileManager()
    assert hasattr(manager, "detect_profiles")
    assert hasattr(manager, "open_url")
    assert hasattr(manager, "get_chrome_executable")

def test_build_project_url_user():
    url = ChromeProfileManager.build_project_url("User", "cangyan", 4)
    assert url == "https://github.com/users/cangyan/projects/4"

def test_build_project_url_organization():
    url = ChromeProfileManager.build_project_url("Organization", "juhehz", 1)
    assert url == "https://github.com/orgs/juhehz/projects/1"

def test_build_project_url_view():
    url = ChromeProfileManager.build_project_url("User", "cangyan", 4, 2)
    assert url == "https://github.com/users/cangyan/projects/4/views/2"

def test_build_project_url_view_of_org():
    url = ChromeProfileManager.build_project_url("Organization", "juhehz", 1, 3)
    assert url == "https://github.com/orgs/juhehz/projects/1/views/3"

def test_build_project_url_unknown_owner_type_defaults_to_users():
    url = ChromeProfileManager.build_project_url("", "someone", 7)
    assert url == "https://github.com/users/someone/projects/7"
