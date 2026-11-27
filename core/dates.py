# -*- coding: utf-8 -*-
"""时间写死、读的时候现算。

记的时候：「明天」「下周三」按那句话发出来的时间换成日期写进正文（「11-12」），推不准的（过几天、下周、月底、
凌晨说的「明天」）前面加「约」。只存「明天」两个字的话，过一周再想起来，它还以为是明天。
想起来的时候：离今天多远现算 ——「11-12（后天）」「约 11-15（一周后）」「一周前说的」。

「最近」「这阵子」「刚才」以外说不准的、没有前后缀的「周三」（可能是「每周三」）不换，原话留着，
想起来时带上「几天前说的」，模型自己能掂量。时区默认北京时间（服务器常常是 UTC）。"""

import datetime as _dt
import re

WEEK = "一二三四五六日天"
WEEK_NAME = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

_DAYOFF = {"大前天": -3, "前天": -2, "昨天": -1, "昨儿": -1, "今天": 0, "今儿": 0, "明天": 1, "明儿": 1, "后天": 2, "大后天": 3}
_PART = {"今早": (0, "早上"), "今晚": (0, "晚上"), "昨晚": (-1, "晚上"), "昨夜": (-1, "夜里"), "明早": (1, "早上"), "明晚": (1, "晚上")}
_SAMEDAY = {"刚才": 0, "刚刚": 0, "待会儿": 0, "待会": 0, "等会儿": 0, "一会儿": 0}
_ABOUT = {"过两天": 2, "过几天": 3, "前几天": -3, "前两天": -2, "这几天": 0, "前阵子": -10}
_YEAR = {"明年": 1, "今年": 0, "去年": -1}
_MONTH = ("下个月", "上个月", "这个月", "本月", "月底", "月初")
_WEEKWORD = r"(?:下下|下|上|这|本)个?(?:周|星期|礼拜)(?:末|[一二三四五六日天])?(?![围边报刊期年])"
_WEEKWORD_QI = r"(?:下下|下|上|这|本)个?(?:周|星期|礼拜)(?:[一二三四五六日天])?(?=期[中末])"   # 「下周期中考试」= 下周 + 期中


def _alt(words):
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


REL_TIME = re.compile(
    "|".join(
        [
            _alt(list(_DAYOFF) + list(_PART) + list(_SAMEDAY) + list(_ABOUT) + list(_YEAR) + list(_MONTH)),
            _WEEKWORD_QI,
            _WEEKWORD,
            r"(?<![每这下上本个])周末",
        ]
    )
)
# 早于这个钟点说的「今天 / 明天」算拿不准：凌晨两点说「明天」，多半是睡一觉以后那天（也就是日历上的今天）
EARLY_HOUR = 5
# 相对词旁边已经写着日子（「明天(2026-11-20)」「明天 11-20」「11-20（明天）」）：别再换一遍 ——
# 不然换出来「约 11-20 (2026-11-19)」这种两个日子打架的，永久进库
_MD_ANY = r"(?:\d{4}\s*[-/年]\s*)?\d{1,2}\s*[-/月]\s*\d{1,2}\s*[日号]?"
_DATE_AFTER = re.compile(r"\s*[（(【\[]?\s*" + _MD_ANY)
_DATE_BEFORE = re.compile(_MD_ANY + r"\s*[（(【\[]?\s*$")


def tz(hours=8):
    try:
        return _dt.timezone(_dt.timedelta(hours=float(hours)))
    except (TypeError, ValueError):
        return _dt.timezone(_dt.timedelta(hours=8))


def local(ts, tz_hours=8):
    return _dt.datetime.fromtimestamp(float(ts), tz(tz_hours))


def day_of(ts, tz_hours=8):
    return local(ts, tz_hours).date()


def md(day, base_year=None):
    """日子写成「11-12」；不是今年的写全「2025-12-30」"""
    if base_year is not None and day.year != base_year:
        return day.isoformat()
    return f"{day.month:02d}-{day.day:02d}"


def _month_shift(y, m, k):
    m += k
    while m > 12:
        y, m = y + 1, m - 12
    while m < 1:
        y, m = y - 1, m + 12
    return y, m


