# -*- coding: utf-8 -*-
"""记忆卫生的几道规则（提炼的提示词里也说了，这里在代码里再拦一道 —— 模型不一定听话）：

- 推断：对人性格 / 态度的判断不记（「他好像不喜欢我」「他是个暴躁的人」）。本人亲口说的算事实（「阿木说他讨厌香菜」
  「阿木说自己性格内向」）；机器人自己的感受也可以记（「阿木那句话让我有点不爽」）。
- 转述（第 5 批，memhyg-03）：判断出现在「都说 / 听说 / 据说 / 他们说 / 传言…」后面 = 别人的评价转过来的，不记（hearsay）；
  只管判断：「听说阿木要结婚了」这种转述的事实不在这一条里拦。「X 说…」只有 X 就是被评价的那个人才算本人说的
  （「小橙说阿木很小气」不记；要名字表 names，不给时 inferred() 跟以前一模一样）。
- 出处分句复核（memhyg-03③、C3②）：拿出处行（真人说的那几行）里跟正文双字词重合最多的那个分句再看一遍 ——
  原话是对别人的判断、正文也还带着这个判断 → 不记（模型把「我觉得阿木挺小气的」写成「阿木小气」也拦得住）；
  原话是说话人用第一人称说自己（「我性格比较内向」）→ 正文写成「阿木性格内向」也算本人说的。
  不用「前面补一句某某说」的写法：那样「我觉得阿木挺小气的」也会被当成本人说的。
- 玩笑 / 假设（memhyg-C3）：出处分句带「开玩笑 / 骗你的 / bushi / 狗头」、梦里 / 游戏里 / 小说里 / 角色扮演里的事、
  「如果我是… / 要是我…就」→ 不记（joke）。标记一律用短语（「游戏里」不是「游戏」，「梦到」不是「梦」）。
- 对不上原话（memhyg-C3③，只计数不拦）：正文去掉人名、日期、虚词以后，至少 2 个双字词得在原话里（grounded）。
- 防冒充：群名片 / 昵称像管理员、QQ 号对不上；自称管理员 / 开发者 / 主人，名单里没有他。
- 禁忌：他明说「别提 X」「别叫我 X」才记，按人存。
- 明说「记住 / 你记错了」（第 6 批，memhyg-02，explicit_of）：引号以外说了「记住 / 记一下 / 帮我记 / 别忘了 / 不要忘记」
  或者纠正（「你记错了 / 不对，是… / 其实是 / 纠正一下」，CORRECT 这张表第 8 批认反应时共用）、又不是问句 / 反问 →
  调用方把这个会话标「急」，停一会儿就提炼（不等攒够轮数）。只决定「早点整理」，不直接写记忆：误认了也只是早调一次模型。
全是本地规则，不调模型。"""

import functools
import re
import string
import unicodedata

from . import text as _tx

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


def inferred(text, names=None):
    """这条是不是「对人性格 / 态度的判断」（不是本人说的）→ True 就不记。
    names=None：跟以前一模一样（判断前面有个「说」就算本人说的）；给了名字表 → 走 judge()（转述、「X 说」的 X 是不是本人）"""
    if names is not None:
        return bool(judge(text, names))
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


