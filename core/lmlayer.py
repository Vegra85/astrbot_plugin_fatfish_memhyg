# -*- coding: utf-8 -*-
"""给 LivingMemory 当卫生层（纯逻辑；挂在哪、怎么核对版本在 modules/lm_mod.py）。

写入前：它总结完一段对话、写进库之前，把总结（summary / persona_summary / canonical_summary / content）
和关键事实（key_facts）洗一道 —— 先去密钥、证件号、银行卡、邮箱（memhyg-17）；拦对人性格 / 态度的判断（转述的评价、
「X 说…」X 说的不是他自己的，按这段聊天的说话人名单认，memhyg-03④）；还写着「明天」的换成日期、正文里的 QQ 号洗掉、
只有一个人在说话时没写是谁的事实补上说话人。只改文字，不改它的结构；洗完空了就退回只洗号码、日期和密钥，绝不交给它一条空记忆。

用户档案（第 7 批，memhyg-01①）：它 2.11 起默认开，总结 JSON 里的 profile_updates 放在 metadata 里（core/processors/
memory_processor_parse.py:411-413），写库时取出来合并进档案、之后每轮都注入。2.15 规整过的每条是
{section, field, value, operation, evidence, confidence}，section 是 basic / preferences / status / task_preferences 之一
（core/managers/profile_manager.py:126-181）。每条：field + value 是对人的判断、像指令的 → 整条丢掉（计 profile_dropped；
本人自述「性格：内向」也会被拦，可以接受的误伤）；value 去密钥、洗号码，status 分区的「明天」换成日期；section、operation、
evidence、confidence 原样；认不出的（不是 dict、分区不认识、值不是字符串）原样放过；operation=remove（从档案里删一项）原样放过：
它不往档案里写东西，值还得跟它存的那份对得上才删得掉。

召回后（默认关）：它注入的那段（<RAG-Faiss-Memory> … </RAG-Faiss-Memory>）按遗忘曲线看每一条：
清楚的照旧；模糊的挪到后面、标「记得不太清」；想不起来的拿掉（他明着问「还记得吗」才留着、标「很模糊」）。
只动这一轮请求里的文字，不碰它的数据库。条目头两种都认（第 7 批）：
  2.9：「记忆 #n / Memory #n (Importance: x), Memory write time: 2026-11-20 13:40」
  2.10 以后：「记忆 #n · 重要性 0.50 · 2026-11-20 13:40 · 话题 …」（它的 core/utils/formatting.py:233-244）
写入时间都是它用 datetime.fromtimestamp 按服务器本地时间写的，照旧用 time.mktime 解析。看不懂格式（它改版了）→ 原样不动；
「有条目头却一条都认不出」由 modules/lm_mod.py 在运行时认出来（entry_lines），只有档案、没有条目的那种块不算改版。"""

import re
import time

from . import dates, hygiene, recall, text

HEADER = "<RAG-Faiss-Memory>"
FOOTER = "</RAG-Faiss-Memory>"
_ENTRY = re.compile(
    r"^(?:记忆 #(?P<n1>\d+) / Memory #(?P=n1) \(Importance: (?P<i1>[0-9.]+)\)"
    r"(?:, Memory write time: (?P<t1>\d{4}-\d{2}-\d{2} \d{2}:\d{2}))?"
    r"|记忆 #(?P<n2>\d+) · 重要性 (?P<i2>[0-9.]+)(?: · (?P<t2>\d{4}-\d{2}-\d{2} \d{2}:\d{2}))?(?: · 话题 [^\n]*)?)[ \t]*$",
    re.M,
)
_HEAD_LIKE = re.compile(r"^[ \t]*(?:记忆|Memory) #\d+", re.M)   # 像条目头的行（不管后面写成什么样）
_SPLIT = re.compile(r"([。！？!?；;\n]|\s\|\s)")
PROFILE_SECTIONS = ("basic", "preferences", "status", "task_preferences")


def _get(m, k, default=None):
    if isinstance(m, dict):
        return m.get(k, default)
    return getattr(m, k, default)


