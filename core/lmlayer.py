# -*- coding: utf-8 -*-
"""给 LivingMemory 当卫生层（纯逻辑；挂在哪、怎么核对版本在 modules/lm_mod.py）。

写入前：它总结完一段对话、写进库之前，把总结（summary / persona_summary / canonical_summary / content）
和关键事实（key_facts）洗一道 —— 拦对人性格 / 态度的判断、还写着「明天」的换成日期、正文里的 QQ 号洗掉、
只有一个人在说话时没写是谁的事实补上说话人。只改文字，不改它的结构；洗完空了就退回只洗号码和日期，绝不交给它一条空记忆。

召回后（默认关）：它注入的那段（<RAG-Faiss-Memory> … </RAG-Faiss-Memory>）按遗忘曲线看每一条：
清楚的照旧；模糊的挪到后面、标「记得不太清」；想不起来的拿掉（他明着问「还记得吗」才留着、标「很模糊」）。
只动这一轮请求里的文字，不碰它的数据库。看不懂格式（它改版了）→ 原样不动。"""

import re
import time

from . import dates, hygiene, recall, text

HEADER = "<RAG-Faiss-Memory>"
FOOTER = "</RAG-Faiss-Memory>"
_ENTRY = re.compile(
    r"^记忆 #(\d+) / Memory #\1 \(Importance: ([0-9.]+)\)(?:, Memory write time: (\d{4}-\d{2}-\d{2} \d{2}:\d{2}))?[ \t]*$",
    re.M,
)
_SPLIT = re.compile(r"([。！？!?；;\n]|\s\|\s)")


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
    if drop_ok and (hygiene.inferred(s) or text.is_directive(s)):
        _seen(stats, "dropped", s)
        return None
    t, nq = text.scrub_qq(s, win.known)
    if nq:
        _seen(stats, "qq", s)
    if dates.REL_TIME.search(t):
        base, approx = win.base_for(s)   # 按这句话自己是什么时候说的算，不按这段聊天的最后一句
        t2, _iso, _ap, nd = dates.absolutize(t, base, win.tz, force_approx=approx)
        if nd:
            _seen(stats, "dates", s)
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


def clean_result(result, messages, tz_hours=8, bot_ids=(), now=None):
    """它的 process_conversation 的返回值 (content, metadata, importance) → 洗过的一份（结构不变）+ 统计。
    看不懂（不是三元组、类型不对）→ 原样还回去"""
    stats = {"dropped": 0, "qq": 0, "dates": 0, "speaker": 0}
    if not (isinstance(result, tuple) and len(result) == 3 and isinstance(result[0], str) and isinstance(result[1], dict)):
        return result, None
    content, meta, imp = result
    win = Window(messages, tz_hours, bot_ids, now)
    meta = dict(meta)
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
        # 洗完整条都没了：退回只洗号码、换日期（不拿掉句子）—— 交给它一条空记忆，它会当失败一直重试
        tmp = {"dropped": 0, "qq": 0, "dates": 0, "speaker": 0}
        new_content = clean_sentences(content, win, tmp, drop_ok=False) or content
        stats["fallback"] = 1
    for k in [k for k in stats if k.startswith("_")]:
        stats.pop(k)
    if any(stats.get(k) for k in ("dropped", "qq", "dates", "speaker")):
        meta["fatfish_memhyg"] = {"v": 1, **{k: int(v) for k, v in stats.items()}}
    return (new_content, meta, imp), stats


# ───────── 召回后：按遗忘曲线看它注入的那段 ─────────
def parse_block(s):
    """→ (头, [(条目开头位置, 结束位置, 重要性, 写入时间戳 or None)], 尾开始的位置) 或 None（看不懂）"""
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
            imp = float(m.group(2))
        except ValueError:
            imp = 0.5
        wts = None
        if m.group(3):
            try:
                wts = time.mktime(time.strptime(m.group(3), "%Y-%m-%d %H:%M"))
            except (ValueError, OverflowError):
                wts = None
        out.append((start, end, imp, wts))
    return s[: ms[0].start()], out, out[-1][1]


def level_of_importance(imp):
    """它的重要性（0~1）→ 我们的等级（1~5）"""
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