# ═════════ 第 5 批：转述、更多判断的说法、出处分句复核、玩笑 / 假设、对不上原话 ═════════
# 转述标记：判断出现在这些词后面 = 别人的评价转过来的（「群友都说阿木很小气」「听说阿木脾气很差」「他们说老王人品不行」）
_HEARSAY = re.compile(
    r"(?:大家|别人|有人|他们|她们|人家|群里|群友|网上|外面|好多人|很多人|不少人|其他人|旁人|朋友们|同学们|同事们)"
    r"(?:都|也|还|总|老|一直)?(?:在)?(?:说|讲|传|议论|评价|觉得|认为)"
    r"|听(?:人|别人|大家|他们|她们|群友|朋友|同学|同事)?说|据说|据传|传言|传闻|听闻|(?<![我你他她])都(?:在)?(?:说|传)"
)
# 「X 说 / 承认 / 觉得自己…」：比 _SELF_SAID 严一点 ——「说话 / 小说 / 说明 / 说不定」里的「说」不算有人说
_SAY = re.compile(
    r"(?<![小听据传])说(?!话|明|服|法|不定|实话|白了|好了|起来|笑|唱)|讲(?!话|课|座|究|理)|提到|告诉|表示|承认|自称|吐槽|抱怨|坦白|"
    r"宣布|声称|自嘲|自我介绍|觉得自己|认为自己"
)
# 更多说人的形容词（_ADJ 之外；只在 judge() 里用，inferred() 不给名字时不变）
_ADJ_MORE = (
    r"抠门|抠搜|吝啬|小心眼|心眼小|记仇|斤斤计较|小肚鸡肠|小家子气|自大|傲慢|狂妄|嚣张|势利眼|没礼貌|没素质|没教养|"
    r"虚荣|拜金|矫情|磨叽|墨迹|啰嗦|唠叨|大嘴巴|嘴碎|靠不住|不负责任|没心没肺|冷血|好面子|爱面子|死要面子|爱炫耀|爱显摆|"
    r"胆小|懦弱|霸道|粗心|马虎|大大咧咧|稳重|幼稚|圆滑|世故|油腻|猥琐|烦人|讨人厌|难伺候|事儿多|鸡贼|高傲|清高|冷酷|"
    r"不讲理|没良心|欠揍|欠打|怂|抠"
)
_ADJ_ALL = _ADJ.replace("老实", "老实(?!交代|说|讲)") + "|" + _ADJ_MORE   # 「老实交代了」「老实说」不是说人老实
_DEG = r"(?:很|挺|比较|有点儿?|有些|特别|蛮|太|超|非常|十分|相当|真的?|贼|特|巨|好(?!好)|老|可|过于|越来越|实在|确实)"
_LABEL2 = re.compile(_DEG + r"(?:不太|不)?(?P<adj>" + _ADJ_ALL + r")(?!地|说)")   # 「真小气」「贼抠门」「特别记仇」
# 给人贴的标签（「是个铁公鸡」「就是个白眼狼」）：_LABEL 那几个之外的
_LABEL_NOUN = re.compile(
    r"(?:是|就是|真是|简直是|就一)(?:个|一个)?(?P<adj>铁公鸡|白眼狼|吝啬鬼|胆小鬼|马屁精|事儿精|老油条|老狐狸|伪君子|小人(?![物书儿国])|笑面虎|"
    r"墙头草|老实人|热心肠|直肠子|大好人|烂好人|中央空调|海王|舔狗|守财奴|小气鬼|懒鬼|懒虫|笨蛋|傻子|蠢货)"
)
# 「名字 / 他 / 她 +（这人、平时、说话、真…）+ 形容词」：「阿木小气」「老王说话阴阳怪气」——没有「很 / 挺」也算（要名字表）
_INFIX = (
    r"这人|这个人|那人|那个人|为人|做人|做事|说话|平时|平常|一直|总是|老是|向来|本来就?|其实|确实|也|都|还|就是个?|是真的?|是一个|是个|是|真的?|"
    r"太|贼|好|特|巨|挺|很|特别|有点儿?|有些|比较|非常|超|蛮|看着|看起来|显得|不太|不|没那么|一点都不|一点也不|有时候|偶尔"
)
_PRON = r"我们|你们|他们|她们|咱们|大家|别人|人家|自己|本人|我|俺|咱|你|您|他|她"
_FIRST = frozenset({"我", "俺", "咱", "本人", "自己"})                       # 第一人称（出处行里 =「说话人自己」）
_OTHERS = frozenset({"我们", "你们", "他们", "她们", "咱们", "大家", "别人", "人家", "你", "您"})
_NOT_NAME = frozenset({"某人", "机器人", "本机器人", "大家", "别人", "他们", "她们", "自己", "本人"})
_KEYWORD = frozenset({"性格", "脾气", "人品", "为人", "性子", "品行", "情商", "智商", "本性", "骨子里"})
_KEY_TAIL = re.compile(r"[^，,。！？!?；;\s但可却而又也还就]{0,4}")   # 「性格」后面那几个字（「性格比较内向」）
# 「我妈 / 我同事 / 我的猫 很…」：第一人称后面跟着的是别人（别的东西），说的不是他自己
_POSS = re.compile(
    r"的|家|妈|爸|老婆|老公|媳妇|对象|男朋友|女朋友|男票|女票|前任|同事|室友|同学|朋友|老板|领导|上司|老师|儿子|女儿|闺女|孩子|"
    r"哥|姐|弟|妹|爷爷|奶奶|外公|外婆|舅|姑|叔|阿姨|邻居|宝宝|猫|狗"
)
_STRIP = re.compile(r"的人|是一个|是个|一个|那种|很|挺|比较|有点儿?|有些|特别|蛮|太|超|非常|十分|相当|真的?|贼|巨|过于|越来越|实在|确实|的")