def _resolve(word, base):
    """一个相对时间词 → (日子 or None, 换成的文字 or None, 拿不准, 时段)；不认识 → (None, None, False, "")"""
    if word in _DAYOFF:
        return base + _dt.timedelta(days=_DAYOFF[word]), None, False, ""
    if word in _PART:
        off, part = _PART[word]
        return base + _dt.timedelta(days=off), None, False, part
    if word in _SAMEDAY:
        return base, None, False, ""
    if word in _ABOUT:
        return base + _dt.timedelta(days=_ABOUT[word]), None, True, ""
    if word in _YEAR:
        return None, f"{base.year + _YEAR[word]} 年", False, ""
    if word in ("下个月", "上个月", "这个月", "本月"):
        y, m = _month_shift(base.year, base.month, {"下个月": 1, "上个月": -1}.get(word, 0))
        return _dt.date(y, m, 1), f"{m} 月" if y == base.year else f"{y} 年 {m} 月", True, ""
    if word == "月底":
        y, m = _month_shift(base.year, base.month, 1)
        return _dt.date(y, m, 1) - _dt.timedelta(days=1), None, True, ""
    if word == "月初":
        if base.day > 10:  # 月中以后说「月初」，多半是下个月初
            y, m = _month_shift(base.year, base.month, 1)
            return _dt.date(y, m, 1), None, True, ""
        return _dt.date(base.year, base.month, 1), None, True, ""
    if word == "周末":
        return base + _dt.timedelta(days=(5 - base.weekday()) % 7), None, True, ""
    m = re.match(r"(下下|下|上|这|本)个?(?:周|星期|礼拜)(末|[一二三四五六日天])?$", word)
    if m:
        off = {"下下": 14, "下": 7, "上": -7}.get(m.group(1), 0)
        monday = base - _dt.timedelta(days=base.weekday()) + _dt.timedelta(days=off)
        tail = m.group(2)
        if not tail:
            return monday, None, True, ""  # 光说「下周」：只知道是那一周
        if tail == "末":
            return monday + _dt.timedelta(days=5), None, True, ""
        return monday + _dt.timedelta(days=min(6, WEEK.index(tail))), None, False, ""
    return None, None, False, ""


def absolutize(text, base_ts, tz_hours=8, force_approx=False):
    """正文里的相对时间按 base_ts（那句话发出来的时间）换成日期 → (新正文, 第一个日期 YYYY-MM-DD 或 "", 拿不准, 换了几处)
    force_approx：不知道是哪一句说的（一段跨了几天的聊天总结成一句）→ 换出来的日子都标「约」"""
    s = str(text or "")
    if not s or not REL_TIME.search(s):
        return s, "", False, 0
    now = local(base_ts, tz_hours)
    base = now.date()
    early = now.hour < EARLY_HOUR
    state = {"first": None, "approx": False, "n": 0}

    def rep(mm):
        w = mm.group(0)
        if _DATE_AFTER.match(s, mm.end()) or _DATE_BEFORE.search(s[max(0, mm.start() - 24) : mm.start()]):
            return w
        day, words, approx, part = _resolve(w, base)
        if day is None and words is None:
            return w
        if early and (w in _DAYOFF or w in _PART) and _DAYOFF.get(w, _PART.get(w, (9,))[0]) in (-1, 0, 1):
            approx = True
        if force_approx and day is not None:
            approx = True
        state["n"] += 1
        if day is not None and state["first"] is None:
            state["first"] = day
        state["approx"] = state["approx"] or approx
        if words is not None:
            return f" {words} "
        return " " + ("约 " if approx else "") + md(day, base.year) + (f" {part}" if part else "") + " "

    out = REL_TIME.sub(rep, s)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\s+([，。！？、；：）」』】,.!?;:)])", r"\1", out)
    out = re.sub(r"([，。！？、；：（「『【(])\s+", r"\1", out).strip()
    first = state["first"].isoformat() if state["first"] else ""
    return out, first, state["approx"], state["n"]


_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_UNSURE = re.compile(r"约|大概|左右|前后|估计|可能|[?？]")


def parse_model_date(raw, base_ts, tz_hours=8):
    """模型写的 date →（YYYY-MM-DD 或 "", 拿不准）。年份写错一年的改回来；离谱的（一年多以后 / 十年前）不要"""
    s = str(raw or "").strip()
    m = _DATE.search(s)
    if not m:
        return "", False
    base = day_of(base_ts, tz_hours)
    y, mo, da = (int(x) for x in m.groups())
    try:
        day = _dt.date(y, mo, da)
    except ValueError:
        return "", False
    if abs(y - base.year) == 1:  # 模型常把年份写成去年 / 明年；月日跟今天挨着就是今年
        try:
            cand = _dt.date(base.year, mo, da)
            if -60 <= (cand - base).days <= 60:
                day = cand
        except ValueError:
            pass
    delta = (day - base).days
    if delta > 400 or delta < -3650:
        return "", False
    return day.isoformat(), bool(_UNSURE.search(s.replace(m.group(0), "")))


# 正文里明写着的日子（面板改字用）：「2026-12-15」、两位数的「12-15」（跟 md() 写出来的一样）、「12月15日」；前面带「约」= 拿不准。
# 「3-2」这种一位数的不认（多半是比分）
_EXPLICIT = re.compile(
    r"(约\s*)?(?<![\d.])(?:(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*[日号]?|(\d{2})[-/](\d{2})|(\d{1,2})\s*月\s*(\d{1,2})\s*[日号])(?![\d.:])"
)


