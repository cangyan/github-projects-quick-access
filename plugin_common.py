# -*- coding: utf-8 -*-
"""两个入口（main.py / plugin/ui.py）共用的最小公共件。

⚠️ **触发词必须只有一份**：改一处不改另一处 ⇒ 两边的剥词逻辑漂移 ⇒
「输入 ghp 出不来列表」这类症状会被重新引入（2026-12-01 实测踩过）。
"""

# Flow Launcher 的 ActionKeyword（与 plugin.json 里的 ActionKeyword 同值）
ACTION_KEYWORD = "ghp"


def strip_keyword(query: str) -> str:
    """剥掉 Flow Launcher 一起传进来的触发词。

    Flow Launcher 对带触发词的插件，会把「触发词 + 用户输入」**整串**传进
    ``parameters[0]``，所以要自己剥：

        "ghp"          -> ""          （只输了触发词）
        "ghp "         -> ""          （触发词 + 空格）
        "ghp 关键词"   -> "关键词"
        "关键词"        -> "关键词"    （没输触发词也能用）

    ⚠️ **不能先 strip() 再 startswith("ghp ")** ⇒ 尾部空格先被吃掉 ⇒
    前缀分支永不命中 ⇒ "ghp" 被当成项目标题去搜 ⇒ 搜不到 ⇒ 列表为空。
    """
    if not query:
        return ""

    q = query.strip()
    if not q:
        return ""

    lowered = q.lower()
    if lowered == ACTION_KEYWORD:
        return ""

    if lowered.startswith(ACTION_KEYWORD):
        rest = q[len(ACTION_KEYWORD):]
        # 后面必须是分隔符才算触发词前缀（否则 "ghpxxx" 会被误剥）
        if rest[:1] in (" ", "\t", "\n", "\r"):
            return rest.strip()

    return q