# 玩笑、反话（只看出处分句和紧跟着的那一句；「没开玩笑」「不是骗你的」不算）
_JOKE = re.compile(
    r"(?<!没)(?<!没有)(?<!不是)(?<!不是在)(?<!没在)(?<!别)(?<!不)开(?:个|了个)?玩笑|(?<!不是)(?<!没)说着玩|闹着玩|逗你(?:的|玩|呢)"
    r"|(?<!不是)(?<!没)骗你(?:的|哒|呢|啦)|(?<![A-Za-z])bushi(?![A-Za-z])|[（(]\s*不是\s*[)）]|狗头(?!军师)|(?<![A-Za-z])doge(?![A-Za-z])"
    r"|[（(]\s*雾\s*[)）]|[\[【]\s*(?:滑稽|狗头)\s*[\]】]|手动滑稽",
    re.I,
)
# 虚构：梦里、游戏 / 副本 / 小说 / 剧本里、角色扮演（短语：「游戏公司」「梦想」「coser」都不算）
_FICTION = re.compile(
    r"梦到|梦见|梦里|做了?(?:一个|个|一场|场)?(?:[美噩怪好春]|白日)?梦(?!想)|游戏里|副本里|小说里|剧本里|剧情里|设定里|角色扮演|扮演"
    r"|(?<![A-Za-z])rp(?![A-Za-z]|爆|值|好|差|低|高|不|太|有|没)|(?<![A-Za-z])cos(?:play)?(?![A-Za-z])",
    re.I,
)
# 跟在一句话后面、说「上一句是在哪儿发生的」的框（「…，在梦里」「…（游戏里）」）；「一直在做噩梦」这种是真事，不算
_FRAME = re.compile(r"梦里|游戏里|副本里|小说里|剧本里|剧情里|设定里|角色扮演|(?<![A-Za-z])rp(?![A-Za-z])", re.I)
# 假设：「假如 / 如果我是 / 要是我…就」；「主要是」里的「要是」不算
_HYPO = re.compile(
    r"假如|假设(?!检验|性)|倘若|如果我是|要是我是|(?<!主)要是我.{0,15}?就|如果.{0,15}?就|如果.{0,20}?的话|(?<!主)要是.{0,20}?的话|要不是.{0,15}?就"
)
_COND = re.compile(r"\s*(?:如果|假如|假设|倘若|万一|要不是|若是|如若|要是)")   # 分句开头就是「如果…」：同一句后面的分句都是假设
_CLAUSE_CUT = re.compile(r"[，,。！？!?；;\n～~…]+")
_SENT_END = re.compile(r"[。！？!?\n]")


def _nm(names):
    """名字表 → 排好序的元组（两个字以上，代词、「某人」不算）；None = 没给（不查「X 说…」，不认「阿木小气」这种）"""
    if names is None:
        return None
    out = set()
    for n in names:
        n = re.sub(r"\s+", "", str(n or ""))
        if len(n) >= 2 and n not in _NOT_NAME and not n.isdigit():
            out.add(n)
    return tuple(sorted(out))


@functools.lru_cache(maxsize=32)
def _ref_re(names):
    """提到人的地方：名字（长的先配）+ 代词"""
    return re.compile("|".join([re.escape(n) for n in sorted(names or (), key=len, reverse=True)] + [_PRON]))


@functools.lru_cache(maxsize=32)
def _guess_re(names):
    """「觉得 / 感觉 / 我猜 / 估计 + 名字 / 他 / 她」：后面跟着心情（「我觉得老王最近心情不好」）= 猜别人的心情"""
    who = "|".join([re.escape(n) for n in sorted(names or (), key=len, reverse=True)] + ["他", "她"])
    return re.compile(r"(?:觉得|感觉|我看|看样子|我猜|猜|估计|怀疑)\s*(?:" + who + ")")


@functools.lru_cache(maxsize=32)
def _named_re(names):
    who = "|".join([re.escape(n) for n in sorted(names or (), key=len, reverse=True)] + ["他", "她"])
    return re.compile("(?:" + who + r")\s*(?:(?:" + _INFIX + r")\s*){0,3}(?P<adj>" + _ADJ_ALL + ")(?!地|说)")   # 「阿木 小气」名字后面带空格也算


def _refs(s, nm):
    return [m.group(0) for m in _ref_re(nm or ()).finditer(s)]


def _last(pat, s):
    m = None
    for m in pat.finditer(s):
        pass
    return m


def _last_ref(s, nm):
    r = _refs(s, nm)
    return r[-1] if r else ""


def _subject(s, nm):
    """判断前面最后提到的那个名字（「在说谁」）；没提名字 → 空的"""
    r = [x for x in _refs(s, nm) if x not in _FIRST and x not in _OTHERS and x not in ("他", "她")]
    return r[-1] if r else ""


def _spans(s, nm):
    """一句话里每处「判断」→ [(anchor, c0, c1)]：anchor 往前找「听说 / X 说」；c0~c1 是判断那几个字（往前看是在说谁）"""
    out = []
    for pat in (_ATTITUDE, _LABEL):
        for m in pat.finditer(s):
            out.append((m.start(), m.start(), m.end()))
    for pat in (_LABEL2, _LABEL_NOUN):
        for m in pat.finditer(s):
            out.append((m.start(), m.start("adj"), m.end("adj")))
    if nm is not None:
        for m in _named_re(nm).finditer(s):
            out.append((m.start(), m.start("adj"), m.end("adj")))
    hedges = list(_HEDGE.finditer(s)) + (list(_guess_re(nm).finditer(s)) if nm is not None else [])
    for h in hedges:
        m = _MOOD.search(s, h.start())
        if m:
            out.append((h.start(), m.start(), m.end()))
    return out