def explicit_date(text, now_ts, tz_hours=8):
    """正文里明写着的第一个日子 →（YYYY-MM-DD, 拿不准）/（"", False）。没写年份的取离今天最近的那一年（今年、明年、去年里挑）；
    不是真实日子的、一年多以后 / 十年前的不要（跟 parse_model_date 一样）"""
    base = day_of(now_ts, tz_hours)
    for m in _EXPLICIT.finditer(str(text or "")):
        g = m.groups()
        if g[1]:
            years, mo, da = (int(g[1]),), int(g[2]), int(g[3])
        else:
            mo, da = (int(g[4]), int(g[5])) if g[4] else (int(g[6]), int(g[7]))
            years = (base.year, base.year + 1, base.year - 1)
        best = None
        for y in years:
            try:
                day = _dt.date(y, mo, da)
            except ValueError:
                continue
            delta = (day - base).days
            if delta > 400 or delta < -3650:
                continue
            if best is None or abs(delta) < abs((best - base).days):
                best = day
        if best is not None:
            return best.isoformat(), bool(g[0])
    return "", False


def rel_day(n):
    """离今天 n 天 → 今天 / 明天 / 后天 / 昨天 / 前天 / 3 天后 / 一周前 / 两周后 / 一个多月前；再远 → ""（不说）"""
    if n is None:
        return ""
    n = int(n)
    words = {0: "今天", 1: "明天", 2: "后天", -1: "昨天", -2: "前天"}
    if n in words:
        return words[n]
    a, side = abs(n), ("后" if n > 0 else "前")
    if a < 7:
        return f"{a} 天{side}"
    if a < 14:
        return ("一周" if a == 7 else "一周多") + side
    if a < 21:
        return "两周" + side
    if a < 30:
        return "三周" + side
    if a < 61:
        return "一个多月" + side
    return ""


def days_until(iso, now_ts, tz_hours=8):
    try:
        day = _dt.date.fromisoformat(str(iso or "")[:10])
    except ValueError:
        return None
    return (day - day_of(now_ts, tz_hours)).days


def show_date(iso, approx, now_ts, tz_hours=8):
    """「11-12（后天）」「约 11-15（一周后）」；不是今年的写全"""
    try:
        day = _dt.date.fromisoformat(str(iso or "")[:10])
    except ValueError:
        return ""
    today = day_of(now_ts, tz_hours)
    r = rel_day((day - today).days)
    s = ("约 " if approx else "") + md(day, today.year)
    return f"{s}（{r}）" if r else s


def annotate(text, iso, approx, now_ts, tz_hours=8):
    """正文里写着那个日子（「11-12」）→ 后面补上现算的「（后天）」；正文里没写 → 放在最前面"""
    try:
        day = _dt.date.fromisoformat(str(iso or "")[:10])
    except ValueError:
        return str(text or "")
    today = day_of(now_ts, tz_hours)
    r = rel_day((day - today).days)
    t = str(text or "")
    for tok in (day.isoformat(), md(day)):
        i = t.find(tok)
        if i >= 0:
            if not r:
                return t
            j = i + len(tok)
            rest = t[j:]
            return t[:j] + f"（{r}）" + (rest[1:] if rest.startswith(" ") else rest)
    return f"{show_date(iso, approx, now_ts, tz_hours)} {t}"


def ago(ts, now_ts, tz_hours=8):
    """什么时候说的：今天说的 / 3 天前说的 / 一周前说的；两个月以外写日子"""
    try:
        n = (day_of(ts, tz_hours) - day_of(now_ts, tz_hours)).days
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    if n >= 0:
        return "今天说的"
    r = rel_day(n)
    if r:
        return r + "说的"
    d = day_of(ts, tz_hours)
    return md(d, day_of(now_ts, tz_hours).year) + " 说的"


def calendar(now_ts, tz_hours=8, weeks=(-1, 0, 1, 2)):
    """给提炼模型看的日历（上周到下下周，每周一行），让它自己把「下周三」算成日期"""
    today = day_of(now_ts, tz_hours)
    monday = today - _dt.timedelta(days=today.weekday())
    label = {-1: "上周", 0: "这周", 1: "下周", 2: "下下周"}
    rows = []
    for w in weeks:
        start = monday + _dt.timedelta(days=7 * w)
        days = [start + _dt.timedelta(days=i) for i in range(7)]
        rows.append(label.get(w, f"{w} 周") + "：" + " ".join(f"{WEEK_NAME[d.weekday()]} {md(d)}" for d in days))
    return f"今天是 {today.isoformat()}（{WEEK_NAME[today.weekday()]}）\n" + "\n".join(rows)
