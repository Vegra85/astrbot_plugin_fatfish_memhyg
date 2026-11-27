# -*- coding: utf-8 -*-
"""配置分组：_conf_schema.json 按块分了组（main / extract / forget / recall / guard / livingmemory）。
每个分组包一层，当成扁平的只读字典用；缺了分组、填错类型都退回默认值，不让一项配错把整个插件带崩。

配置页分了层（统一做法二）：新手默认只看见 main 四项和 extract 的 provider_id、daily_max，其余挂在
「显示高级项」（最外层的 show_advanced 管 forget / recall / guard / livingmemory 四组，extract 组里的 show_advanced 管组里的细项）。
show_advanced 只管界面，代码不读；收起来的项照样生效。键只增不减：不改名、不挪组（老用户的值会丢）。"""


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
    if x != x:  # NaN（「nan」能转成 float）：当没填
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


# ───────── 时区（统一做法一.5）─────────
TZ_DEFAULT_HOURS = 8.0   # extract.tz_hours 的默认值：是它 = 用户没动过 → 跟 AstrBot


def hours_label(h):
    """时区小时数 → 「UTC+8」「UTC+5:30」「UTC-3:30」（给 fishkit 的 Clock 当 override 用：账本、备份文件名、日期换算用同一个钟）。
    夹在 -12 ~ +14；世上的时区分钟只有 00 / 30 / 45，别的按最近的算（填 3.2 → UTC+3）"""
    try:
        h = float(h)
    except (TypeError, ValueError):
        h = TZ_DEFAULT_HOURS
    if h != h:
        h = TZ_DEFAULT_HOURS
    h = min(14.0, max(-12.0, h))
    hh, mm = divmod(round(abs(h) * 60), 60)
    mm = min((0, 30, 45, 60), key=lambda x: abs(x - mm))
    if mm == 60:
        hh, mm = hh + 1, 0
    return f"UTC{'-' if h < 0 and (hh or mm) else '+'}{hh}" + (f":{mm:02d}" if mm else "")


def tz_override(name, hours):
    """按哪个时区算 →（给 Clock 的 override, 从哪来）。顺序：
      extract.tz 填了 → 用它（"tz"）；
      没填、tz_hours 不是 8 → 用 tz_hours（"tz_hours"：老用户改过的照旧）；
      没填、tz_hours 是 8 → ""（"astrbot"：跟 AstrBot 配置的 timezone，它默认也是北京时间）。
    认不出的名字由 Clock 退回北京时间（体检标黄）"""
    s = str(name or "").strip()
    if s:
        return s, "tz"
    h = num(hours, TZ_DEFAULT_HOURS, -12.0, 14.0)
    if h != TZ_DEFAULT_HOURS:
        return hours_label(h), "tz_hours"
    return "", "astrbot"