def _someone_else(seg, x, nm):
    """「X 说」到判断之间提到了别人（另一个名字、他们 / 大家 / 你）→ 说的不是 X 自己。
    单数的「他 / 她」「自己」「我」不算别人（「阿木说他讨厌我」「小橙说她是个急性子」）"""
    for r in _refs(seg, nm):
        if r in _OTHERS:
            return True
        if r not in _FIRST and r not in ("他", "她") and r != x:
            return True
    return False


def _fact_kinds(s, nm):
    """模型写的正文（「我」= 机器人）里每处判断 → [(kind, 在说谁)]：hearsay 转述的 / inferred 推断 / ok 本人说的"""
    out = []
    for anchor, c0, _c1 in _spans(s, nm):
        before = s[:anchor]
        if _HEARSAY.search(before):
            out.append(("hearsay", ""))
            continue
        say = _last(_SAY, before)
        if say is None:
            out.append(("inferred", _subject(s[:c0], nm)))
        elif nm is not None and _someone_else(s[say.end():c0], _last_ref(s[: say.start()], nm), nm):
            out.append(("hearsay", ""))   # 「小橙说阿木很小气」：小橙说的不是她自己
        else:
            out.append(("ok", ""))
    return out


def _worst(kinds):
    kinds = set(kinds)
    return "hearsay" if "hearsay" in kinds else ("inferred" if "inferred" in kinds else "")


def judge(text, names=None):
    """这句（模型写的正文，「我」= 机器人）是不是对人性格 / 态度的判断 →
    空的（不是，或者是本人说的）/ "hearsay"（转述的评价）/ "inferred"（推断）。
    比 inferred() 多认：都说 / 听说 / 据说…（转述）、「真小气」「贼抠门」、更多形容词（抠门、记仇、矫情…）、
    「说话 / 小说 / 说明」里的「说」不当成有人说；给了 names 还认「阿木小气」「老王说话阴阳怪气」（没有「很 / 挺」）
    和「X 说…」的 X 是不是被评价的那个人（「小橙说阿木很小气」→ 转述）"""
    return _worst(k for k, _ in _fact_kinds(str(text or ""), _nm(names)))


def clauses(s):
    """一段原话切成分句 → [(分句, 第几句话)]：逗号、句号、问号、分号、波浪号、换行都切；句号 / 问号 / 叹号 / 换行算一句话完了。
    括号里的（「（bushi）」）跟着前面那个分句"""
    s = str(s or "")
    out, sent, pos = [], 0, 0
    for m in _CLAUSE_CUT.finditer(s):
        piece = s[pos:m.start()].strip()
        if piece:
            out.append((piece, sent))
        if _SENT_END.search(m.group(0)):
            sent += 1
        pos = m.end()
    piece = s[pos:].strip()
    if piece:
        out.append((piece, sent))
    return out


def _content(s, nm):
    """拿来比「是不是一件事」的词：双字词 / 英文词，去掉人名、虚词、纯数字（日期）"""
    names = {_tx.norm(n) for n in nm or ()}
    return {t for t in _tx.terms(s, nm or ()) if len(t) >= 2 and t not in _tx.STOP and t not in names and not t.isdigit()}


def _core_terms(c, c0, c1):
    """判断那几个字（去掉「很 / 挺 / 是个…的人」）→ 拿去正文里找的词；「性格 / 脾气」带上后面几个字（「性格比较内向」）"""
    seg = c[c0:c1]
    if seg in _KEYWORD:
        seg += _KEY_TAIL.match(c, c1).group(0)
    seg = _STRIP.sub("", seg)
    terms = [t for t in _tx.terms(seg) if t not in _tx.STOP]
    return terms or ([seg] if seg else [])


def _carried(fact, terms):
    """正文里还带着这个判断（原话「挺小气」、正文「小气」）"""
    f = _tx.norm(fact)
    return any(_tx.norm(t) in f for t in terms if t)


