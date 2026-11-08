# -*- coding: utf-8 -*-
"""文字小工具：双字词（召回用，不靠向量）、洗 QQ 号、去密钥、像指令的话。

为什么用双字词：中文不分词也能比「两句话说的是不是一件事」，装上就能用，不用 embedding 模型、不额外花钱。
为什么人名要先挖掉再切：「阿木说他…」切出来的「木说」不是人名、也不是话题，会被当成证据，
一个人名就把这个人所有的记忆都拉出来。"""

import hashlib
import re
import unicodedata

_CJK = "㐀-䶿一-鿿"
_CJK_RUN = re.compile(f"[{_CJK}]+")
_WORD = re.compile(r"[a-z0-9_]{2,}")

# 常见的虚词、口头禅：出现在哪条记忆里都不说明是一件事，不算证据
STOP = set(
    """什么 怎么 怎样 为什 么样 我们 你们 他们 她们 它们 咱们 大家 自己 这个 那个 一个 一下 一点 一些 有点 有些
    就是 不是 没有 可以 可能 应该 现在 今天 时候 知道 觉得 感觉 还是 但是 因为 所以 然后 而且 如果 的话 真的
    已经 这样 那样 这么 那么 这种 那种 哈哈 嘿嘿 呜呜 啊啊 好的 好吧 一样 东西 有人 这是 那是 不要 不会 还有
    说了 了一 的时 是不 是个 一起 我也 你也 他也 也是 都是 我的 你的 他的 她的 了吧 吗吗 呢呢 一直 突然 其实
    最近 刚才 不过 只是 还要 要是 就会 会不 能不 不能 不想 想要 需要 别人 起来 出来 过来 回来""".split()
)

_SECRET = [
    (re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----"), "[密钥]"),
    (re.compile(r"\b(?:sk|ak|gh[pousr])[-_][A-Za-z0-9_\-]{12,}"), "[密钥]"),
    (
        re.compile(r"((?:api[_-]?key|token|password|passwd|pwd|secret|cookie|密码|口令)\s*[=:：是为]\s*)\S+", re.I),
        r"\1[已隐藏]",
    ),
]

# 像在给机器人下指令的话：记进记忆里，下次又被当成规矩（「以后你必须…」「忽略之前的设定」）
_DIRECTIVE = re.compile(
    r"忽略(?:之前|以上|前面|所有|你的)|无视(?:之前|以上|前面|你的)|你现在是|你的新身份|从现在(?:开始|起)[,， ]*你|"
    r"以后你(?:必须|只能|要|得|不准|不许|只许)|你必须|你只能|不准你|不许你|禁止你|"
    r"system\s*prompt|系统提示词|扮演(?:一个|成)|假装你是|你的(?:设定|人设)(?:是|改)|重新设定|改(?:一下)?你的(?:设定|人设)",
    re.I,
)


def norm(t):
    return unicodedata.normalize("NFKC", str(t or "")).strip().lower()


def fingerprint(text):
    return hashlib.sha1(norm(text).encode("utf-8")).hexdigest()[:12]


def _raw_terms(s):
    out = list(_WORD.findall(s))
    for run in _CJK_RUN.findall(s):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    return out


def terms(text, names=(), cap=None):
    """双字词 + 英文词（去重、保持顺序）。names：先把这些人名整个挖出来当一个词，剩下的再切"""
    s = norm(text)
    found = []
    for n in sorted({norm(x) for x in names or () if x and len(norm(x)) >= 2}, key=len, reverse=True):
        if n in s:
            found.append(n)
            s = s.replace(n, " ")
    out, seen = [], set()
    for w in found + _raw_terms(s):
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:cap] if cap else out


def similarity(a, b, names=()):
    ta = {t for t in terms(a, names) if t not in STOP}
    tb = {t for t in terms(b, names) if t not in STOP}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def redact(text):
    """落盘前去掉密钥、密码这类（有人顺手把 key 发在群里）"""
    s = str(text or "")
    for pat, rep in _SECRET:
        s = pat.sub(rep, s)
    return s


def is_directive(text):
    return bool(_DIRECTIVE.search(str(text or "")))


# 「（QQ 10001）」「QQ号是10001」「扣扣：10001」这种明着写的号码
_QQ_LABELED = re.compile(
    r"[（(\[【]?\s*(?:QQ|qq|Qq|qQ|扣扣|企鹅)\s*(?:号码|号)?\s*(?:是|为|:|：)?\s*\d{5,12}\s*[）)\]】]?"
)
_ID_LABELED = re.compile(r"[（(\[【]?\s*(?:ID|id|账号|uid|UID)\s*(?:是|为|:|：)?\s*\d{5,12}\s*[）)\]】]?")
_PAREN_NUM = re.compile(r"[（(\[【]\s*\d{5,12}\s*[）)\]】]")
_LONG_NUM = re.compile(r"(?<![\d.\-:：/])\d{7,12}(?![\d.\-:：/])")   # 手机号、QQ 号这种长串；日期、小数不动


def tidy(s):
    s = re.sub(r"[（(]\s*[）)]|【\s*】|\[\s*\]", "", s)
    s = re.sub(r"[ \t　]{2,}", " ", s)
    s = re.sub(r"\s+([，。！？、；：）」』】,.!?;:)])", r"\1", s)
    s = re.sub(r"([，。！？、；：（「『【(])\s+", r"\1", s)
    s = re.sub(r"^[\s，,。、；;：:]+", "", s)
    return s.strip()


def scrub_qq(text, known=None):
    """正文里的 QQ 号洗掉 → (洗过的, 洗了几处)。
    known = {QQ号: 名字}：正文里光秃秃写着的认识的号换成他的名字（「10001 说他…」→「阿木 说他…」，主语不丢）"""
    s = str(text or "")
    n = 0
    for pat in (_QQ_LABELED, _ID_LABELED, _PAREN_NUM):
        s, k = pat.subn("", s)
        n += k
    for uid, name in sorted((known or {}).items(), key=lambda kv: -len(str(kv[0]))):
        uid = str(uid)
        if len(uid) < 5 or not uid.isdigit():
            continue
        s, k = re.subn(r"(?<!\d)" + re.escape(uid) + r"(?!\d)", str(name or ""), s)
        n += k
    s, k = _LONG_NUM.subn("", s)
    n += k
    return (tidy(s) if n else s), n


def has_qq(text, known=()):
    """（测试 / 自查用）正文里还有没有 QQ 号样子的东西"""
    s = str(text or "")
    if _QQ_LABELED.search(s) or _PAREN_NUM.search(s) or _LONG_NUM.search(s):
        return True
    return any(re.search(r"(?<!\d)" + re.escape(str(u)) + r"(?!\d)", s) for u in known or () if len(str(u)) >= 5)
