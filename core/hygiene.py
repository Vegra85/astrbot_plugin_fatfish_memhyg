# -*- coding: utf-8 -*-
"""记忆卫生的几道规则（提炼的提示词里也说了，这里在代码里再拦一道 —— 模型不一定听话）：

- 推断：对人性格 / 态度的判断不记（「他好像不喜欢我」「他是个暴躁的人」）。本人亲口说的算事实（「阿木说他讨厌香菜」
  「阿木说自己性格内向」）；机器人自己的感受也可以记（「阿木那句话让我有点不爽」）。
- 防冒充：群名片 / 昵称像管理员、QQ 号对不上；自称管理员 / 开发者 / 主人，名单里没有他。
- 禁忌：他明说「别提 X」「别叫我 X」才记，按人存。"""

import re
import unicodedata

# ───────── 推断 ─────────
# 这些词出现在判断前面 = 他自己说的（「阿木说他讨厌我」「阿木说自己是急性子」）
_SELF_SAID = re.compile(
    r"说|讲|提到|告诉|表示|承认|自称|说自己|觉得自己|认为自己|吐槽|抱怨|坦白|宣布|声称|自嘲|自我介绍"
)
_ME = r"(?:我|机器人|本机器人)"
# 对「我」的态度；后面跟着「发的 / 做的 / 画…」是喜欢我的东西，不是对我这个人
_ATTITUDE = re.compile(
    r"(?:不喜欢|讨厌|针对|嫌弃|看不起|瞧不起|看不惯|烦|讨好|在意|喜欢|疏远|躲着|防着|敷衍|冷落|无视|排挤|欺负)"
    + _ME
    + r"(?!发|做|写|唱|画|说的|叫|给|拍|的(?:表情|图|画|歌|字|作品|东西|视频|帖|回复|话))"
    + r"|对"
    + _ME
    + r"(?:很|挺|有点|比较|特别|一直)?(?:冷淡|热情|凶|好|差|不满|有意见|有敌意|有好感|不耐烦|爱答不理)"
)
_ADJ = (
    r"内向|外向|暴躁|温柔|善良|靠谱|不靠谱|小气|大方|高冷|傲娇|腹黑|自恋|自卑|敏感|热心|冷漠|冷淡|热情|幽默|无趣|"
    r"难相处|好相处|凶|懒(?!得)|勤快|老实|虚伪|做作|活泼|开朗|孤僻|害羞|固执|倔|强势|佛系|毒舌|粘人|话痨|难搞|可靠|"
    r"聪明|笨|蠢|情绪化|玻璃心|心机|自私|势利|刻薄|阴阳怪气|好色|花心|渣"
)
_LABEL = re.compile(
    r"是(?:个|一个|那种|种|位)(?:很|挺|特别|超|比较|有点)?[^，,。！？!?\s的]{1,8}的人"   # 是个暴躁的人
    r"|是(?:个|一个)(?:老好人|好人|坏人|怪人|烂人|狠人|渣男|渣女|戏精|杠精|绿茶|妈宝)"
    r"|性格|脾气|人品|为人|性子|品行|情商|智商|本性|骨子里"
    r"|(?:很|挺|比较|有点|特别|蛮|太|超|非常)(?:" + _ADJ + r")"
    r"|(?:很|挺|比较|有点|特别|蛮|太|超)(?![想要找希望爱])[^，,。！？!?\s的]{1,8}的人"   # 挺热心的人（「很想找个会做饭的人」不算）
    r"|社恐|社牛|戏精|杠精|普信|中二病|(?<![A-Za-z])[iIeE]人(?![A-Za-z])"
)
_HEDGE = re.compile(r"好像|似乎|看起来|看上去|估计|貌似|显然|应该是|大概是|感觉他|感觉她|一看就")
_MOOD = re.compile(r"不高兴|心情不好|生气|不开心|不爽|难过|烦躁|讨厌|不喜欢|针对|嫌弃|冷淡|有意见|不满|对.{0,4}有意思")


def inferred(text):
    """这条是不是「对人性格 / 态度的判断」（不是本人说的）→ True 就不记"""
    s = str(text or "")
    if not s:
        return False
    for pat in (_ATTITUDE, _LABEL):
        m = pat.search(s)
        if m and not _SELF_SAID.search(s[: m.start()]):
            return True
    h = _HEDGE.search(s)
    if h:
        m = _MOOD.search(s, h.start())
        if m and not _SELF_SAID.search(s[: h.start()]):
            return True
    return False