def _clause_kinds(c, nm, speaker=""):
    """出处分句（真人说的，「我」= 说话人）里每处判断 → [(kind, 判断的词)]：
    self 说话人说自己（「我性格比较内向」；用自己名字说自己也算；「我妈 / 我同事 / 我的猫 很…」不算）/
    said 「X 说…」X 说的是他自己（转了一手：不拦，也不算自述）/ hearsay 转述的评价 /
    inferred 说话人对别人的判断（「我觉得阿木挺小气的」；没说是谁的也算这个 —— 拿不准）"""
    first = set(_FIRST)
    sp = name_key(speaker)
    if sp:
        first.add(sp)   # 用自己的名字说自己（「阿木★」跟正文里的「阿木」按去掉符号的比）
    out = []
    for anchor, c0, c1 in _spans(c, nm):
        before = c[:anchor]
        core = _core_terms(c, c0, c1)
        if _HEARSAY.search(before):
            out.append(("hearsay", core))
            continue
        say = _last(_SAY, before)
        if say is not None:
            x = _last_ref(c[: say.start()], nm)
            if _someone_else(c[say.end():c0], x, nm):
                out.append(("hearsay", core))
            else:
                out.append(("self" if (x in _FIRST or name_key(x) in first) else "said", core))
            continue
        rs = list(_ref_re(nm or ()).finditer(c[:c0]))
        mine = bool(rs) and all(r.group(0) in _FIRST or name_key(r.group(0)) in first for r in rs) and not _POSS.match(c, rs[-1].end(), c0)
        out.append(("self" if mine else "inferred", core))
    return out


def _marked(s):
    return bool(_JOKE.search(s) or _FICTION.search(s) or _HYPO.search(s))


def _mostly(c, pat):
    """这个分句基本上就是一个标记（「开玩笑的」「（bushi）」「骗你的哈哈」「在梦里」）：拿掉标记和标点，剩下不到 5 个字"""
    if not pat.search(c):
        return False
    return len(re.sub(r"[\W_]+", "", pat.sub("", c))) <= 4


def _joke_at(cl, j):
    """第 j 个分句是不是玩笑 / 梦 / 游戏 / 假设：
    这个分句自己带标记；紧跟着的那个分句基本就是个标记（「…，骗你的」「…（bushi）」「…，在梦里」）；
    同一句话里前面的分句是梦 / 游戏 / 假设的框（「在梦里，我…」「如果我是秦始皇，我就…」）。
    前面说「开玩笑的 / 逗你的」、后面说真事的（「逗你的，我根本没养猫」）不算"""
    c, sent = cl[j]
    if _marked(c):
        return True
    if j + 1 < len(cl) and (_mostly(cl[j + 1][0], _JOKE) or _mostly(cl[j + 1][0], _FRAME)):
        return True
    for k in range(j - 1, -1, -1):
        pc, ps = cl[k]
        if ps != sent:
            break
        if _FICTION.search(pc) or _HYPO.search(pc) or _COND.match(pc):
            return True
    return False


def _best(fact, sources, nm):
    """出处行里跟正文双字词重合最多的分句（一样多的都要）→ [(说话人, 那一行的分句们, 第几个)]；一个都对不上 → []"""
    want = _content(fact, nm)
    best, hits = 0, []
    if not want:
        return hits
    for speaker, line in sources:
        cl = clauses(line)
        for j, (c, _sent) in enumerate(cl):
            n = len(want & set(_tx.terms(c, nm or ())))
            if n > best:
                best, hits = n, [(speaker, cl, j)]
            elif n and n == best:
                hits.append((speaker, cl, j))
    return hits


def verdict(fact, sources=None, names=None):
    """一条要记的事实过这几道规则 → 原因：空的 = 能记 / "joke" 玩笑、梦、游戏、假设 / "hearsay" 转述的评价 / "inferred" 推断。
    fact：模型写的正文（洗过号码、换过日期）；sources：出处行 [(说话人名字, 原话)]（真人说的那几行，不含机器人自己的、别家机器人的），
    不给 = 只看正文；names：在场的名字（「X 说…」的 X 是不是被评价的那个人、「阿木小气」这种要用）。
    顺序：正文带玩笑 / 假设的标记 → 出处分句（和前后的框）是玩笑 / 假设 → 转述（正文的、出处分句的）→ 出处分句是对别人的判断、正文还带着
    → 正文是判断：出处分句是说话人说自己（同一个判断、正文说的也是他）才放，不然拦"""
    s = str(fact or "")
    src = [(str(sp or ""), str(t or "")) for sp, t in (sources or ()) if str(t or "").strip()]
    nm = _nm(names)
    if nm:   # 名字表只留这几句里真出现了的（店里几千个名字也不拖慢）
        pool = s + "\n" + "\n".join(t for _, t in src)
        nm = tuple(n for n in nm if n in pool)
    if _marked(s):
        return "joke"
    fks = _fact_kinds(s, nm)
    kt = _worst(k for k, _ in fks)
    if not src:
        return kt
    hits = _best(s, src, nm)
    if hits:
        if any(_joke_at(cl, j) for _, cl, j in hits):
            return "joke"
    elif any(_marked(t) for _, t in src):
        return "joke"   # 正文跟哪个分句都对不上（「我是你爹（bushi）」→「小美是机器人的爹」）：出处里带玩笑 / 假设的标记就不记
    kinds, selfers = set(), set()
    for speaker, cl, j in hits:
        for k, core in _clause_kinds(cl[j][0], nm, speaker):
            if _carried(s, core):
                kinds.add(k)
                if k == "self":
                    selfers.add(name_key(speaker))
    if kt == "hearsay" or "hearsay" in kinds:
        return "hearsay"
    if "inferred" in kinds:
        return "inferred"
    if kt == "inferred":
        about = {name_key(w) for k, w in fks if k == "inferred"}
        if "self" in kinds and about and "" not in about and about <= selfers:
            return ""   # 「我性格比较内向」→「阿木性格内向」：本人用第一人称说自己
        return "inferred"
    return ""


