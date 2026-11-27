# -*- coding: utf-8 -*-
"""文字小工具：双字词（召回用，不靠向量）、洗 QQ 号、去密钥、像指令的话。

为什么用双字词：中文不分词也能比「两句话说的是不是一件事」，装上就能用，不用 embedding 模型、不额外花钱。
为什么人名要先挖掉再切：「阿木说他…」切出来的「木说」不是人名、也不是话题，会被当成证据，
一个人名就把这个人所有的记忆都拉出来。

去密钥（redact，memhyg-17）：私钥、JWT、Bearer、URL 里的账号密码、AWS / Slack / Telegram / GitHub / Google 的令牌、
「密码 / 验证码 / 令牌 / 密钥 是…」；身份证（18 位按 ISO 7064 MOD 11-2 校验位、15 位看出生日期那段，都看省份码）、
银行卡（13～19 位、过了 Luhn、开头像卡号）、邮箱换成占位。校验不过的长数字（订单号、快递单号）不动。
落盘的攒着的聊天（pending.json）、提炼收结果、LivingMemory 卫生层都先过这一道。全是本地正则，不花钱。"""

import datetime as _dt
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

_A = r"(?<![A-Za-z0-9_\-])"   # 英文的词边界：\b 在汉字旁边不算边界（「令牌eyJ…」「密钥sk-…」前面紧挨着汉字）
_SECRET = [
    (re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----"), "[密钥]"),
    (re.compile(_A + r"eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}"), "[密钥]"),              # JWT：eyJ 开头的三段
    (re.compile(r"(?<![A-Za-z0-9])(bearer)\s+[A-Za-z0-9._~+/=\-]{8,}", re.I), r"\1 [密钥]"),                      # Authorization: Bearer …
    (re.compile(r"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]{1,15}://)[^\s/:@]+:[^\s/@]+@"), r"\1[已隐藏]@"),  # URL 里的账号密码
    (re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/_\-]+", re.I), "[密钥]"),                                   # Slack 的 webhook
    (re.compile(_A + r"xox[abposr]-[A-Za-z0-9\-]{10,}"), "[密钥]"),                                                # Slack 令牌
    (re.compile(r"(?<![0-9A-Za-z])[0-9]{8,10}:[A-Za-z0-9_\-]{35}(?![A-Za-z0-9_\-])"), "[密钥]"),                  # Telegram 机器人令牌
    (re.compile(_A + r"(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA|APKA)[A-Z0-9]{16}(?![A-Za-z0-9])"), "[密钥]"),        # AWS 的 key id
    (re.compile(_A + r"AIza[0-9A-Za-z_\-]{35}"), "[密钥]"),                                                          # Google API key
    (re.compile(_A + r"github_pat_[A-Za-z0-9_]{20,}"), "[密钥]"),
    (re.compile(r"(?<![A-Za-z0-9])(?:sk|ak|gh[pousr])[-_][A-Za-z0-9_\-]{12,}"), "[密钥]"),
    (
        re.compile(r"((?:api[_-]?key|token|password|passwd|pwd|secret|cookie|密码|口令)\s*[=:：是为]\s*)(?!\[已隐藏\])\S+", re.I),
        r"\1[已隐藏]",
    ),
    # 「验证码是 8848」「令牌：abcd」「aws_secret_access_key = …」：值得是一串字母数字（「密钥是什么来着」不动）
    (
        re.compile(r"((?:验证码|校验码|动态码|动态密码|短信码|授权码|激活码|令牌|密钥|秘钥|access[_-]?key|secret[_-]?key)\s*(?:是|为|[=:：])?\s*)"
                   r"[A-Za-z0-9][A-Za-z0-9_\-+/=.]{3,}", re.I),
        r"\1[已隐藏]",
    ),
]

# ───────── 证件号、银行卡、邮箱（memhyg-17）：校验对得上才洗，订单号、快递单号不误伤 ─────────
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9\-])")
_ID18 = re.compile(r"(?<![0-9A-Za-z])[1-9][0-9]{16}[0-9Xx](?![0-9A-Za-z])")
_ID15 = re.compile(r"(?<![0-9A-Za-z])[1-9][0-9]{14}(?![0-9A-Za-z])")
_CARD = re.compile(r"(?<![0-9A-Za-z.])[1-9][0-9]{12,18}(?![0-9A-Za-z]|\.[0-9])")
_CARD_GROUPED = re.compile(r"(?<![0-9A-Za-z.])[1-9][0-9]{3}(?:[ \-][0-9]{4}){2,3}(?:[ \-][0-9]{1,4})?(?![0-9A-Za-z]|\.[0-9])")   # 「6222 0212 …」
# 身份证开头两位：省份码（不在这里面的多半不是身份证）
_PROVINCE = frozenset("11 12 13 14 15 21 22 23 31 32 33 34 35 36 37 41 42 43 44 45 46 50 51 52 53 54 61 62 63 64 65 71 81 82 83 91".split())
_W18 = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)   # ISO 7064 MOD 11-2 的权重
_CHECK18 = "10X" + "".join(map(str, range(9, 1, -1)))   # 余数 0~10 对应的校验位「1 0 X 9 8 … 2」（文件里不放 6 位以上的连续数字）