def _msg_text(m):
    c = _get(m, "content", "")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for p in c:
            if isinstance(p, str):
                out.append(p)
            elif isinstance(p, dict) and isinstance(p.get("text"), str):
                out.append(p["text"])
            elif isinstance(getattr(p, "text", None), str):
                out.append(p.text)
        return " ".join(out)
    return str(c or "")


class Window:
    """它要总结的那段消息：谁在说话、每句什么时候说的、跨没跨天"""

    def __init__(self, messages, tz_hours=8, bot_ids=(), now=None):
        self.tz = tz_hours
        self.known = {}      # 说话人（不算机器人）{号: 名字}
        self.msgs = []       # (时间, 文字)
        for m in messages or []:
            role = str(_get(m, "role", "") or "")
            sid = str(_get(m, "sender_id", "") or "")
            name = str(_get(m, "sender_name", "") or "")
            try:
                t = float(_get(m, "timestamp", 0) or 0)
                if t > 1e11:
                    t /= 1000.0
            except (TypeError, ValueError):
                t = 0.0
            if t > 0:
                self.msgs.append((t, _msg_text(m)))
            if role == "assistant" or (bot_ids and sid in bot_ids):
                continue
            if sid and sid not in self.known:
                self.known[sid] = name or ""
        self.last = max((t for t, _ in self.msgs), default=0.0) or float(now or time.time())
        self.multi_day = len({dates.day_of(t, tz_hours) for t, _ in self.msgs}) > 1
        self.names = [n for n in self.known.values() if n]

    def base_for(self, piece):
        """这句话是哪条消息里说的 → (那条的时间, 拿不准)。
        按双字词对上最多的那条算（至少对上 2 个）；对不上、或者对得一样多的几条不在同一天 → 按最后一句的时间，跨了天就标「约」"""
        nset = recall.name_set(self.names)
        q = {t for t in text.terms(piece, self.names) if t not in text.STOP and t not in nset}
        best, cands = 0, []
        for t, body in self.msgs:
            n = len(q & set(text.terms(body, self.names)))
            if n > best:
                best, cands = n, [t]
            elif n == best and n:
                cands.append(t)
        if best >= 2 and len({dates.day_of(t, self.tz) for t in cands}) == 1:
            return max(cands), False
        return self.last, self.multi_day


def _seen(stats, kind, piece):
    """同一句话在 summary / persona_summary / content / key_facts 里各出现一次：统计里只算一次"""
    k = "_" + kind
    stats.setdefault(k, set()).add(text.norm(piece))
    stats[kind] = len(stats[k])


def _clean_piece(s, win, stats, drop_ok=True):
    """一句：先去密钥、证件号、银行卡、邮箱（memhyg-17：以前这一层连密钥都不去）→ 拦判断（转述的评价、「X 说」X 说的不是自己，
    用这段聊天的说话人名单 win.names，memhyg-03④）、像指令的 → 洗号码 → 换日期。drop_ok=False（洗空了退回那一遍）：只洗不拦"""
    s0 = s
    s, ns = text.redact_ex(s)
    if ns:
        _seen(stats, "secret", s0)
    if drop_ok:
        why = hygiene.judge(s, win.names)
        if why or text.is_directive(s):
            _seen(stats, "dropped", s0)
            if why == "hearsay":
                _seen(stats, "hearsay", s0)
            return None
    t, nq = text.scrub_qq(s, win.known)
    if nq:
        _seen(stats, "qq", s0)
    if dates.REL_TIME.search(t):
        base, approx = win.base_for(s)   # 按这句话自己是什么时候说的算，不按这段聊天的最后一句
        t2, _iso, _ap, nd = dates.absolutize(t, base, win.tz, force_approx=approx)
        if nd:
            _seen(stats, "dates", s0)
            # 句子前后的空格别吃掉（「 | 」两边那种）
            lead = t[: len(t) - len(t.lstrip())]
            tail = t[len(t.rstrip()) :]
            t = lead + t2 + tail
    return t


