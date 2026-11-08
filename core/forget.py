# -*- coding: utf-8 -*-
"""遗忘曲线：每条定级（1~5，或者钉住 = 0）→ 初始半衰期 S（天）；清晰度 R = 0.5 ^ (距上次想起的天数 / S)。

  R ≥ 0.5 清楚：照常想起
  0.2 ≤ R < 0.5 模糊：要更多线索才想起，想起来也标「记得不太清」
  R < 0.2 想不起来：平时不出现；他明着问「还记得吗」、线索又够多，才给「很模糊、只记得个大概」
真被聊到（证据够）= 想起一次：S × (1.3 ~ 3.0)，越是快忘了才想起来加得越多；12 小时内只算一次（不然同一条每轮都加满）。
他又说了一遍（提炼时说法重复）也算想起一次，至少 × 2。钉住的（名字、生日、面板里点了钉住的）不会忘。

为什么是半衰期（先快后慢）：人忘事是先快后慢；「每天掉百分之几、过几天掉得更快」那种是先慢后快、到点一下子塌。
每条只存「被加强过几倍」（g），半衰期 = 等级的半衰期 × g：配置里改了那五个数，已经记下的也跟着变。"""

import math

HALF_LIFE = {1: 2.0, 2: 5.0, 3: 14.0, 4: 45.0, 5: 120.0}
LEVEL_NAME = {0: "钉住", 1: "随口一提", 2: "近况 / 小事", 3: "一般", 4: "重要", 5: "很重要"}
STATE_NAME = {"pinned": "钉住", "clear": "清楚", "fuzzy": "记得不太清", "faint": "想不起来"}
DAY = 86400.0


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

    # ───── 清晰度 ─────
    def clarity(self, f, now):
        if self.pinned(f):
            return 1.0
        last = float(f.get("lr") or f.get("ts") or now)
        days = max(0.0, (float(now) - last) / DAY)
        return 0.5 ** (days / max(0.05, self.half_life(f)))

    def state(self, f, now):
        """pinned 钉住 / clear 清楚 / fuzzy 模糊 / faint 想不起来"""
        if self.pinned(f):
            return "pinned"
        r = self.clarity(f, now)
        return "clear" if r >= self.fuzzy else "fuzzy" if r >= self.faint else "faint"

    def days_left(self, f, now):
        """(还有几天开始模糊, 还有几天想不起来)；钉住的 → (None, None)"""
        if self.pinned(f):
            return None, None
        S = self.half_life(f)
        age = max(0.0, (float(now) - float(f.get("lr") or f.get("ts") or now)) / DAY)
        to_fz = S * math.log2(1 / self.fuzzy) - age
        to_ft = S * math.log2(1 / self.faint) - age if self.faint > 0 else float("inf")
        return max(0.0, to_fz), max(0.0, to_ft)

    # ───── 想起来 ─────
    def reinforce(self, f, now, strong=False):
        """想起来一次 → 半衰期变长。12 小时内只算一次 → True = 这次真加强了"""
        if self.pinned(f):
            f["lr"] = float(now)
            return False
        if float(now) - float(f.get("lr") or 0) < self.gap:
            return False
        r = self.clarity(f, now)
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
