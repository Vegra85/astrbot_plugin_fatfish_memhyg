# -*- coding: utf-8 -*-
"""遗忘曲线：每条定级（1~5，或者钉住 = 0）→ 初始半衰期 S（天）；清晰度 R = 0.5 ^ (距上次想起的天数 / S)。

  R ≥ 0.5 清楚：照常想起
  0.2 ≤ R < 0.5 模糊：要更多线索才想起，想起来也标「记得不太清」
  R < 0.2 想不起来：平时不出现；他明着问「还记得吗」、线索又够多，才给「很模糊、只记得个大概」
真被聊到（证据够）= 想起一次：S × (1.3 ~ 3.0)，越是快忘了才想起来加得越多；12 小时内只算一次（不然同一条每轮都加满）。
他又说了一遍（提炼时说法重复）也算想起一次，至少 × 2。钉住的（名字、生日、面板里点了钉住的）不会忘。

为什么是半衰期（先快后慢）：人忘事是先快后慢；「每天掉百分之几、过几天掉得更快」那种是先慢后快、到点一下子塌。
每条只存「被加强过几倍」（g），半衰期 = 等级的半衰期 × g：配置里改了那五个数，已经记下的也跟着变。

还没到的事先不忘（hold_future，默认开；memhyg-07）：人对将要发生的事（考试、出差、聚会）记得最清楚。
  条目有日子（date）、那天还没过、在 400 天以内 → 清晰度至少是「清楚」的门槛（日子是「约」的：至少是「模糊」的门槛）；
  那天过了 → 从那天起按原曲线变淡（不再保底；事后问一句「考得怎么样」还想得起来）。
  只在算的时候生效，不改存档：存的 g、lr 照旧，「想起来一次」加多少也按原曲线算 —— 关掉开关就是原来的样子。
  日子按 tz_hours 那个时区的「今天」比（插件传进来的是跟 AstrBot 走的时区）。

他说过这条不对（第 8 批，memhyg-C2：条目带 disputed = 被否认 / 纠正了几次）：清晰度封顶在「清楚」的门槛下面一点 ——
  最多「记得不太清」（要 1.5 倍的线索才想起来，想起来也标出来），钉住的也一样；之后照原曲线接着淡。
  同一条第二次被否认、或者他说「我没说过」，调用方直接「忘掉」（面板能找回），不在这里。"""

import datetime as _dt
import math

from . import dates

HALF_LIFE = {1: 2.0, 2: 5.0, 3: 14.0, 4: 45.0, 5: 120.0}
LEVEL_NAME = {0: "钉住", 1: "随口一提", 2: "近况 / 小事", 3: "一般", 4: "重要", 5: "很重要"}
STATE_NAME = {"pinned": "钉住", "clear": "清楚", "fuzzy": "记得不太清", "faint": "想不起来"}
DAY = 86400.0
HOLD_DAYS = 400   # 只保 400 天以内的（模型写的日子本来就不收一年多以后的：dates.parse_model_date）


