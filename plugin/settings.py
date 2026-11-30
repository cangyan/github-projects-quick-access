# -*- coding: utf-8 -*-


import os
from pathlib import Path

from plugin_common import ACTION_KEYWORD

setting_pyfile = Path(__file__).resolve()
pludir = setting_pyfile.parent
basedir = pludir.parent


# the information of package
__package_name__ = "GitHubProjectsQuickAccess"
__version__ = "0.1.3"
__short_description__ = "多 GitHub 账号快速访问 GitHub Projects，支持 Chrome Profile 隔离"
GITHUB_USERNAME = "cangyan"
GITHUB_REPO_NAME = "github-projects-quick-access"


readme_path = basedir / "README.md"
try:
    __long_description__ = open(readme_path, "r").read()
except:
    __long_description__ = __short_description__


# extensions
TRANSLATIONS_PATH = basedir / "plugin/translations"

# plugin.json
PLUGIN_ID = "b6d3f0de-508a-465b-b7ae-a0203a63edb8"  # could generate via python `uuid` official package
ICON_PATH = "assets/favicon.ico"
PLUGIN_AUTHOR = "cangyan"
PLUGIN_ACTION_KEYWORD = ACTION_KEYWORD
PLUGIN_PROGRAM_LANG = "python"
PLUGIN_EXECUTE_FILENAME = "main.py"
PLUGIN_ZIP_NAME = f"{__package_name__}-{__version__}.zip"
PLUGIN_URL = f"https://github.com/{GITHUB_USERNAME}/{GITHUB_REPO_NAME}"
PLUGIN_URL_SOURCE_CODE = f"https://github.com/{GITHUB_USERNAME}/{GITHUB_REPO_NAME}"
PLUGIN_URL_DOWNLOAD = (
    f"{PLUGIN_URL_SOURCE_CODE}/releases/download/v{__version__}/{PLUGIN_ZIP_NAME}"
)
