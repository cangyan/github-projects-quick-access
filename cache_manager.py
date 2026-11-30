# -*- coding: utf-8 -*-
import json
import os
import tempfile
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime, timedelta, timezone

def _get_cache_dir():
    """获取缓存目录。

    ⚠️ 2026-12-01 真机实测踩到的两个坑：
      ① 旧写法「APPDATA 路径不存在就回退到**插件安装目录**」⇒ Windows 上装在 Program Files
         时那个目录**只读** ⇒ 缓存写不进去 ⇒ 异常又被刷新流程的 `except: pass` 吞掉
         ⇒ 表现就是「刷新成功，但一直缓存为空」
      ② `mkdir(exist_ok=True)` **没有 parents=True** ⇒ 父目录不存在时直接抛异常
    ⇒ 现在：**无条件**用 APPDATA 下的路径（自己 parents=True 建），失败再退用户目录 / 临时目录，
       **绝不**落到插件安装目录。
    """
    candidates = []
    appdata = os.environ.get('APPDATA', '')
    if appdata:
        candidates.append(
            Path(appdata) / "FlowLauncher" / "Settings" / "Plugins" / "GitHub Projects Quick Access" / "cache"
        )
    candidates.append(Path.home() / ".cache" / "github-projects-quick-access")
    candidates.append(Path(tempfile.gettempdir()) / "github-projects-quick-access")

    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except Exception:
            continue
    return candidates[-1]

class CacheManager:
    def __init__(self, cache_dir: Optional[str] = None):
        if cache_dir:
            self.cache_dir = Path(cache_dir)
        else:
            self.cache_dir = _get_cache_dir()
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    def _cache_path(self, account_id: str) -> Path:
        return self.cache_dir / f"{account_id}.json"

    def get_cache(self, account_id: str, ttl_minutes: int = 30) -> Optional[Dict]:
        """获取缓存，过期返回 None"""
        cache_path = self._cache_path(account_id)
        if not cache_path.exists():
            return None

        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)

            updated_at = datetime.fromisoformat(cache.get("updated_at", "2000-01-01T00:00:00+00:00")).astimezone(timezone.utc)
            if datetime.now(timezone.utc) - updated_at > timedelta(minutes=ttl_minutes):
                return None

            return cache
        except:
            return None

    def set_cache(self, account_id: str, projects: List[Dict]):
        """设置缓存"""
        cache_path = self._cache_path(account_id)
        cache = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "projects": projects
        }
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)

    def clear_cache(self, account_id: str):
        """清除指定账号的缓存"""
        cache_path = self._cache_path(account_id)
        if cache_path.exists():
            cache_path.unlink()

    def clear_all(self):
        """清除所有缓存"""
        for cache_file in self.cache_dir.glob("*.json"):
            cache_file.unlink()

    def get_project_count(self, account_id: str) -> int:
        """获取缓存中的项目数量"""
        cache = self.get_cache(account_id)
        if cache:
            return len(cache.get("projects", []))
        return 0