def _birth_ok(y, m, d):
    try:
        return 1900 <= _dt.date(int(y), int(m), int(d)).year <= 2100
    except ValueError:
        return False


def id18_ok(s):
    """18 位身份证：省份码、出生日期、校验位（ISO 7064 MOD 11-2，末位可以是 X）都对得上"""
    s = str(s or "").upper()
    if not re.fullmatch(r"[1-9][0-9]{16}[0-9X]", s) or s[:2] not in _PROVINCE or not _birth_ok(s[6:10], s[10:12], s[12:14]):
        return False
    return _CHECK18[sum(int(c) * w for c, w in zip(s[:17], _W18)) % 11] == s[17]


def id15_ok(s):
    """15 位老身份证（没有校验位）：省份码 + 出生日期那段（19YYMMDD）是真日子"""
    s = str(s or "")
    return bool(re.fullmatch(r"[1-9][0-9]{14}", s)) and s[:2] in _PROVINCE and _birth_ok("19" + s[6:8], s[8:10], s[10:12])


def luhn_ok(digits):
    total = 0
    for i, ch in enumerate(reversed(str(digits or ""))):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return bool(digits) and total % 10 == 0


def card_ok(s):
    """银行卡号：13～19 位、过了 Luhn、开头像卡号（银联 62、Visa 4、万事达 5 / 2221～2720、美国运通 / JCB 3、老卡 9）"""
    d = re.sub(r"[ \-]", "", str(s or ""))
    if not re.fullmatch(r"[0-9]{13,19}", d) or not luhn_ok(d):
        return False
    return d[0] in "34569" or (len(d) == 16 and 2221 <= int(d[:4]) <= 2720)


def scrub_ids(text):
    """邮箱、身份证、银行卡 → 「[邮箱]」「[身份证号]」「[银行卡号]」→ (洗过的, 洗了几处)。
    邮箱最先洗（不然 QQ 邮箱的号码先被当长数字洗掉，只剩个「@qq.com」）"""
    s = str(text or "")
    s, n = _EMAIL.subn("[邮箱]", s)
    for pat, ok, rep in ((_ID18, id18_ok, "[身份证号]"), (_ID15, id15_ok, "[身份证号]"),
                         (_CARD, card_ok, "[银行卡号]"), (_CARD_GROUPED, card_ok, "[银行卡号]")):
        hit = []

        def sub(m, ok=ok, rep=rep, hit=hit):
            if ok(m.group(0)):
                hit.append(1)
                return rep
            return m.group(0)

        s = pat.sub(sub, s)
        n += len(hit)
    return s, n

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


def redact_ex(text):
    """去掉密钥、密码、令牌、验证码，证件号、银行卡、邮箱换成占位 → (洗过的, 洗了几处)"""
    s = str(text or "")
    n = 0
    for pat, rep in _SECRET:
        s, k = pat.subn(rep, s)
        n += k
    s, k = scrub_ids(s)
    return s, n + k


def redact(text):
    """落盘前去掉密钥、密码这类（有人顺手把 key 发在群里），证件号、银行卡、邮箱也换成占位"""
    return redact_ex(text)[0]


def is_directive(text):
    return bool(_DIRECTIVE.search(str(text or "")))


# 「（QQ 10001）」「QQ号是10001」「扣扣：10001」这种明着写的号码
_QQ_LABELED = re.compile(
    r"[（(\[【]?\s*(?:QQ|qq|Qq|qQ|扣扣|企鹅)\s*(?:号码|号)?\s*(?:是|为|:|：)?\s*\d{5,12}\s*[）)\]】]?"
)
_ID_LABELED = re.compile(r"[（(\[【]?\s*(?:ID|id|账号|uid|UID)\s*(?:是|为|:|：)?\s*\d{5,12}\s*[）)\]】]?")
_PAREN_NUM = re.compile(r"[（(\[【]\s*\d{5,12}\s*[）)\]】]")
_LONG_NUM = re.compile(r"(?<![\d.\-:：/])\d{7,12}(?![\d.\-:：/])")   # 手机号、QQ 号这种长串；日期、小数不动
_PHONE86 = re.compile(r"(?<![\d.\-:：/])\+?86[- ]?1[3-9][0-9]{9}(?![\d.\-:：/])")   # 带 +86 的手机号（连着写 13 位，_LONG_NUM 认不出）