def grounded(fact, texts, names=None):
    """正文对不对得上原话（memhyg-C3③，只计数不拦）：去掉人名、日期、虚词以后的双字词，至少 2 个（正文统共不到 2 个就全部）在原话里"""
    texts = [str(t or "") for t in texts or ()]
    nm = _nm(names)
    if nm:   # 只留真出现了的名字（跟 verdict 一样，名字表很长也不拖慢）
        pool = str(fact or "") + "\n" + "\n".join(texts)
        nm = tuple(n for n in nm if n in pool)
    want = _content(str(fact or ""), nm)
    if not want:
        return True
    have = set()
    for t in texts:
        have.update(_tx.terms(t, nm or ()))
    return len(want & have) >= min(2, len(want))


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
    a3, b3 = a2.rstrip(string.digits) or a2, b2.rstrip(string.digits) or b2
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
    r"(?:以后|拜托|求你|请)?(?:别|不要|不准|不许)再?(?:跟我|和我|在我面前)?(?:提(?![醒交高问供出议升示]|前(?!任))|聊(?!天))(?:起)?(?:我的)?[「“\"']?([^，,。！？!?~～\s」”\"']{1,14}?)[」”\"']?(?:了|啦|好吗|行吗|可以吗|吧|哦|呀|啊)?(?=$|[，,。！？!?~～\s])"
)
_VAGUE = {"这个", "那个", "这事", "那事", "这件事", "那件事", "它", "他", "她", "这些", "那些", "这", "那", "事", "这种事", "那种事", "了", "啦", "什么", "谁"}


def _clean_what(w):
    w = str(w or "").strip().strip("「」“”\"'")
    w = re.sub(r"(?:的事情?|这件事|那件事|这事|那事)$", "", w)
    return w.strip()


def taboo_of(text):
    """他这句话里有没有明说的禁忌 →（"叫" / "提", X）或 None。没说清是什么（「别提了」「别提他了」）不记。
    「提前 / 提醒 / 提交…」里的「提」不算；「别提前任了」是「提 + 前任」（第 8 批补上：以前当成「提前」漏掉了）"""
    s = str(text or "").strip()
    for kind, pat in (("叫", _TABOO_NAME), ("提", _TABOO_TOPIC)):
        m = pat.search(s)
        if not m:
            continue
        w = _clean_what(m.group(1))
        if w and w not in _VAGUE and not w.startswith(("了", "啦")):
            return kind, w[:12]
    return None


# ───────── 明说「记住 / 你记错了」（第 6 批，memhyg-02）─────────
# 纠正类的说法：这里认「他在纠正」→ 加急提炼；第 8 批 C2（被否认就不再加强）用同一张表，改一处两边都跟着变。
# strong：一说就算；weak：日常也常说（「其实是这样的…」），只在短句里才算（误认了也只是早整理一次，但别让长篇大论每段都加急）
CORRECT = {
    "strong": (
        r"(?<![我他她])(?:你|机器人)?(?:又|也)?记错了",         # 「你记错了」「记错了，是周三」（「我记错了」是他自己记错）
        r"纠正一下",
    ),
    "weak": (
        r"(?:^|(?<=[\s，,。.！!]))不对[，,、\s]+(?:应该)?是",   # 「不对，是周三」（「不对是吧」没有逗号，不算）
        r"其实是",
        r"(?<![我他她])(?:你)?(?:搞|弄)错了",
    ),
}
_CORRECT_STRONG = re.compile("|".join(CORRECT["strong"]))
_CORRECT_WEAK = re.compile("|".join(CORRECT["weak"]))
WEAK_MAX_CHARS = 30      # 弱词只在这么短的话里才算
# 叫机器人记住：「记住 / 记一下 / 帮我记 / 别忘了 / 不要忘记 / 记下来 / 记好了」。
# 「登记住宿」「笔记一下」里的不算；「我记住了」「我记一下」「我不要忘了」是他自己记；句尾单独一个「记住了」多半是答应（「好的，记住了」）
_REMEMBER = re.compile(
    r"(?<![登标日笔书印惦忘我没不])记住(?![宿址所处])(?!了\s*[，,。.！!~～…]*$)(?!了[吗么没]|没)"
    r"|(?<![登标日笔书印惦我等让])记(?:一下|下来(?!了)|好了|牢)"
    r"|帮我记"
    r"|(?<![我他她])(?:别|不要|不许|可别|千万别)忘(?:记|掉|了)"
)
# 问句、反问：「记住了吗」「你是不是记错了」「难道你没记住」「还记得吗」都不算明说。
# 「还记得吗」这几种跟 recall.ASKING 的前几项一样（recall.ASKING 里还有「我说过」，放这儿会把「记住我说过的话」也排掉）
_ASK_END = re.compile(r"(?:吗|么|嘛|呢|没|没有)\s*[~～…。.！!]*$")
_RHETORIC = re.compile(r"难道|是不是|是否|有没有|对不对|对吧|怎么|为什么|为啥|咋|凭什么|谁说")
_ASKING = re.compile(r"还记得|记不记得|记得吗|记得不|忘了吗|忘记了吗")
_QUOTED = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"|《[^》]*》|‘[^’]*’")
_CLAUSE = re.compile(r"[^，,。！!？?；;\n～~]+[，,。！!？?；;\n～~]*")