def clean_sentences(s, win, stats, drop_ok=True):
    """一段话按句子过：判断人的那句整句拿掉，其余洗号码、换日期"""
    if not isinstance(s, str) or not s.strip():
        return s
    parts = _SPLIT.split(s)
    out = []
    i = 0
    while i < len(parts):
        piece = parts[i]
        delim = parts[i + 1] if i + 1 < len(parts) else ""
        i += 2
        if not piece.strip():
            out.append(piece + delim)
            continue
        c = _clean_piece(piece, win, stats, drop_ok)
        if c is None:
            continue
        out.append(c + delim)
    res = "".join(out).strip()
    res = re.sub(r"^(?:\s*\|\s*)+|(?:\s*\|\s*)+$", "", res).strip()
    return res


def _profile_one(u, win, stats):
    """一条档案更新 → 洗过的一条 / None（整条丢掉）/ 原样那条（认不出的、remove）"""
    if not isinstance(u, dict):
        return u
    sec = str(u.get("section") or "").strip().casefold()
    field, value = u.get("field"), u.get("value")
    if sec not in PROFILE_SECTIONS or not isinstance(field, str) or not isinstance(value, str):
        return u   # 认不出的原样放过（它写库前自己还会规整一遍，不合规的它自己扔）
    if str(u.get("operation") or "set").strip().casefold() == "remove":
        return u   # 从档案里删一项：不往档案里写东西；值要跟它存的那份一字不差才删得掉，所以不改
    whole = f"{field}：{value}"
    if hygiene.judge(whole, win.names) or text.is_directive(whole):
        stats["profile_dropped"] += 1
        return None
    v, ns = text.redact_ex(value)
    if ns:
        _seen(stats, "secret", whole)
    # 档案的值里认识的号（这段聊天的说话人）直接去掉、不换成他的名字：正文里「10001 说他…」换成「阿木 说他…」主语不丢，
    # 可档案是「字段：值」—— 「QQ号：10009」换成「QQ号：老王」就成了一条胡话，之后每轮都注入（e2e 用假 LivingMemory 测出来的）
    v, nq = text.scrub_qq(v, {u: "" for u in win.known})
    if nq:
        _seen(stats, "qq", whole)
    if sec == "status" and dates.REL_TIME.search(v):
        base, approx = win.base_for(v)   # 按这句话自己是什么时候说的算
        v2, _iso, _ap, nd = dates.absolutize(v, base, win.tz, force_approx=approx)
        if nd:
            _seen(stats, "dates", whole)
            v = v2
    v = v.strip()
    if not v:   # 整个值就是个号码 / 密钥：洗完空了，这条不要了
        stats["profile_dropped"] += 1
        return None
    if v == value:
        return u
    out = dict(u)
    out["value"] = v
    return out


def clean_profile(updates, win, stats):
    """metadata.profile_updates（它的用户档案更新）→ 洗过的列表（结构不变：还是 list，每条还是那几个键）。不是 list → 原样"""
    if not isinstance(updates, list):
        return updates
    stats.setdefault("profile_dropped", 0)
    out = []
    for u in updates:
        c = _profile_one(u, win, stats)
        if c is not None:
            out.append(c)
    return out