def tidy(s):
    s = re.sub(r"[（(]\s*[）)]|【\s*】|\[\s*\]", "", s)
    s = re.sub(r"[ \t　]{2,}", " ", s)
    s = re.sub(r"\s+([，。！？、；：）」』】,.!?;:)])", r"\1", s)
    s = re.sub(r"([，。！？、；：（「『【(])\s+", r"\1", s)
    s = re.sub(r"^[\s，,。、；;：:]+", "", s)
    return s.strip()


def scrub_qq(text, known=None):
    """正文里的 QQ 号洗掉 → (洗过的, 洗了几处)。邮箱、校验对得上的证件号 / 银行卡先换成占位（scrub_ids）。
    known = {QQ号: 名字}：正文里光秃秃写着的认识的号换成他的名字（「10001 说他…」→「阿木 说他…」，主语不丢）"""
    s, n = scrub_ids(text)   # 邮箱、证件号、银行卡先换成占位（QQ 邮箱整个换，不留「@qq.com」；长串不会被下面切碎）
    for pat in (_QQ_LABELED, _ID_LABELED, _PAREN_NUM):
        s, k = pat.subn("", s)
        n += k
    for uid, name in sorted((known or {}).items(), key=lambda kv: -len(str(kv[0]))):
        uid = str(uid)
        if len(uid) < 5 or not uid.isdigit():
            continue
        s, k = re.subn(r"(?<!\d)" + re.escape(uid) + r"(?!\d)", str(name or ""), s)
        n += k
    for pat in (_PHONE86, _LONG_NUM):
        s, k = pat.subn("", s)
        n += k
    return (tidy(s) if n else s), n


def has_qq(text, known=()):
    """（测试 / 自查用）正文里还有没有 QQ 号样子的东西"""
    s = str(text or "")
    if _QQ_LABELED.search(s) or _PAREN_NUM.search(s) or _LONG_NUM.search(s) or _PHONE86.search(s) or _EMAIL.search(s):
        return True
    return any(re.search(r"(?<!\d)" + re.escape(str(u)) + r"(?!\d)", s) for u in known or () if len(str(u)) >= 5)


# ───────── 给人看的地方（日志、面板、事件记录）把正文里的已知名字打码；存档里照存原文 ─────────
NOT_NAMES = {"", "我", "某人", "他", "她", "它"}   # 「我」= 机器人自己；「某人」「他」是我们自己补的占位，不是名字
_LETTER = r"0-9A-Za-z" + _CJK


def mask_one(name):
    """名字只留第一个字加「*」（一个字的名字显示「*」）—— 跟 fishkit 的 mask_name 一样（core 不 import fishkit）"""
    s = re.sub(r"\s+", "", str(name or ""))
    if not s:
        return ""
    return "*" if len(s) <= 1 else s[0] + "*"


def name_pattern(names):
    """已知名字 → 一个正则（长的先配：「阿木木」不会被「阿木」拆开）；没有名字 → None。
    一个字的名字只在前后都不是字母 / 汉字 / 数字时才算（不然名字叫「木」的会把「木头」也打成「*头」）"""
    alts = []
    for n in sorted({re.sub(r"\s+", "", str(x or "")) for x in names or ()} - NOT_NAMES, key=len, reverse=True):
        if not n:
            continue
        e = re.escape(n)
        alts.append(e if len(n) >= 2 else f"(?<![{_LETTER}]){e}(?![{_LETTER}])")
    return re.compile("|".join(alts)) if alts else None


def mask_names(text, names=(), mask=None, pattern=None):
    """正文里出现的已知名字换成打码版：「阿木 喜欢橘猫」→「阿* 喜欢橘猫」。一遍扫完（换过的不会再被短名字换一次）。
    names：已知的名字（说话人、禁忌的人、受保护的人用过的名片）；pattern：name_pattern(names) 的结果（调用方可以缓存）；
    mask：名字 → 打码版，不给用 mask_one。不在名单里的名字照样漏（面板要看原样走「显示完整号码」）"""
    s = str(text or "")
    pat = pattern if pattern is not None else name_pattern(names)
    if pat is None or not s:
        return s
    fn = mask or mask_one
    return pat.sub(lambda m: fn(m.group(0)), s)