def _question(clause):
    """这个分句是问句 / 反问（以「？」结尾、带吗呢、难道 / 是不是 / 怎么、还记得吗）"""
    c = clause.strip()
    body = c.rstrip("，,。！!；;\n～~ ")
    return bool(re.search(r"[？?]", c) or _ASK_END.search(body) or _RHETORIC.search(body) or _ASKING.search(body))


def _hits(pat, s, spans):
    """pat 在 s 里的命中，碰到的分句都不是问句的那几处（「不对，是…」跨了一个逗号：两个分句都看）"""
    for m in pat.finditer(s):
        a, b = m.start(), max(m.start() + 1, m.end())
        if not any(_question(c) for c0, c1, c in spans if c0 < b and c1 > a):
            return True
    return False


def explicit_of(text):
    """他是不是明说了要机器人记住、或者在纠正它 → "remember" / "correct" / ""（不是）。
    只看引号、书名号以外的字（「“记住”这首歌」不算）；带这些词的分句是问句 / 反问的不算
    （「你记住了吗」「是不是记错了」「难道你没记住」「还记得吗」）；弱的纠正词（其实是、不对，是）只在 30 字以内的短句里才算。
    纠正的词表 CORRECT 跟第 8 批共用"""
    s = _QUOTED.sub(" ", str(text or ""))
    if not s.strip():
        return ""
    spans = [(m.start(), m.end(), m.group(0)) for m in _CLAUSE.finditer(s)]
    if _hits(_CORRECT_STRONG, s, spans):
        return "correct"
    if len(re.sub(r"\s+", "", s)) <= WEAK_MAX_CHARS and _hits(_CORRECT_WEAK, s, spans):
        return "correct"
    if _hits(_REMEMBER, s, spans):
        return "remember"
    return ""