class Curve:
    def __init__(
        self,
        half_lives=None,
        fuzzy=0.5,
        faint=0.2,
        gap_hours=12.0,
        gain_min=1.3,
        gain_max=3.0,
        repeat_gain=2.0,
        max_days=3650.0,
        tz_hours=8.0,
        hold_future=True,
        hold_days=HOLD_DAYS,
    ):
        self.hl = dict(HALF_LIFE)
        for k, v in (half_lives or {}).items():
            try:
                k, v = int(k), float(v)
            except (TypeError, ValueError):
                continue
            if 1 <= k <= 5 and v > 0:
                self.hl[k] = v
        self.fuzzy = min(0.99, max(0.01, float(fuzzy)))
        self.faint = min(self.fuzzy, max(0.0, float(faint)))
        self.gap = float(gap_hours) * 3600
        self.gain_min, self.gain_max = float(gain_min), float(gain_max)
        self.repeat_gain, self.max_days = float(repeat_gain), float(max_days)
        try:
            self.tz = float(tz_hours)
        except (TypeError, ValueError):
            self.tz = 8.0
        if self.tz != self.tz:
            self.tz = 8.0
        self.hold_future = bool(hold_future)
        self.hold_days = int(hold_days)

    # ───── 定级 ─────
    @staticmethod
    def level_of(kind="fact", imp=3, pin=False):
        """新记的一条几级：长期的事打底 3、近况 / 机器人自己的感受 2；重要（4~5）+1、鸡毛蒜皮（1）−1；钉住 → 0"""
        if pin:
            return 0
        try:
            imp = int(imp)
        except (TypeError, ValueError):
            imp = 3
        lv = {"fact": 3, "recent": 2, "self": 2}.get(kind or "fact", 3)
        if imp >= 4:
            lv += 1
        if imp <= 1:
            lv -= 1
        return max(1, min(5, lv))

    def start(self, f, lvl, now):
        """新记的一条：从现在开始算"""
        f["lvl"] = int(lvl)
        f["g"] = 1.0
        f["lr"] = float(now)
        return f

    @staticmethod
    def lvl(f):
        try:
            return int(f.get("lvl", 3))
        except (TypeError, ValueError):
            return 3

    def pinned(self, f):
        return self.lvl(f) == 0

    @staticmethod
    def gain(f):
        try:
            g = float(f.get("g") or 1.0)
        except (TypeError, ValueError):
            g = 1.0
        return g if g > 0 else 1.0

    def half_life(self, f):
        """现在的半衰期（天）= 等级的半衰期 × 被加强的倍数；钉住的 0"""
        if self.pinned(f):
            return 0.0
        return min(self.max_days, self.hl.get(self.lvl(f), 14.0) * self.gain(f))

    # ───── 还没到的事 ─────
    @staticmethod
    def event_day(f):
        """条目的日子（date 字段，YYYY-MM-DD）→ date；没有 / 写坏了 → None"""
        try:
            return _dt.date.fromisoformat(str(f.get("date") or "")[:10])
        except (TypeError, ValueError):
            return None

    def _day_start(self, day):
        """那天 0 点（按 tz_hours 那个时区）的时间戳"""
        return _dt.datetime(day.year, day.month, day.day, tzinfo=dates.tz(self.tz)).timestamp()

    def hold(self, f, now):
        """还没到的事 →（保底的清晰度, 日子）；不保 → None。
        保：开关开着、没钉住、有日子、那天还没过（今天也算没过）、离今天不超过 400 天。
        保底：日子确定的 = 「清楚」的门槛（fuzzy），日子是「约」的 = 「模糊」的门槛（faint）"""
        if not self.hold_future or self.pinned(f):
            return None
        day = self.event_day(f)
        if day is None:
            return None
        try:
            n = (day - dates.day_of(now, self.tz)).days
        except (TypeError, ValueError, OverflowError, OSError):
            return None
        if n < 0 or n > self.hold_days:
            return None
        return (self.faint if f.get("date_approx") else self.fuzzy), day

    def hold_until(self, f, now):
        """保到哪天（YYYY-MM-DD；面板写「到 12-15 之前不会淡」）；不保 → "" """
        h = self.hold(f, now)
        return h[1].isoformat() if h else ""

    def _last(self, f, now):
        return float(f.get("lr") or f.get("ts") or now)

    def _since(self, f, now):
        """从哪个时刻开始算淡：上次想起（lr）。开着开关、日子已经过了 → 从那天 0 点起算（那天以前想起过的不算数）"""
        last = self._last(f, now)
        if self.hold_future:
            day = self.event_day(f)
            if day is not None:
                try:
                    if day < dates.day_of(now, self.tz):
                        last = max(last, self._day_start(day))
                except (TypeError, ValueError, OverflowError, OSError):
                    pass
        return last

    # ───── 清晰度 ─────
    def raw_clarity(self, f, now):
        """只按曲线（距上次想起的天数）算，不看日子。「想起来一次」加多少按这个算：开不开 hold_future，存下来的 g 都一样"""
        if self.pinned(f):
            return 1.0
        days = max(0.0, (float(now) - self._last(f, now)) / DAY)
        return 0.5 ** (days / max(0.05, self.half_life(f)))

    @staticmethod
    def disputed(f):
        """他说过这条不对（被否认 / 纠正了几次，memhyg-C2）；没有 → 0"""
        try:
            return max(0, int(f.get("disputed") or 0))
        except (TypeError, ValueError):
            return 0

    def dispute_cap(self):
        """被否认过的条清晰度最高到这里：「清楚」的门槛下面一点（最多「记得不太清」）"""
        return max(0.0, self.fuzzy - 1e-6)

    def clarity(self, f, now):
        if self.pinned(f):
            r = 1.0
        else:
            days = max(0.0, (float(now) - self._since(f, now)) / DAY)
            r = 0.5 ** (days / max(0.05, self.half_life(f)))
            h = self.hold(f, now)
            r = max(r, h[0]) if h else r
        return min(r, self.dispute_cap()) if self.disputed(f) else r

    def state(self, f, now):
        """pinned 钉住 / clear 清楚 / fuzzy 模糊 / faint 想不起来（钉住的被他说过不对：按封顶以后的清晰度算）"""
        if self.pinned(f) and not self.disputed(f):
            return "pinned"
        r = self.clarity(f, now)
        return "clear" if r >= self.fuzzy else "fuzzy" if r >= self.faint else "faint"

    def days_left(self, f, now):
        """(还有几天开始模糊, 还有几天想不起来)；钉住的 → (None, None)。
        还没到的事：保着的时候不会掉到保底以下 → 算到那天过完以后（日子是「约」的，保着的时候也可能先变模糊）"""
        if self.pinned(f):
            return (0.0, None) if self.disputed(f) else (None, None)   # 钉住的被他说过不对：已经「记得不太清」，不会再淡
        if self.disputed(f):   # 他说过不对：已经封顶在「记得不太清」，想不起来那一头照原曲线算
            g = dict(f)
            g.pop("disputed", None)
            return 0.0, self.days_left(g, now)[1]
        S = self.half_life(f)
        now = float(now)
        h = self.hold(f, now)
        if not h:
            age = max(0.0, (now - self._since(f, now)) / DAY)
            to_fz = S * math.log2(1 / self.fuzzy) - age
            to_ft = S * math.log2(1 / self.faint) - age if self.faint > 0 else float("inf")
            return max(0.0, to_fz), max(0.0, to_ft)
        floor, day = h
        last = self._last(f, now)
        start = self._day_start(day)
        end = start + DAY   # 那天过完：从这时起不再保底，从那天 0 点起按原曲线算

        def when(th):
            if th <= 0:
                return float("inf")
            span = S * math.log2(1 / th) * DAY
            if th > floor and last + span < end:   # 保底比这道门槛低：保着的时候照原曲线先掉到它以下
                return last + span
            return max(end, max(last, start) + span)

        a, b = when(self.fuzzy), when(self.faint)
        return max(0.0, (a - now) / DAY), max(0.0, (b - now) / DAY)

    # ───── 想起来 ─────
    def reinforce(self, f, now, strong=False):
        """想起来一次 → 半衰期变长。12 小时内只算一次 → True = 这次真加强了。
        加多少按原曲线的清晰度算（raw_clarity，不看日子）：保底只管「想不想得起来」，不改存下来的倍数。
        他说过这条不对的（disputed）：被动想起不再加强；他自己又说了一遍（strong）→ 去掉「他说过不对」的标记，照常加强"""
        if self.disputed(f):
            if not strong:
                return False
            for k in ("disputed", "disputed_kind", "disputed_ts"):
                f.pop(k, None)
        if self.pinned(f):
            f["lr"] = float(now)
            return False
        if float(now) - float(f.get("lr") or 0) < self.gap:
            return False
        r = self.raw_clarity(f, now)
        k = self.gain_min + (self.gain_max - self.gain_min) * (1 - r)
        if strong:
            k = max(k, self.repeat_gain)
        base = self.hl.get(self.lvl(f), 14.0)
        f["g"] = round(min(self.max_days / base, self.gain(f) * k), 4)
        f["lr"] = float(now)
        f["rv"] = int(f.get("rv") or 0) + 1
        return True

    def pin(self, f, on, now):
        """钉住（不会忘）/ 取消钉住（回到原来的等级，从现在开始算）"""
        if on:
            if not self.pinned(f):
                f["lvl_was"] = self.lvl(f)
            f["lvl"] = 0
        else:
            lv = int(f.pop("lvl_was", 0) or 0) or self.level_of(f.get("kind", "fact"), f.get("imp", 3))
            self.start(f, max(1, lv), now)
        return f