def clean_result(result, messages, tz_hours=8, bot_ids=(), now=None):
    """它的 process_conversation 的返回值 (content, metadata, importance) → 洗过的一份（结构不变）+ 统计。
    看不懂（不是三元组、类型不对）→ 原样还回去"""
    stats = {"dropped": 0, "qq": 0, "dates": 0, "speaker": 0}
    if not (isinstance(result, tuple) and len(result) == 3 and isinstance(result[0], str) and isinstance(result[1], dict)):
        return result, None
    content, meta, imp = result
    win = Window(messages, tz_hours, bot_ids, now)
    meta = dict(meta)
    if "profile_updates" in meta:   # 用户档案（2.11 起默认开）：每轮都注入，跟关键事实一样洗
        meta["profile_updates"] = clean_profile(meta["profile_updates"], win, stats)
    facts = meta.get("key_facts")
    if isinstance(facts, list):
        # 名字比之前先去掉符号（「阿木★」和正文里的「阿木」是一个人）；补的时候也用去了符号的
        keys = [hygiene.name_key(n) for n in win.names if hygiene.name_key(n)]
        plain = [hygiene.plain_name(n) or n for n in win.names]
        new = []
        for x in facts:
            if not isinstance(x, str):
                new.append(x)
                continue
            c = _clean_piece(x, win, stats)
            if c is None or not c.strip():
                continue
            c = c.strip()
            # 只有一个人在说话、这条没写是谁的 → 补上说话人（「明天要考试」→「阿木 11-09 要考试」）
            ck = hygiene.name_key(c)
            if len(win.known) == 1 and plain and not any(k in ck for k in keys) and not c.startswith(("我", "机器人")):
                c = f"{plain[0]} {c}"
                stats["speaker"] += 1
            new.append(c)
        meta["key_facts"] = new
    for k in ("persona_summary", "canonical_summary", "summary"):
        if isinstance(meta.get(k), str):
            meta[k] = clean_sentences(meta[k], win, stats)
    new_content = clean_sentences(content, win, stats)
    if len(new_content.strip()) < 2:
        # 洗完整条都没了：退回只洗号码、换日期、去密钥（不拿掉句子）—— 交给它一条空记忆，它会当失败一直重试
        tmp = {"dropped": 0, "qq": 0, "dates": 0, "speaker": 0}
        new_content = clean_sentences(content, win, tmp, drop_ok=False) or text.redact(content)
        stats["fallback"] = 1
    for k in [k for k in stats if k.startswith("_")]:
        stats.pop(k)
    if any(stats.get(k) for k in ("dropped", "qq", "dates", "speaker", "secret", "profile_dropped")):
        meta["fatfish_memhyg"] = {"v": 1, **{k: int(v) for k, v in stats.items()}}
    return (new_content, meta, imp), stats


# ───────── 召回后：按遗忘曲线看它注入的那段 ─────────
def parse_block(s):
    """→ (头, [(条目开头位置, 结束位置, 重要性, 写入时间戳 or None)], 尾开始的位置) 或 None（看不懂）。
    条目头认两种（2.9 的、2.10 以后的）；头（含它 2.11 起放在头里的「用户档案：…」那一行）、尾原样留着"""
    if not isinstance(s, str) or HEADER not in s or FOOTER not in s:
        return None
    ms = list(_ENTRY.finditer(s))
    if not ms:
        return None
    out = []
    for i, m in enumerate(ms):
        start = m.start()
        if i + 1 < len(ms):
            end = ms[i + 1].start()
        else:
            j = s.find("\n\n", m.end())
            k = s.find(FOOTER, m.end())
            end = j if 0 <= j < k else k
        try:
            imp = float(m.group("i1") or m.group("i2"))
        except (TypeError, ValueError):
            imp = 0.5
        wts = None
        when = m.group("t1") or m.group("t2")
        if when:
            try:
                wts = time.mktime(time.strptime(when, "%Y-%m-%d %H:%M"))   # 它按服务器本地时间写的：按本地时间解析才对得上
            except (ValueError, OverflowError):
                wts = None
        out.append((start, end, imp, wts))
    return s[: ms[0].start()], out, out[-1][1]


def entry_lines(s):
    """这段里有几行「像条目头」（「记忆 #n」/「Memory #n」开头，不管后面写成什么样）。
    给 lm_mod 的运行时自检用：有这种行、parse_block 却一条都认不出 = 它的注入格式改了；没有这种行（只有档案的块）不算"""
    if not isinstance(s, str) or HEADER not in s:
        return 0
    return len(_HEAD_LIKE.findall(s))