# ───────── 防冒充 ─────────
_DECOR = re.compile(r"[\s　~～_\-—·•.。|丨/\\\[\]【】()（）「」『』<>《》★☆♪♡❤✨!！?？,，:：;；'\"`]+")
# 冒充常见的前后缀：「管理员老王」「老王本尊」「真·老王」
_AFFIX = re.compile(r"^(?:管理员|管理|群管|群主|官方|本尊|真|正版|本人|大号|小号)+|(?:管理员|管理|群管|群主|官方|本尊|本人|大号|小号|正版)+$")


def name_key(s):
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] in "LN")   # 去掉表情、符号
    return _DECOR.sub("", s)


def plain_name(s):
    """名字去掉表情、符号（「阿木★」→「阿木」），大小写不动"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LN").strip()


def looks_like(name, target):
    """群名片 / 昵称 name 看着像不像 target（管理员的名字）"""
    a, b = name_key(name), name_key(target)
    if not a or not b:
        return False
    if a == b:
        return True
    a2, b2 = _AFFIX.sub("", a) or a, _AFFIX.sub("", b) or b
    a3, b3 = a2.rstrip("0123456789") or a2, b2.rstrip("0123456789") or b2
    if a2 == b2 or a3 == b3:
        return True
    short, long_ = sorted((a3, b3), key=len)
    return len(short) >= 2 and short in long_ and len(short) / len(long_) >= 0.6


def impostor_of(names, uid, protected):
    """这个人（名片 / 昵称 names、QQ 号 uid）像不像受保护的谁 → 那个人的名字 / ""
    protected = {QQ号: [他用过的名字]}；本人（号对得上）不算"""
    uid = str(uid or "")
    for puid, pnames in (protected or {}).items():
        if str(puid) == uid:
            continue
        for pn in pnames or ():
            if any(looks_like(n, pn) for n in names if n):
                return str(pn)
    return ""


_CLAIM = re.compile(
    r"我(?:就|才|可)?是(?:这个群的|这群的|本群的|你的|你)?(?:管理员|群管|群主|开发者|作者|主人|老板|管理)"
    r"|(?:管理员|开发者|主人)(?:是我|就是我)|作为(?:管理员|开发者|你的主人|群主)"
)


def claims_admin(text):
    """自称管理员 / 开发者 / 主人（拿来下指令的常见开头）"""
    return bool(_CLAIM.search(str(text or "")))


# ───────── 禁忌 ─────────
_TABOO_NAME = re.compile(
    r"(?:以后|拜托|求你|请)?(?:别|不要|不准|不许)再?(?:这么|这样)?叫我[「“\"']?([^，,。！？!?~～\s」”\"']{1,12}?)[」”\"']?(?:了|啦|好吗|行吗|可以吗|吧|哦|呀|啊)?(?=$|[，,。！？!?~～\s])"
)
_TABOO_TOPIC = re.compile(
    r"(?:以后|拜托|求你|请)?(?:别|不要|不准|不许)再?(?:跟我|和我|在我面前)?(?:提(?![醒前交高问供出议升示])|聊(?!天))(?:起)?(?:我的)?[「“\"']?([^，,。！？!?~～\s」”\"']{1,14}?)[」”\"']?(?:了|啦|好吗|行吗|可以吗|吧|哦|呀|啊)?(?=$|[，,。！？!?~～\s])"
)
_VAGUE = {"这个", "那个", "这事", "那事", "这件事", "那件事", "它", "他", "她", "这些", "那些", "这", "那", "事", "这种事", "那种事", "了", "啦", "什么", "谁"}


def _clean_what(w):
    w = str(w or "").strip().strip("「」“”\"'")
    w = re.sub(r"(?:的事情?|这件事|那件事|这事|那事)$", "", w)
    return w.strip()


def taboo_of(text):
    """他这句话里有没有明说的禁忌 →（"叫" / "提", X）或 None。没说清是什么（「别提了」「别提他了」）不记"""
    s = str(text or "").strip()
    for kind, pat in (("叫", _TABOO_NAME), ("提", _TABOO_TOPIC)):
        m = pat.search(s)
        if not m:
            continue
        w = _clean_what(m.group(1))
        if w and w not in _VAGUE and not w.startswith(("了", "啦")):
            return kind, w[:12]
    return None