# ───────── 他对机器人刚提起的那几条的反应（第 8 批，memhyg-C2）─────────
# 只看同一个人紧接着的下一句（调用方管：上一轮真注入过、机器人回过了、10 分钟以内、群里是找它的那一句）。不调模型，不记原话。
#   never：「我没说过」—— 这几条直接「忘掉」（面板能找回；调用方只对明确指到的、他自己的那条这么做）；
#   deny：否认（没这回事、瞎说）、correct：纠正（CORRECT 那张表，跟明说「你记错了」加急共用）—— 标「他说过不对」、不加强、清晰度封顶，
#         同一条第二次被否认 / 纠正 → 「忘掉」；
#   avoid：尴尬（别提了、换个话题）—— 标「他不想聊」，之后只有他明着问「还记得吗」才带。
# strong 一说就算；weak 日常也常说，只在 30 字以内的短句里才算（WEAK_MAX_CHARS，跟加急一样）。问句、反问、引号里的不算。
# 单独一个「不是」不算（「不是我说你」「这不是挺好」）；「我记错了」「他记错了」不算（不是在说机器人）
_NO_TI = "(?![醒交高问供出议升示]|前(?!任))"   # 「提前 / 提醒 / 提交…」里的「提」不算（「提前任」= 提 + 前任，算）
NEVER = (
    # 「我没说过」「我从来没说过这话」「其实我压根就没提过」：要明说「我」，「我」前面是句首、标点或者几个连接词。
    # 「你之前没说过你也喜欢猫啊」「他之前没说过」「昨天没说过话」「没说过这个吧」「我还没说过（还没告诉你）」都不算。
    # 一说就忘掉（误判一次代价大）：只在 30 字以内的短句里才算（跟弱词一样）
    r"(?:^|(?<=[\s，,。.！!？?；;：:…~～、]))(?:(?:其实|可是|但是|但|可|而且|再说|哎|唉|嗯|呃|啊)[，,\s]*)?我"
    r"(?:从来|从|根本|压根|就|也|都|并|可|真的|真|绝对|好像)*(?:没|没有)(?:跟你|和你|对你|给你)?(?:说过|讲过|提过|说这话|讲这话)",
)
DENY = {
    "strong": (
        r"没(?:有)?(?:这|那)(?:回)?事",                     # 没这回事、没有这回事、没那事
        r"没有的事",
        r"哪有(?:这|那)回事",
        r"(?:根本|压根)(?:就)?(?:不是这样|没这回事|没有这回事)",
    ),
    "weak": (
        r"瞎说", r"胡说", r"乱说", r"乱讲", r"才没有",
        r"(?:^|(?<=[\s，,。.！!]))不是这样",                # 「不是这样的」（单独一个「不是」不算）
    ),
}
AVOID = {
    "strong": (
        r"换(?:一)?个(?:别的)?话题",
        r"不想(?:聊|说|提)(?:这个|这事|这些|那个|那事)",
        r"别再(?:提|说)(?:这个|这事|那个|那事)",
        r"哪壶不开提哪壶",
    ),
    "weak": (
        r"(?:^|(?<=[\s，,。.！!]))(?:你)?别(?:再)?(?:提|说)" + _NO_TI + "了",   # 「别提了」「你别说了」
        r"不想提" + _NO_TI,
        r"不要(?:再)?提" + _NO_TI + "了",
    ),
}
REACT_KINDS = ("never", "deny", "correct", "avoid")
_NEVER = re.compile("|".join(NEVER))
_DENY_STRONG = re.compile("|".join(DENY["strong"]))
_DENY_WEAK = re.compile("|".join(DENY["weak"]))
_AVOID_STRONG = re.compile("|".join(AVOID["strong"]))
_AVOID_WEAK = re.compile("|".join(AVOID["weak"]))
_ONLY_NO = re.compile(r"\s*(?:不对[，,、\s]*){1,3}[。.！!~～…]*")   # 就一句「不对」「不对不对」


def reaction_of(text):
    """他这一句是不是在回应机器人刚提起的事 → "never" / "deny" / "correct" / "avoid" / ""。
    引号、书名号里的不看；带这些词的分句是问句 / 反问的不算（「你是不是记错了？」「我没说过吗」）；
    「我没说过」和弱词（不对、不对，是… / 不是这样 / 瞎说 / 别提了）只在 30 字以内的短句里才算。纠正的词表跟 explicit_of 共用 CORRECT"""
    s = _QUOTED.sub(" ", str(text or ""))
    if not s.strip():
        return ""
    spans = [(m.start(), m.end(), m.group(0)) for m in _CLAUSE.finditer(s)]
    short = len(re.sub(r"\s+", "", s)) <= WEAK_MAX_CHARS
    if short and _hits(_NEVER, s, spans):
        return "never"
    for kind, pat in (("deny", _DENY_STRONG), ("correct", _CORRECT_STRONG), ("avoid", _AVOID_STRONG)):
        if _hits(pat, s, spans):
            return kind
    if not short:
        return ""
    for kind, pat in (("deny", _DENY_WEAK), ("correct", _CORRECT_WEAK), ("avoid", _AVOID_WEAK)):
        if _hits(pat, s, spans):
            return kind
    return "correct" if _ONLY_NO.fullmatch(s) else ""


_REACT_ALL = None


def reaction_rest(text):
    """他这句反应里，去掉反应词（我没说过 / 不对 / 没这回事 / 别提了…）以后剩下的字（调用方拿去对是哪一条：
    「我没说过要出差」→「要出差」）；引号里的照留（「你说的「出差」我没说过」也对得上）。剩下的没几个字 → "" """
    global _REACT_ALL
    if _REACT_ALL is None:
        pats = [p.pattern for p in (_NEVER, _DENY_STRONG, _DENY_WEAK, _CORRECT_STRONG, _CORRECT_WEAK, _AVOID_STRONG, _AVOID_WEAK)]
        _REACT_ALL = re.compile("|".join(f"(?:{p})" for p in pats if p))
    s = _REACT_ALL.sub(" ", str(text or ""))
    s = re.sub(r"不对|你记错了|记错了|我说的是|其实是|是说|是|啊|吧|呀|呢|哦|嗯|了", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ，,。.！!？?；;：:…~～、")
    return s if len(s.replace(" ", "")) >= 2 else ""