def taboo_block(s, terms):
    """他明说过别提 / 别叫的（第 8 批，memhyg-C2）：它注入的那段里，正文含禁忌词的条目拿掉；头里（它 2.11 起放「用户档案：…」那几行）
    含禁忌词的那一行也拿掉（头一行「<RAG-Faiss-Memory>」不动：它下一轮靠头尾认出自己的注入）。
    terms：规范化过的禁忌词（recall.taboo_terms；他明着问「还记得吗」时调用方不给他自己的）。
    → (新的文字, 拿掉了几条) / (None, 0)（看不懂格式：原样不动）。条目全拿掉了也留着头尾（不交回一段空的让它当失败）"""
    p = parse_block(s)
    if not p:
        return None, 0
    terms = [t for t in terms or () if t]
    if not terms:
        return s, 0
    head, entries, tail_at = p

    def hit(x):
        nx = text.norm(x)
        return any(t in nx for t in terms)

    hl = head.split("\n")
    keep_head = [ln for ln in hl if HEADER in ln or not ln.strip() or not hit(ln)]
    n = len(hl) - len(keep_head)
    head2 = "\n".join(keep_head)
    kept = []
    for start, end, _imp, _wts in entries:
        chunk = s[start:end].rstrip("\n")
        if hit(chunk):   # 条目头（2.10 以后带「话题 …」）和正文一起看
            n += 1
            continue
        kept.append(chunk)
    if not n:
        return s, 0
    if not kept:
        return head2.rstrip("\n") + "\n\n" + s[tail_at:].lstrip("\n"), n
    return head2 + "\n\n".join(kept) + s[tail_at:], n


def level_of_importance(imp):
    """它的重要性（0~1；老数据有按 0~10 记的，它自己排序时也是大于 1 的当 0~10 看）→ 我们的等级（1~5）"""
    if imp > 1.0:
        imp = imp / 10.0
    for lim, lv in ((0.3, 1), (0.5, 2), (0.7, 3), (0.9, 4)):
        if imp < lim:
            return lv
    return 5


def fade_block(s, curve, seen, query, now, ask=None, gate=2):
    """→ (新的文字 / ""（全拿掉了）/ None（看不懂，原样不动）, 统计)。
    seen：{指纹: {"g": 被加强的倍数, "lr": 上次想起}}（真被聊到的记一笔，下次清晰度从那时算）
    ask=None：从问句里看他是不是在明着问「还记得吗」"""
    p = parse_block(s)
    if not p:
        return None, {}
    ask = recall.asking(query) if ask is None else bool(ask)
    head, entries, tail_at = p
    q = {t for t in text.terms(query) if t not in text.STOP}
    keep_clear, keep_blur = [], []
    st = {"clear": 0, "fuzzy": 0, "faint_dropped": 0, "faint_kept": 0, "reinforced": 0}
    for start, end, imp, wts in entries:
        chunk = s[start:end].rstrip("\n")
        body = chunk.split("\n", 1)[1] if "\n" in chunk else ""
        if wts is None:
            keep_clear.append(chunk)
            st["clear"] += 1
            continue
        fp = text.fingerprint(body[:200])
        rec = seen.get(fp) or {}
        lv = level_of_importance(imp)
        f = {"lvl": lv, "g": float(rec.get("g") or 1.0), "lr": max(float(wts), float(rec.get("lr") or 0))}
        state = curve.state(f, now)
        hit = len(q & set(text.terms(body))) >= gate if q else False
        if state == "faint" and not (ask and hit):
            st["faint_dropped"] += 1
            continue
        if hit and curve.reinforce(f, now):
            seen[fp] = {"g": f["g"], "lr": f["lr"]}
            st["reinforced"] += 1
        if state == "clear":
            keep_clear.append(chunk)
            st["clear"] += 1
        elif state == "fuzzy":
            keep_blur.append(chunk + "\n（清晰度：记得不太清，细节可能不准 —— 系统按遗忘曲线算的）")
            st["fuzzy"] += 1
        else:
            keep_blur.append(chunk + "\n（清晰度：很模糊、只记得个大概 —— 系统按遗忘曲线算的）")
            st["faint_kept"] += 1
    kept = keep_clear + keep_blur
    if not kept:
        return "", st
    return head + "\n\n".join(kept) + s[tail_at:], st
