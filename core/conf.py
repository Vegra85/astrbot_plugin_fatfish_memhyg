# -*- coding: utf-8 -*-
"""配置分组：_conf_schema.json 按块分了组（main / extract / forget / recall / guard / livingmemory）。
每个分组包一层，当成扁平的只读字典用；缺了分组、填错类型都退回默认值，不让一项配错把整个插件带崩。"""


class Sub:
    """总配置里的一个分组（只读）。总配置是 AstrBotConfig（dict）或者普通 dict，缺了分组就当空的"""

    def __init__(self, root, name):
        self._root = root if root is not None else {}
        self._name = name

    def _d(self):
        try:
            v = self._root.get(self._name)
        except Exception:  # noqa: BLE001
            v = None
        return v if isinstance(v, dict) else {}

    def get(self, key, default=None):
        return self._d().get(key, default)

    def __contains__(self, key):
        return key in self._d()


def truthy(v, default=True):
    """开关：True/False，也认「开 / on / 1 / true」这些字符串；没填用默认"""
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def num(v, default, lo=None, hi=None):
    """数字项：填坏了用默认；超出范围夹回来（比如半衰期填了 0 会除零）"""
    try:
        x = type(default)(v) if v is not None and v != "" else default
    except (TypeError, ValueError):
        x = default
    if lo is not None and x < lo:
        x = lo
    if hi is not None and x > hi:
        x = hi
    return x


def id_list(v):
    """群号 / QQ 号列表：配置里可能是列表，也可能有人填成「7001，7002」一串"""
    if v is None:
        return []
    if isinstance(v, (int, float)):
        v = [v]
    if isinstance(v, str):
        v = v.replace("，", ",").replace("、", ",").replace(" ", ",").split(",")
    out = []
    for x in v:
        s = str(x).strip()
        if s.endswith(".0"):
            s = s[:-2]
        if s and s not in out:
            out.append(s)
    return out
