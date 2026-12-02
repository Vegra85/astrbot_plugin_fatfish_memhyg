#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复查意见（正确性 / 规矩 / 兼容）修过的那些行为的单测。不用装 AstrBot：假的 astrbot 包顶上，把真的 main.py 加载进来。几秒钟。
python tests/test_review.py [插件目录 默认上一层]

1 反应只动他自己的条：别人问到 A 的事，B 说「我没说过」「不对」×2「别提了」，A 的条照旧在用、没标（复查 1 / 9）；被说的那个人（about）算本人
2 一轮提了好几条：只动他这句 / 机器人回话对得上的那一条；对不上、对上好几条说不清是哪条的：只标、不忘掉（复查 2）
3 群里没找它的那句不算反应（接着等，10 分钟后照「没说不对」结算）；@ 了它的算（复查 3）
4 「我没说过」只认明说的第一人称、只在短句里算（复查 11）
5 配置里关掉的群：重载以后接回来的不提炼、pending.json 里也写掉；总开关关着不丢（复查 4）
6 坏档（.broken）读不懂：陌生人的空全删不动它，原文里有他号码的才删；pending 的坏档一样（复查 5）
7 普通群友引用了别人的消息再发 /记忆 删、全删：删的是他自己的（复查 6）
8 别家机器人就算是群管理员也不能看 / 删别人的（复查 14）
9 撤回：别人撤的不删禁忌（只去掉出处），本人撤的照旧删（复查 15）
10 回执、日志不复述删掉的原文；替别人删 / 忘掉的回执只写编号（复查 16 / 17）
11 AstrBot 管理员删别人的一条：先预览，过了 2 分钟再确认就重新预览（复查 20）
12 面板改字：拿打过码的字（阿*、[号]）改的不收（复查 10）
13 每天的 token 上限比一次提炼还小：说清楚，不说「明天再记」；体检报警告（复查 8）
14 一直失败：熔断时间逐次加倍、试成了清零；一天失败满上限就停到明天（失败照旧不扣次数）（复查 12）
15 4.30 定时 / 后台任务唤醒：不记「System」的名片、不算他的反应、不建 watch、群号从 umo 里认（复查 22）
16 天使之心把 req.prompt 改成多人对话稿：记的是他自己的原话、没有号码；别人的「还记得吗」不放开他的禁忌（复查 23）
17 文转图 / 语音 / send_message_to_user：照样算机器人回过了、照样认得出「你记错了」；双份语音文字只记一份（复查 24 / 28）
18 私聊里被拒的体检：AstrBot 管理员里没有 QQ 号时告诉他下一步；「第一次用」那句指到能用的地方（复查 18）
19 各配置文件的时区跟本插件不一样（4.30）：体检报警告（复查 29）
20 等模型的时候跨过零点：调完以后的计数按现在记，零点后记下的不丢（复查 7）
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import datetime as dt
import importlib
import json
import re
import sys
import tempfile
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


# ───────── 假的 astrbot：main.py 用到的几样 ─────────
class Log:
    def __init__(self):
        self.lines = []

    def _add(self, lv, m):
        self.lines.append((lv, str(m)))

    def info(self, m):
        self._add("info", m)

    def warning(self, m):
        self._add("warning", m)

    def debug(self, m):
        self._add("debug", m)

    def error(self, m):
        self._add("error", m)

    def isEnabledFor(self, _lv):
        return True

    def text(self):
        return "\n".join(m for _, m in self.lines)


class TextPart:
    def __init__(self, text=""):
        self.text, self._no_save = text, False

    def mark_as_temp(self):
        self._no_save = True
        return self


class FakeSP:
    async def get_async(self, scope, scope_id, key, default=None):
        return default


class _Group:
    def command(self, *_a, **_k):
        return lambda fn: fn


class _Filter:
    class EventMessageType:
        ALL = "ALL"
        GROUP_MESSAGE = "GROUP_MESSAGE"

    @staticmethod
    def _keep(*_a, **_k):
        return lambda fn: fn

    event_message_type = on_astrbot_loaded = on_llm_request = on_llm_response = after_message_sent = _keep
    on_plugin_loaded = on_plugin_unloaded = on_platform_loaded = on_decorating_result = _keep

    @staticmethod
    def command_group(*_a, **_k):
        return lambda fn: _Group()


class Star:
    def __init__(self, context):
        self.context = context


class StarTools:
    base = Path(tempfile.gettempdir())

    @classmethod
    def get_data_dir(cls, name):
        return cls.base / name


LOG = Log()
for name in ("astrbot", "astrbot.api", "astrbot.api.event", "astrbot.api.provider", "astrbot.api.star", "astrbot.core",
             "astrbot.core.agent", "astrbot.core.agent.message", "astrbot.core.pipeline", "astrbot.core.pipeline.process_stage",
             "astrbot.core.pipeline.process_stage.follow_up"):
    m = types.ModuleType(name)
    m.__path__ = []
    sys.modules[name] = m
api = sys.modules["astrbot.api"]
api.logger, api.sp, api.AstrBotConfig = LOG, FakeSP(), dict
sys.modules["astrbot.api.event"].AstrMessageEvent = object
sys.modules["astrbot.api.event"].filter = _Filter()
sys.modules["astrbot.api.provider"].ProviderRequest = object
sys.modules["astrbot.api.star"].Context, sys.modules["astrbot.api.star"].Star = object, Star
sys.modules["astrbot.api.star"].StarTools = StarTools
sys.modules["astrbot.core.agent.message"].TextPart = TextPart
sys.modules["astrbot.core.pipeline.process_stage.follow_up"]._ACTIVE_AGENT_RUNNERS = {}   # 4.29.4 才有的那个内部变量
pkg = types.ModuleType("memhyg_plugin")
pkg.__path__ = [str(d)]
sys.modules["memhyg_plugin"] = pkg
MAIN = importlib.import_module("memhyg_plugin.main")
MM = importlib.import_module("memhyg_plugin.modules.memory_mod")
CM = importlib.import_module("memhyg_plugin.modules.checkup_mod")
CK = importlib.import_module("memhyg_plugin.core.checkup")
H = importlib.import_module("memhyg_plugin.core.hygiene")
R = importlib.import_module("memhyg_plugin.core.recall")
S = importlib.import_module("memhyg_plugin.core.store")
fk = importlib.import_module("memhyg_plugin.fishkit")

BOT, AMU, XC, WANG, ZHEN, OBOT = "99999", "10001", "20002", "10009", "40004", "60006"
G1, G2 = "7001", "7002"
P_AMU, P_XC, P_G1, P_G2 = f"napcat:FriendMessage:{AMU}", f"napcat:FriendMessage:{XC}", f"napcat:GroupMessage:{G1}", f"napcat:GroupMessage:{G2}"
IDS = (AMU, XC, WANG, ZHEN, OBOT)
TMP = Path(tempfile.mkdtemp(prefix="memhyg-review-"))
DAY = 86400.0


class Ctx:
    def __init__(self, admins=(WANG,), reply=None, mode="ok"):
        self.admins = list(admins)
        self.registered_web_apis, self.prompts, self.stars = [], [], {}
        self.reply, self.mode = reply, mode

    def get_registered_star(self, name):
        return self.stars.get(name)

    def get_all_stars(self):
        return list(self.stars.values())

    def get_config(self, umo=None):
        return {"admins_id": self.admins}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.prompts.append(prompt)
        if self.mode == "boom":
            raise RuntimeError("连不上")
        out = self.reply(prompt) if callable(self.reply) else (self.reply if self.reply is not None else json.dumps({"facts": []}))
        if asyncio.iscoroutine(out):
            out = await out
        return types.SimpleNamespace(role="assistant", completion_text=out)


class Plain:
    def __init__(self, text):
        self.text = text


class Image:
    def __init__(self, url="file:///tmp/x.png"):
        self.url = url


class Record:
    def __init__(self, text=""):
        self.text = text


class At:
    def __init__(self, qq):
        self.qq = qq


class Reply:
    def __init__(self, sender_id):
        self.sender_id = sender_id


class Result:
    def __init__(self, text=None, kind="LLM_RESULT", chain=None):
        self.chain = list(chain) if chain is not None else [Plain(text or "")]
        self.type = None
        self.result_content_type = types.SimpleNamespace(name=kind)

    def is_llm_result(self):
        return self.result_content_type.name == "LLM_RESULT"

    def is_model_result(self):
        return self.result_content_type.name in ("LLM_RESULT", "AGENT_RUNNER_ERROR")

    def get_plain_text(self):
        return "".join(getattr(c, "text", "") for c in self.chain if isinstance(c, Plain))


_mid = [300]


class Ev:
    def __init__(self, uid, text, gid="", card="阿木", wake=True, role="member", admin=False, mid=None, segs=None, umo=None):
        _mid[0] += 1
        self.uid, self.gid, self.card, self.admin = str(uid), str(gid), card, admin
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result, self._stopped, self.call_llm = {}, None, False, False
        mid = str(mid or _mid[0])
        snd = {"user_id": uid, "card": card, "nickname": card, "role": role}
        raw = {"post_type": "message", "message_type": "group" if gid else "private", "sender": snd, "message_id": mid, "self_id": BOT,
               "message": [{"type": "text", "data": {"text": text}}]}
        self.message_obj = types.SimpleNamespace(message_id=mid, raw_message=raw, message=list(segs or []), self_id=BOT)
        self.unified_msg_origin = umo or (f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}")

    def get_sender_id(self):
        return self.uid

    def get_self_id(self):
        return BOT

    def get_group_id(self):
        return self.gid

    def get_sender_name(self):
        return self.card

    def get_platform_name(self):
        return "aiocqhttp"

    def get_platform_id(self):
        return "napcat"

    def get_extra(self, k=None, default=None):
        return self._extra.get(k, default)

    def set_extra(self, k, v):
        self._extra[k] = v

    def is_admin(self):
        return self.admin

    def get_result(self):
        return self.result

    def is_stopped(self):
        return self._stopped

    def is_private_chat(self):
        return not self.gid

    def get_messages(self):
        return self.message_obj.message

    def should_call_llm(self, v):
        self.call_llm = bool(v)

    def plain_result(self, t):
        return t


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[], contexts=[], system_prompt="")


def blk(r):
    return "\n".join(p.text for p in r.extra_user_content_parts)


_n = [0]
LIVE = []


def make(cfg=None, ctx=None, base=None):
    _n[0] += 1
    StarTools.base = base or (TMP / f"p{_n[0]}")
    pl = MAIN.FatfishMemHyg(ctx or Ctx(), cfg if cfg is not None else {"extract": {"every_rounds": 50, "daily_max": 50}})
    LIVE.append(pl)
    return pl


def fact(text, uid=AMU, who="阿木", scope=P_AMU, ts=None, **kw):
    t = time.time() - 3 * DAY if ts is None else ts
    f = {"id": "f" + format(abs(hash((text, uid, scope, t))) % (16 ** 10), "x"), "text": text, "uid": uid, "who": who, "scope": scope,
         "ts": t, "said": t, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t, "src": ["1"]}
    f.update(kw)
    return f


async def turn(pl, ev, reply="好的"):
    """一轮：消息入口 → 回话请求（注入）→ 机器人回了（发完）"""
    await pl.on_message(ev)
    r = req(ev.message_str)
    await pl.on_llm_req(ev, r)
    if reply is not None:
        ev.result = Result(reply)
        await pl.after_sent(ev)
    return r


async def settle(pl):
    for _ in range(300):
        if not pl.mem.tasks and not pl.mem.bg:
            return
        await asyncio.sleep(0.01)


def has_id(s, num):
    return re.search(r"(?<!\d)" + re.escape(num) + r"(?!\d)", str(s)) is not None


async def main():
    # ═════════ 1 反应只动他自己的条 ═════════
    print("[1 反应只动他自己的条（复查 1 / 9）：别人的记忆，普通群友说「我没说过」「不对」「别提了」动不了]")
    p1 = make()
    dog = p1.mem.store.add(fact("小橙 家里养了一只柯基", uid=XC, who="小橙", scope=P_G1))
    await turn(p1, Ev(AMU, "小橙家的柯基最近怎么样", gid=G1), reply="柯基挺好的")
    check(p1.mem.watch and dog["id"] in next(iter(p1.mem.watch.values()))["ids"], "（准备）阿木问小橙家的柯基：那条注入了、等阿木的下一句")
    await p1.on_message(Ev(AMU, "我没说过", gid=G1))
    check(dog["status"] == "active" and not dog.get("disputed") and not dog.get("avoid"),
          "阿木说「我没说过」：小橙的那条照旧在用（不是他说的，「我没说过」本身就不成立）", dog)
    for _ in range(2):
        await turn(p1, Ev(AMU, "小橙家的柯基最近怎么样", gid=G1), reply="柯基挺好的")
        await p1.on_message(Ev(AMU, "不对", gid=G1))
    check(dog["status"] == "active" and not dog.get("disputed") and not dog.get("disputed_by"),
          "阿木连着两次说「不对」：小橙的那条照旧在用，没标 disputed（不计进第二次就忘掉）", dog)
    await turn(p1, Ev(AMU, "小橙家的柯基最近怎么样", gid=G1), reply="柯基挺好的")
    await p1.on_message(Ev(AMU, "别提了", gid=G1))
    check(not dog.get("avoid") and dog["status"] == "active", "阿木说「别提了」：小橙的那条不打 avoid（以后小橙自己、别人问照样带）", dog)
    b_xc = blk(await turn(p1, Ev(XC, "我家柯基最近好吗", gid=G1, card="小橙"), reply=None))
    check("柯基" in b_xc, "小橙自己问：照样想得起来", b_xc)
    # 说的是他（about）：被说的那个人算本人
    pa = make()
    ab = pa.mem.store.add(fact("小橙 说阿木养了一只猫", uid=XC, who="小橙", scope=P_G1, about=AMU))
    await turn(pa, Ev(AMU, "我养了猫这事你知道吧", gid=G1), reply="知道呀，你养了一只猫")
    await pa.on_message(Ev(AMU, "没这回事", gid=G1))
    check(ab.get("disputed") == 1 and ab["status"] == "active", "别人说的关于阿木的那条：阿木说「没这回事」算数（被说的那个人算本人）", ab)
    # 回退检查：不挑「他自己的条」的话，小橙那条会被阿木忘掉
    orig_t = MM.MemoryMod._react_targets
    MM.MemoryMod._react_targets = lambda self, facts, uid, msg, said="", names=(): (list(facts), [])
    try:
        pr = make()
        dog2 = pr.mem.store.add(fact("小橙 家里养了一只柯基", uid=XC, who="小橙", scope=P_G1))
        await turn(pr, Ev(AMU, "小橙家的柯基最近怎么样", gid=G1), reply="柯基挺好的")
        await pr.on_message(Ev(AMU, "我没说过", gid=G1))
    finally:
        MM.MemoryMod._react_targets = orig_t
    check(dog2["status"] == "forgotten", "回退检查：不按「他自己的条」挑的话，阿木一句「我没说过」就把小橙的那条忘掉了（上面几条测得出这个毛病）", dog2)

    # ═════════ 2 一轮提了好几条 ═════════
    print("\n[2 一轮提了好几条（复查 2）：只动他指到的那一条；说不清是哪条的只标、不忘掉]")
    p2 = make()
    trip = p2.mem.store.add(fact("阿木 下周去上海出差"))
    aunt = p2.mem.store.add(fact("阿木 在上海有个表姐"))
    flat = p2.mem.store.add(fact("阿木 上海的房子租在徐汇"))
    await turn(p2, Ev(AMU, "我去上海的事你还记得吗"), reply="你下周去上海出差")
    w = next(iter(p2.mem.watch.values()))
    check(len(w["ids"]) == 3 and w.get("said") == "你下周去上海出差", "（准备）三条都注入了；机器人这一轮说的话记在 watch 里（只在内存）", w)
    await p2.on_message(Ev(AMU, "我没说过要出差"))
    check(trip["status"] == "forgotten" and aunt["status"] == "active" and flat["status"] == "active"
          and not aunt.get("disputed") and not flat.get("disputed"),
          "「我没说过要出差」：只忘掉出差那一条，表姐、房子照旧在用、没标（以前三条全忘掉）", (trip["status"], aunt, flat))
    check(aunt.get("rv") == 1 and flat.get("rv") == 1, "没被指到的那两条：照「没说不对」结算加强一次")
    pv = make()
    v1 = pv.mem.store.add(fact("阿木 下周去上海出差"))
    v2 = pv.mem.store.add(fact("阿木 在上海有个表姐"))
    for _ in range(2):   # 第一次标了以后清晰度封顶到「记得不太清」：要多几个词对得上才想得起来
        await turn(pv, Ev(AMU, "我下周去上海出差、在上海有个表姐的事你还记得吗"), reply="上海挺好的")
        await pv.on_message(Ev(AMU, "不对"))
    check(v1["status"] == "active" and v2["status"] == "active" and v1.get("disputed") == 2 and v2.get("disputed") == 2,
          "机器人的话对上了两条、他只说「不对」（说不清是哪条）：两条都标「说过不对」，说两次也不忘掉", (v1, v2))
    pn = make()
    n1 = pn.mem.store.add(fact("阿木 下周去上海出差"))
    n2 = pn.mem.store.add(fact("阿木 在上海有个表姐"))
    await turn(pn, Ev(AMU, "我去上海的事你还记得吗"), reply="嗯嗯")
    await pn.on_message(Ev(AMU, "我没说过"))
    check(n1["status"] == "active" and n2["status"] == "active" and n1.get("disputed_kind") == "deny" and n2.get("disputed") == 1,
          "提了两条、机器人的话跟哪条都对不上、他说「我没说过」：只标「说过没这回事」，不直接忘掉", (n1, n2))
    evs = [e["text"] for e in pn.mem.store.data["events"] if "说没说过" in e["text"]]
    check(evs and "说不清是哪条" in evs[-1] and not any(has_id(x, AMU) for x in evs), "事件记录写清楚「说不清是哪条：只标了…没忘掉」（不带号码）", evs[-1:])
    p1s = make()
    one = p1s.mem.store.add(fact("阿木 养了一只柯基"))
    e1s = Ev(AMU, "我家柯基呢")
    await turn(p1s, e1s, reply=None)
    e1s.result = Result(chain=[Image()])   # 机器人回过了、但拿不到它说的字（文转图那种）
    await p1s.after_sent(e1s)
    await p1s.on_message(Ev(AMU, "我从来没说过这话"))
    check(one["status"] == "forgotten", "只提了他一条、机器人的话没拿到：「我没说过」照旧忘掉这一条（跟以前一样）", one)

    # ═════════ 3 群里没找它的那句 ═════════
    print("\n[3 群里没找它的那句不算反应（复查 3）]")
    p3 = make()
    home = p3.mem.store.add(fact("阿木 住在杭州", scope=P_G1))
    await turn(p3, Ev(AMU, "我住在哪来着", gid=G1), reply="你住在杭州呀")
    await p3.on_message(Ev(AMU, "我没说过", gid=G1, wake=False))
    await p3.on_message(Ev(AMU, "不对", gid=G1, wake=False))
    check(home["status"] == "active" and not home.get("disputed") and p3.mem.watch,
          "群里没找它的「我没说过」「不对」（多半是对着别人说的）：不结算，接着等", (home, p3.mem.watch))
    await p3.on_message(Ev(AMU, "你记错了", gid=G1, wake=False, segs=[At(BOT)]))
    check(home.get("disputed") == 1, "@ 了它的那一句（就算唤醒标记被别的插件改掉了）：算数", home)
    p3b = make()
    home2 = p3b.mem.store.add(fact("阿木 住在杭州", scope=P_G1))
    await turn(p3b, Ev(AMU, "我住在哪来着", gid=G1), reply="你住在杭州呀")
    await p3b.on_message(Ev(AMU, "不对", gid=G1, wake=False))
    p3b.mem._sweep_watch(time.time() + MM.WATCH_TTL + 5)
    check(not p3b.mem.watch and not home2.get("disputed") and home2.get("rv") == 1, "10 分钟没找它说下一句：照「没说不对」结算（加强一次）", home2)

    # ═════════ 4 「我没说过」只认明说的第一人称 ═════════
    print("\n[4 「我没说过」只认明说的第一人称、只在短句里算（复查 11）]")
    neg = ("你之前没说过你也喜欢猫啊", "他之前没说过", "昨天没说过话", "没说过这个吧", "你也没说过啊",
           "今天去吃了火锅，很好吃，晚上还要加班到很晚很晚，其实我没说过我讨厌加班")
    bad_n = {s: H.reaction_of(s) for s in neg if H.reaction_of(s) == "never"}
    check(not bad_n, f"不算「我没说过」的（{len(neg)} 句：你 / 他做主语、省了「我」、超过 30 字的长句）", bad_n)
    pos = ("我没说过", "我从来没说过这话", "其实我压根就没提过", "我可没说过", "我没跟你说过这个")
    bad_p = {s: H.reaction_of(s) for s in pos if H.reaction_of(s) != "never"}
    check(not bad_p, f"明说的第一人称照样认（{len(pos)} 句）", bad_p)
    check(H.reaction_rest("我没说过要出差") == "要出差" and H.reaction_rest("不对") == "" and H.reaction_rest("不对，是周三") == "周三",
          "去掉反应词以后剩下的字（拿去对是哪一条）", (H.reaction_rest("我没说过要出差"), H.reaction_rest("不对，是周三")))

    # ═════════ 5 配置里关掉的群 ═════════
    print("\n[5 配置里关掉的群：重载以后接回来的不提炼（复查 4）]")
    base5 = TMP / "cfg5"
    c5 = Ctx()
    p5 = make({"extract": {"every_rounds": 3, "daily_max": 50}}, c5, base=base5)
    for i, t_ in enumerate(("我住在杭州", "今天好累", "明天要考高数")):
        if i < 2:
            await turn(p5, Ev(AMU, t_, gid=G1), reply=None)
    await p5.mem.save_async()
    disk5 = json.loads((base5 / MAIN.PLUGIN_NAME / "pending.json").read_text(encoding="utf-8"))
    check(P_G1 in disk5.get("scopes", {}), "（准备）群里攒了两句、落了盘", list(disk5.get("scopes", {})))
    await p5.terminate()
    c5b = Ctx()
    p5b = make({"main": {"groups": [G2]}, "extract": {"every_rounds": 1, "daily_max": 50, "idle_min": 0.05, "min_rounds": 1}}, c5b, base=base5)
    p5b.mem._pend_open()
    started = p5b.mem._maybe_extract(P_G1, time.time() + 3600, idle=True)
    await settle(p5b)
    check(P_G1 not in p5b.mem.pending and not started and not c5b.prompts and not p5b.mem.scope_on(P_G1),
          "保存配置把这个群排除了（AstrBot 会重载插件）：新实例接回来的那段直接丢掉，不提炼、不调模型（以前照样提炼、存进长期记忆）",
          (list(p5b.mem.pending), started, len(c5b.prompts)))
    await p5b.mem.save_async()
    disk5b = json.loads((base5 / MAIN.PLUGIN_NAME / "pending.json").read_text(encoding="utf-8"))
    check(P_G1 not in (disk5b.get("scopes") or {}), "pending.json 里也写掉了（原始聊天不留到 72 小时以后）", disk5b)
    check(any("配置里关掉了的群" in m for _, m in LOG.lines), "日志说一声丢了几行（不带号码）")
    p5b.mem.pending[P_G1] = {"lines": [{"mid": "1", "uid": AMU, "name": "阿木", "role": "user", "text": "又攒的", "ts": time.time()}],
                             "last": 0.0, "fail_at": 0.0, "fails": 0}
    check(not p5b.mem._maybe_extract(P_G1, time.time() + 3600, idle=True) and not c5b.prompts, "_maybe_extract 开头也查一遍：关掉的群不提炼")
    p5b.mem._drop_excluded()
    check(P_G1 not in p5b.mem.pending, "空闲检查那一圈（idle_loop）也把关掉的群攒着的丢掉")
    base5c = TMP / "cfg5c"
    p5c = make({"extract": {"every_rounds": 50, "daily_max": 50}}, Ctx(), base=base5c)
    await turn(p5c, Ev(AMU, "我住在杭州", gid=G1), reply=None)
    await p5c.mem.save_async()
    await p5c.terminate()
    p5d = make({"main": {"enabled": False}}, Ctx(), base=base5c)
    p5d.mem._pend_open(force=True)
    disk5d = json.loads((base5c / MAIN.PLUGIN_NAME / "pending.json").read_text(encoding="utf-8"))
    check(P_G1 in (disk5d.get("scopes") or {}), "总开关关着（整个插件停了）：攒着的不丢，开回来接着用", disk5d)

    # ═════════ 6 坏档 ═════════
    print("\n[6 坏档读不懂：陌生人的空全删不动它；原文里有他号码的才删（复查 5）]")
    base6 = TMP / "brk6"
    p6 = make(None, Ctx(), base=base6)
    p6.mem.store.add(fact("阿木 住在杭州"))
    p6.save(force=True)
    dd6 = base6 / MAIN.PLUGIN_NAME
    now6 = int(time.time())
    bad_other = dd6 / f"memory.broken.{now6}-aa11.json"
    bad_amu = dd6 / f"memory.broken.{now6 - 5}-bb22.json"
    bad_other.write_text('{"facts": [{"uid": "' + WANG + '", "text": "老王 养了猫"', encoding="utf-8")       # 写到一半断了：不是 JSON
    bad_amu.write_text('{"facts": [{"uid": "' + AMU + '", "text": "阿木 住在杭州"', encoding="utf-8")
    pbad = dd6 / f"pending.broken.{now6}-cc33.json"
    pbad.write_text('{"v": 1, "scopes": {"' + P_G1 + '": {"lines": [{"mid": "5", "uid": "' + WANG + '"', encoding="utf-8")
    p6.mem._pend_open(force=True)
    r_empty = p6.mem.cmd_wipe(Ev(XC, "/记忆 全删", card="小橙"))
    await settle(p6)
    check("没记你什么" in r_empty and bad_other.exists() and bad_amu.exists() and pbad.exists(),
          "一个什么都没存过的人发 /记忆 全删：读不懂的坏档一份都不动（原文里没有他的号；坏档是管理员手工修复的唯一来源）",
          (r_empty, bad_other.exists(), bad_amu.exists(), pbad.exists()))
    p6.mem.cmd_wipe(Ev(AMU, "/记忆 全删"))
    p6.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认"), "确认")
    await settle(p6)
    check(not bad_amu.exists() and bad_other.exists() and pbad.exists(),
          "阿木自己全删：原文里有他号码的那份坏档删掉（宁可少一份，也不留他的数据），别人的留着", (bad_amu.exists(), bad_other.exists()))
    fn_raw = S.scrub_person(AMU)
    check(fn_raw.raw_hit('"uid": "' + AMU + '"') and not fn_raw.raw_hit('"uid": "' + AMU + '9"') and not fn_raw.raw_hit("什么都没有"),
          "raw_hit 按整段号码对（多一位的不算）")
    out6 = S.scrub_files([bad_other], lambda d_: None, lambda f_, t_: None, "delete")
    check(out6["deleted"] == 1 and not bad_other.exists(), "每日备份（unreadable=delete）读不懂的照旧直接删（memhyg-11 的老规矩不变）", out6)

    # ═════════ 7 引用别人的消息删自己的 ═════════
    print("\n[7 普通群友引用了别人的消息再发 /记忆 删、全删：删的是他自己的（复查 6）]")
    p7 = make()
    mine7 = p7.mem.store.add(fact("阿木 在学吉他", scope=P_G1))
    xc7 = p7.mem.store.add(fact("小橙 在学钢琴", uid=XC, who="小橙", scope=P_G1))
    r7 = p7.mem.cmd_del(Ev(AMU, "/记忆 删", gid=G1, segs=[Reply(XC)]), str(mine7["sid"]))
    check(r7.startswith("（系统提示）删掉了 #") and p7.mem.store.find(mine7["id"]) is None and p7.mem.store.find(xc7["id"]),
          "引用了小橙的消息、发 /记忆 删 <自己的编号>：删的是自己的（以前回「只能删自己的」、自己的删不掉）", r7)
    w7 = p7.mem.cmd_wipe(Ev(AMU, "/记忆 全删", gid=G1, segs=[Reply(XC)]))
    check("只能删自己的" not in w7 and "没记你什么" in w7, "引用了别人的消息发 /记忆 全删：也是按他自己处理", w7)
    v7 = p7.mem.cmd_view(Ev(WANG, "/记忆 看", gid=G1, card="老王", admin=True, segs=[Reply(XC)]), "")
    check("钢琴" in v7 and p7.mem.masker.uid(XC) in v7, "/记忆 看 照旧认引用指人（管理员看别人的）", v7)

    # ═════════ 8 别家机器人 ═════════
    print("\n[8 别家机器人就算是群管理员也不听它的（复查 14）]")
    p8 = make({"guard": {"bot_ids": [OBOT]}, "extract": {"every_rounds": 50, "daily_max": 50}})
    x8 = p8.mem.store.add(fact("小橙 在学钢琴", uid=XC, who="小橙", scope=P_G1))
    ev_bot = lambda text: Ev(OBOT, text, gid=G1, card="小机", role="admin")  # noqa: E731
    v8 = p8.mem.cmd_view(ev_bot("/记忆 看"), XC)
    d8 = p8.mem.cmd_del(ev_bot("/记忆 删"), str(x8["sid"]), XC)
    w8 = p8.mem.cmd_wipe(ev_bot("/记忆 全删"), XC)
    w8b = p8.mem.cmd_wipe(ev_bot(f"/记忆 全删 {p8.mem.masker.uid(XC)} 确认"), p8.mem.masker.uid(XC), "确认")
    check("钢琴" not in v8 and "只能删自己的" in d8 and "只能删自己的" in w8 and "只能删自己的" in w8b and x8["status"] == "active",
          "guard.bot_ids 里的号（role=admin）：看不了、忘不掉别人的", (v8, d8, w8))
    check(p8.mem.manage_role(Ev(ZHEN, "/记忆 看", gid=G1, card="阿珍", role="admin"))[0] == "admin", "对照：真人群管理员照旧能管")

    # ═════════ 9 撤回 ═════════
    print("\n[9 撤回：别人撤的不删禁忌，本人撤的照旧删（复查 15）]")
    p9 = make()
    await p9.on_message(Ev(AMU, "以后别叫我木头了", gid=G1, mid="901"))
    await p9.on_message(Ev(AMU, "别提我前任了", gid=G1, mid="902"))
    tb = {t["what"]: t for t in p9.mem.store.data["taboos"]}
    check("木头" in tb and "我前任" in tb, "（准备）记下两条禁忌", list(tb))

    def recall_ev(mid, op):
        ev = Ev(AMU, "", gid=G1, mid="nt" + mid)
        ev.message_obj.raw_message = {"post_type": "notice", "notice_type": "group_recall", "user_id": int(AMU), "operator_id": int(op),
                                      "message_id": int(mid), "group_id": int(G1), "self_id": int(BOT), "time": int(time.time())}
        ev.is_at_or_wake_command = False
        return ev

    await p9.on_message(recall_ev("901", WANG))
    tb = {t["what"]: t for t in p9.mem.store.data["taboos"]}
    check("木头" in tb and "901" not in [str(x) for x in tb["木头"].get("src") or ()],
          "群管理员撤回了阿木那句「别叫我木头」：禁忌留着（只去掉这条出处；删了找不回来，之后机器人又会那么叫他）", tb.get("木头"))
    await p9.on_message(recall_ev("902", AMU))
    tb = {t["what"]: t for t in p9.mem.store.data["taboos"]}
    check("我前任" not in tb, "阿木自己撤回：照旧删（他不要这条禁忌了）", list(tb))
    check(any("不是他本人撤的，留着" in m for _, m in LOG.lines), "日志写清楚：不是本人撤的，留着")

    # ═════════ 10 回执、日志不复述原文 ═════════
    print("\n[10 回执、日志不复述删掉的原文（复查 16 / 17）]")
    p10 = make()
    gone = p10.mem.store.add(fact("阿木 怀孕了，别告诉别人"))
    LOG.lines.clear()
    r10 = p10.mem.cmd_del(Ev(AMU, "/记忆 删"), str(gone["sid"]))
    lg10 = LOG.text()
    ev10 = p10.mem.store.data["events"][-1]["text"]
    check(r10.startswith("（系统提示）删掉了 #") and "怀孕" not in lg10 and "怀孕" not in ev10 and f"#{gone['sid']}" in ev10 and "一条记忆" in ev10,
          "本人真删一条：日志、事件记录只写谁、删了第几条（一条记忆），不带正文（删掉的东西不换个地方留下来）", (lg10[-200:], ev10))
    g10 = make()
    fz = g10.mem.store.add(fact("小橙 下周要去医院", uid=XC, who="小橙", scope=P_G1))
    LOG.lines.clear()
    r10b = g10.mem.cmd_del(Ev(ZHEN, "/记忆 删", gid=G1, card="阿珍", role="owner"), str(fz["sid"]), XC)
    check(r10b.startswith("（系统提示）忘掉了 #") and "医院" not in r10b and "小橙" not in r10b and "医院" not in LOG.text(),
          "群主忘掉别人的一条：群里的回执只写编号，日志也不带正文", (r10b, LOG.text()[-200:]))
    ev10b = g10.mem.store.data["events"][-1]["text"]
    check("医院" in ev10b and "小橙" not in ev10b, "软删（忘掉）的审计：打码的摘录只进事件记录（面板「最近发生的」看得到，能照着找回）", ev10b)
    v10 = g10.mem.cmd_view(Ev(ZHEN, "/记忆 看", gid=G1, card="阿珍", role="owner"), XC)
    g10.mem.store.add(fact("小橙 在学钢琴", uid=XC, who="小橙", scope=P_G1))
    v10 = g10.mem.cmd_view(Ev(ZHEN, "/记忆 看", gid=G1, card="阿珍", role="owner"), XC)
    check("小* 在学钢琴" in v10 and "小橙" not in v10, "群主 /记忆 看 别人的：正文里的名字也打码", v10)
    mine10 = g10.mem.cmd_mine(Ev(XC, "/记忆 我的", gid=G1, card="小橙"))
    check("小橙 在学钢琴" in mine10, "本人看自己的（/记忆 我的）：照旧是原文（那是他自己的数据）", mine10)

    # ═════════ 11 AstrBot 管理员删别人的：确认过期 ═════════
    print("\n[11 AstrBot 管理员删别人的：先预览；过了 2 分钟再确认就重新预览（复查 20）]")
    p11 = make()
    x11 = p11.mem.store.add(fact("小橙 在学钢琴", uid=XC, who="小橙", scope=P_G1))
    code11 = p11.mem.masker.uid(XC)
    adm11 = lambda text: Ev(WANG, text, gid=G1, card="老王", admin=True)  # noqa: E731
    pre = p11.mem.cmd_del(adm11("/记忆 删"), str(x11["sid"]), XC)
    check(f"/记忆 删 {x11['sid']} {code11} 确认" in pre and "钢琴" not in pre and p11.mem.store.find(x11["id"]), "先回会删哪一条（只写编号），还没删", pre)
    for k in list(p11.mem.confirm):
        p11.mem.confirm[k] = time.time() - 1
    late = p11.mem.cmd_del(adm11(f"/记忆 删 {x11['sid']} {code11} 确认"), str(x11["sid"]), code11)
    check("要删掉" in late and p11.mem.store.find(x11["id"]), "过了 2 分钟才确认：重新预览，不删", late)
    done11 = p11.mem.cmd_del(adm11(f"/记忆 删 {x11['sid']} {code11} 确认"), str(x11["sid"]), code11)
    check(done11.startswith("（系统提示）删掉了 #") and p11.mem.store.find(x11["id"]) is None and "钢琴" not in done11, "2 分钟内确认：真删，回执只写编号", done11)
    nope = p11.mem.cmd_del(adm11("/记忆 删"), "999", XC)
    check("没有这个编号" in nope, "编号不对：不预览，照旧说「没有这个编号」", nope)

    # ═════════ 12 面板改字 ═════════
    print("\n[12 面板改字：拿打过码的字改的不收（复查 10）]")
    p12 = make()
    e12 = p12.mem.store.add(fact("阿木 喜欢吃杭州菜"))
    row = next(x for x in p12.mem.list_page()["rows"] if x["id"] == e12["id"])
    check(row["text"] == "阿* 喜欢吃杭州菜", "（准备）面板默认打码：列表里是「阿* 喜欢吃杭州菜」", row["text"])
    bad12 = p12.mem.web_action({"op": "edit", "id": e12["id"], "text": row["text"].replace("杭州", "上海")})
    check(bad12.get("status") == "error" and "显示完整号码" in bad12.get("message", "") and e12["status"] == "active"
          and e12["text"] == "阿木 喜欢吃杭州菜" and len(p12.mem.store.facts) == 1,
          "拿打过码的那份（阿*）改一个字提交：不收（不然名字永久变成「阿*」），说清楚先打开「显示完整号码」", bad12)
    bad12b = p12.mem.web_action({"op": "edit", "id": e12["id"], "text": "阿木 喜欢吃上海菜，电话 [号]"})
    check(bad12b.get("status") == "error" and "[号]" in bad12b.get("message", ""), "带「[号]」（号码打码以后的样子）的也不收", bad12b)
    ok12 = p12.mem.web_action({"op": "edit", "id": e12["id"], "text": "阿木 喜欢吃上海菜"})
    new12 = next((f for f in p12.mem.store.facts if f.get("status") == "active"), {})
    check(ok12.get("status") == "ok" and new12.get("text") == "阿木 喜欢吃上海菜", "在原文上改（显示完整号码时拿到的 raw_text）：照常改", (ok12.get("message"), new12))
    html = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
    check('{ op: "raw", id: row.id }' in html and "startEdit(P, el, row.id, row.raw_text, true)" in html and "row.text" not in html,
          "页面：改字只拿原文填 —— 开着「显示完整号码」用手上的原文，没开就只取这一条的原文（op=raw），不拿打码的字去填", "")

    # ═════════ 13 token 上限比一次提炼还小 ═════════
    print("\n[13 每天的 token 上限比一次提炼还小（复查 8）]")
    c13 = Ctx()
    p13 = make({"extract": {"every_rounds": 1, "daily_max": 50, "daily_token_max": 100}}, c13)
    await turn(p13, Ev(AMU, "我住在杭州"), reply=None)
    await settle(p13)
    held = p13.mem.progress(P_AMU, AMU)["held"]
    txt13 = p13.mem.progress_text(P_AMU, AMU)
    check(not c13.prompts and held == "tokens_small" and "比整理一次的用量还小" in txt13 and "明天再记" not in txt13,
          "上限（100）比一次提炼的估算还小：不调模型；/记忆 我的 说清楚是上限填小了（以前天天说「明天再记」）", (held, txt13))
    check(any("一次都提炼不了" in m for _, m in LOG.lines), "日志说一次：调大或者填 0")
    sp13 = p13.mem.spend_info()
    f13 = {"mode": "standalone", "schema": json.loads((d / "_conf_schema.json").read_text(encoding="utf-8")), "spend": sp13}
    it13 = CK.chk_spend(f13)
    check(it13["status"] == "warn" and "连整理一次都不够" in it13["title"] and sp13["min_est"] > 100,
          "体检：「每天的 token 上限连整理一次都不够」（建议；以前报「在上限以内」）", it13)
    f13ok = dict(f13, spend=dict(sp13, token_max=0))
    check(CK.chk_spend(f13ok)["status"] == "ok", "填 0（不限）：不报")

    # ═════════ 14 一直失败 ═════════
    print("\n[14 一直失败：熔断时间逐次加倍；一天失败满上限就停到明天（复查 12）]")
    c14 = Ctx(mode="boom")
    p14 = make({"extract": {"every_rounds": 1, "daily_max": 20}}, c14)
    now14 = time.time()
    for i in range(5):
        sc = f"napcat:FriendMessage:{12000 + i}"
        p14.mem.pending[sc] = {"lines": [{"mid": str(i), "uid": str(12000 + i), "name": "某人", "role": "user", "text": "在学吉他", "ts": now14}],
                               "last": now14, "fail_at": 0.0, "fails": 0}
        p14.mem._maybe_extract(sc, time.time())
        await settle(p14)
    xs = p14.mem._xstate()
    first_stop = xs["open_until"] - xs["fail_at"]
    check(xs.get("streak") == 5 and 590 < first_stop < 610 and xs.get("trips") == 1, "连续失败 5 次：第一次熔断 10 分钟", (xs.get("streak"), first_stop))
    sc6 = "napcat:FriendMessage:12006"
    p14.mem.pending[sc6] = {"lines": [{"mid": "6", "uid": "12006", "name": "某人", "role": "user", "text": "在学吉他", "ts": now14}],
                            "last": now14, "fail_at": 0.0, "fails": 0}
    later = xs["open_until"] + 1
    orig_time = MM.time
    MM.time = types.SimpleNamespace(time=lambda: later)
    try:
        started14 = p14.mem._maybe_extract(sc6, later)
        await settle(p14)
    finally:
        MM.time = orig_time
    xs = p14.mem._xstate()
    second_stop = xs["open_until"] - later
    check(started14 and xs.get("trips") == 2 and 1190 < second_stop < 1210, "到点放一次试试、又失败：这次停 20 分钟（逐次加倍，最长 6 小时）", second_stop)
    check(p14.mem.ledger.used(MM.FEATURE) == 0 and p14.mem.store.today()["fail"] == 6, "失败照旧不扣次数（账本 0），失败数照记")
    c14.mode = "ok"
    p14.mem._api_ok(time.time())
    check(p14.mem._xstate().get("trips") == 0, "试成了：下一次熔断从 10 分钟重新算")
    p14.mem.store.today()["fail"] = 20
    sc7 = "napcat:FriendMessage:12007"
    p14.mem.pending[sc7] = {"lines": [{"mid": "7", "uid": "12007", "name": "某人", "role": "user", "text": "在学吉他", "ts": now14}],
                            "last": now14, "fail_at": 0.0, "fails": 0}
    n_before = len(c14.prompts)
    started_out = p14.mem._maybe_extract(sc7, time.time())
    check(not started_out and len(c14.prompts) == n_before and p14.mem.progress(sc7)["held"] == "failed"
          and "出错太多次" in p14.mem.progress_text(sc7) and p14.mem.spend_info()["failed_out"],
          "今天失败满「每天最多几次」（20）：今天不再试（失败不扣次数，可超时的那几次服务商多半照样收钱）", p14.mem.progress_text(sc7))
    it14 = CK.chk_spend({"mode": "standalone", "schema": f13["schema"], "spend": p14.mem.spend_info()})
    check(it14["status"] == "warn" and "失败太多次" in it14["title"] and "收钱" in it14["why"], "体检：写明失败不扣次数、可超时的多半照样收钱", it14)

    # ═════════ 15 4.30 定时 / 后台任务唤醒 ═════════
    print("\n[15 4.30 定时 / 后台任务唤醒：不当成有人说话（复查 22）]")
    p15 = make(None, Ctx(admins=("astrbot",)))
    cron = Ev("astrbot", "[System] 定时任务：提醒大家喝水", card="System", umo=P_G1)
    cron.event_kind, cron.source = "agent_wakeup", "cron"
    cron.message_obj.raw_message = None
    await p15.on_message(cron)
    check("System" not in json.dumps(p15.mem.store.data["protect"], ensure_ascii=False) and not p15.mem.store.data["taboos"],
          "定时唤醒（发送人 astrbot / System，AstrBot 默认管理员就是 astrbot）：不把「System」记成受保护的名字", p15.mem.store.data["protect"])
    home15 = p15.mem.store.add(fact("阿木 住在杭州"))
    await turn(p15, Ev(AMU, "我住在哪来着"), reply="你住在杭州呀")
    bg = Ev(AMU, "<system_reminder>后台任务：查好了杭州天气</system_reminder> 你记错了", card="阿木")
    bg.event_kind, bg.source = "agent_wakeup", "background_task"
    await p15.on_message(bg)
    check(p15.mem.watch and not home15.get("disputed"), "后台任务的唤醒事件照抄了他的发送人、正文是系统文字：不算他的「下一句」（watch 还在）", home15)
    rq = req(bg.message_str)
    hits0 = home15.get("hits")
    await p15.on_llm_req(bg, rq)
    check(home15.get("hits") == hits0 and next(iter(p15.mem.watch.values()))["ids"] == [home15["id"]],
          "不是真人发的走到回话请求：不加 hits、不顶掉他真实那一轮的 watch", (home15.get("hits"), p15.mem.watch))
    p15g = make({"main": {"groups": [G2]}, "extract": {"every_rounds": 50, "daily_max": 50}}, Ctx(admins=("astrbot",)))
    wake_g = Ev("astrbot", "[System] 定时任务", card="System", umo=P_G1)
    check(not p15g.mem.allowed(wake_g) and p15g.mem.allowed(Ev(AMU, "在吗", umo=P_G2, gid="")),
          "群里的定时唤醒（get_group_id 是空的）：群号从 umo 里认，不当成私聊绕过「只在这些群里用」", "")

    # ═════════ 16 天使之心改写了 req.prompt ═════════
    print("\n[16 天使之心把 req.prompt 改成多人对话稿（复查 23）]")
    p16 = make()
    ev16 = Ev(AMU, "我明天要去杭州", gid=G1)
    await p16.on_message(ev16)
    r16 = req(f"[#1 群友: 小橙 (ID: {XC})]10:00: 我家养了一只柯基\n[#2 群友: 阿木 (ID: {AMU})]10:01: 我明天要去杭州\n请引用上面的消息回答")
    await p16.on_llm_req(ev16, r16)
    ln16 = [x["text"] for x in (p16.mem.pending.get(P_G1) or {}).get("lines", [])]
    check(ln16 == ["我明天要去杭州"] and not any(has_id(x, n) for x in ln16 for n in IDS) and not any("柯基" in x for x in ln16),
          "记的是阿木自己说的那句（event.message_str），不是改写过的多人稿：没有别人的话、没有号码", ln16)
    p16t = make()
    p16t.mem.store.add(fact("阿木 和前任分手了", scope=P_G1))
    await p16t.on_message(Ev(AMU, "以后别提前任了", gid=G1))
    ev16b = Ev(AMU, "前任那边最近怎么样", gid=G1)
    await p16t.on_message(ev16b)
    r16b = req(f"[#1 群友: 小橙 (ID: {XC})]: 你还记得阿木的前任吗\n[#2 群友: 阿木 (ID: {AMU})]: 前任那边最近怎么样")
    await p16t.on_llm_req(ev16b, r16b)
    check("分手" not in blk(r16b), "多人稿里别人的「还记得…吗」：不算阿木明着问，他自己的禁忌照样挡住", blk(r16b))
    check(MM.MemoryMod.own_words(types.SimpleNamespace(message_str="ai 你好"), req("你好")) == "你好"
          and MM.MemoryMod.own_words(types.SimpleNamespace(message_str=""), req("图片里写的字")) == "图片里写的字"
          and MM.MemoryMod.own_words(types.SimpleNamespace(message_str="你好"), req("请用中文回答：你好")) == "你好",
          "own_words：AstrBot 去掉唤醒前缀的那份照用；message_str 空才退回 req.prompt；加了前缀的请求不用")

    # ═════════ 17 文转图 / 语音 / send_message_to_user ═════════
    print("\n[17 文转图 / 语音 / send_message_to_user：照样算回过（复查 24 / 28）]")
    p17 = make()
    h17 = p17.mem.store.add(fact("阿木 住在杭州"))
    e17 = Ev(AMU, "我住在哪来着")
    await p17.on_message(e17)
    await p17.on_llm_req(e17, req(e17.message_str))
    e17.result = Result(chain=[Image()])   # 开了文转图：发出去的只剩一张图
    await p17.after_sent(e17)
    await p17.on_message(Ev(AMU, "你记错了"))
    check(h17.get("disputed") == 1, "文转图（链里只剩一张图、拿不到字）：照样算机器人回过了，他的「你记错了」认得出（以前永远等不到）", h17)
    p17b = make()
    e17b = Ev(AMU, "今天去哪玩")
    await p17b.on_message(e17b)
    await p17b.on_llm_req(e17b, req(e17b.message_str))
    e17b.result = Result("去西湖边走走吧")
    await p17b.on_decorating(e17b)          # 发送前：存下原文
    e17b.result.chain = [Image()]           # 之后 AstrBot 做文转图
    await p17b.after_sent(e17b)
    bot17 = [x["text"] for x in p17b.mem.pending[P_AMU]["lines"] if x.get("role") == "assistant"]
    check(bot17 == ["去西湖边走走吧"], "发送前那一下存了原文：文转图以后 after_sent 照样记下机器人说的", bot17)
    p17c = make()
    e17c = Ev(AMU, "说点什么")
    await p17c.on_message(e17c)
    await p17c.on_llm_req(e17c, req(e17c.message_str))
    e17c.result = Result(chain=[Record("你好呀"), Plain("你好呀"), Record("今天天气不错"), Plain("今天天气不错")])
    await p17c.after_sent(e17c)
    bot17c = [x["text"] for x in p17c.mem.pending[P_AMU]["lines"] if x.get("role") == "assistant"]
    check(bot17c == ["你好呀今天天气不错"], "TTS「语音、文字都发」（Record + 同文 Plain）：只记一份（不成「AABB」）", bot17c)
    p17d = make()
    h17d = p17d.mem.store.add(fact("阿木 住在杭州"))
    e17d = Ev(AMU, "我住在哪来着")
    await p17d.on_message(e17d)
    await p17d.on_llm_req(e17d, req(e17d.message_str))
    e17d.result = Result("你住在杭州")
    e17d.set_extra("_send_message_to_user_current_session_plain_texts", ["你住在杭州"])
    await p17d.on_decorating(e17d)   # 跟 send_message_to_user 发过的一样：after_message_sent 不会来
    bot17d = [x["text"] for x in p17d.mem.pending[P_AMU]["lines"] if x.get("role") == "assistant"]
    await p17d.on_message(Ev(AMU, "不对"))
    check(bot17d == ["你住在杭州"] and h17d.get("disputed") == 1,
          "模型用 send_message_to_user 发过、最终回复一样（after_message_sent 不来）：发送前那一下就当发完了", (bot17d, h17d.get("disputed")))
    err = Ev(AMU, "在吗")
    await p17d.on_message(err)
    await p17d.on_llm_req(err, req("在吗"))
    err.result = Result("LLM 响应错误: 连不上")
    await p17d.after_sent(err)
    check(not any("LLM 响应错误" in x["text"] for x in p17d.mem.pending[P_AMU]["lines"]), "AstrBot 的报错文案：照旧不记成机器人说的话")

    # ═════════ 18 私聊里被拒的体检 ═════════
    print("\n[18 私聊里被拒的体检：告诉他下一步（复查 18）]")
    p18 = make(None, Ctx(admins=("astrbot",)))
    out18 = p18.checkup.cmd(Ev(XC, "/记忆 体检", card="小橙"))
    check(out18.startswith(CM.DENY) and CM.DENY_PRIVATE_HINT in out18 and "管理员 ID" in out18 and "/sid" in out18,
          "AstrBot 管理员里一个 QQ 号都没有（默认 astrbot）：私聊被拒时多一句「管理员 ID 填你的 QQ 号（私聊发 /sid 看）」", out18)
    p18b = make(None, Ctx(admins=(WANG,)))
    check(p18b.checkup.cmd(Ev(XC, "/记忆 体检", card="小橙")) == CM.DENY, "管理员里有 QQ 号：照旧只回那一句")
    sch = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
    mh = sch["main"]["hint"]
    check("第一次用：" in mh and "当群主的群里发 /记忆 体检" in mh and "面板最上面那句话" in mh and "LivingMemory" not in mh and len(mh) <= 80,
          "「第一次用」那句：指到装完就能用的地方（自己当群主的群、面板最上面那句话）；第一屏不提 LivingMemory；不超过 80 字", mh)

    # ═════════ 19 各配置文件的时区 ═════════
    print("\n[19 各配置文件的时区跟本插件不一样（4.30，复查 29）]")
    base19 = {"astrbot": "4.30.0b2", "schema": sch, "tz": {"label": "北京时间", "name": "Asia/Shanghai"}}
    same = dict(base19, tz_profiles=[{"name": "默认", "tz": "Asia/Shanghai", "same": True}, {"name": "群专用", "tz": "Asia/Chongqing", "same": True}])
    diff = dict(base19, tz_profiles=[{"name": "默认", "tz": "Asia/Shanghai", "same": True}, {"name": "海外群", "tz": "America/New_York", "same": False}])
    i_same, i_diff = CK.chk_tz_profiles(same), CK.chk_tz_profiles(diff)
    check(i_same["status"] == "ok" and i_diff["status"] == "warn" and "海外群" in i_diff["now"] and i_diff["ref"] == "astrbot:timezone",
          "4.30、有一份配置文件的时区不一样：警告（用那份配置的会话，半夜前后日期可能差一天）；名字不同偏移一样的不算", (i_same, i_diff))
    check(CK.chk_tz_profiles(dict(diff, astrbot="4.29.4")) == [] and CK.chk_tz_profiles(dict(base19, tz_profiles=same["tz_profiles"][:1])) == [],
          "4.29（一律用默认配置）、只有一份配置：不报")
    p19 = make()
    p19.context.astrbot_config_mgr = types.SimpleNamespace(confs={"default": {"timezone": "Asia/Shanghai"}, "c2": {"timezone": "Asia/Tokyo"}},
                                                           get_conf_list=lambda: [{"id": "c2", "name": "日本群"}])
    tzp = p19.checkup._tz_profiles()
    check([(x["name"], x["same"]) for x in tzp] == [("默认", True), ("日本群", False)], "体检收集事实：按现在的 UTC 偏移比（东京 +9 ≠ 本插件 +8）", tzp)

    # ═════════ 20 跨过零点 ═════════
    print("\n[20 等模型的时候跨过零点：零点后记下的计数不丢（复查 7）]")
    T = [dt.datetime(2026, 11, 26, 23, 59, 50, tzinfo=dt.timezone(dt.timedelta(hours=8))).timestamp()]   # 北京时间零点前 10 秒
    cut = {}

    async def slow_reply(prompt):
        T[0] += 20   # 模型回来的时候已经过了零点
        p20.mem.store.bump("explicit", now=T[0])   # 等模型的这会儿有人明说了「记住」（今天的数按新的一天记）
        cut["day"] = p20.mem.store.today(T[0])["day"]
        return json.dumps({"facts": []})

    p20 = make({"extract": {"every_rounds": 1, "daily_max": 50, "tz": "UTC+8"}}, Ctx(reply=slow_reply))
    p20.mem.store.clock = lambda: T[0]
    orig_time = MM.time
    MM.time = types.SimpleNamespace(time=lambda: T[0])
    try:
        p20.mem.pending[P_AMU] = {"lines": [{"mid": "1", "uid": AMU, "name": "阿木", "role": "user", "text": "我在学吉他", "ts": T[0]}],
                                  "last": T[0], "fail_at": 0.0, "fails": 0}
        day0 = p20.mem.store.today(T[0])["day"]
        p20.mem._maybe_extract(P_AMU, T[0])
        await settle(p20)
        today20 = dict(p20.mem.store.today(T[0]))
    finally:
        MM.time = orig_time
    check(day0 != cut.get("day") and today20["day"] == cut.get("day") and today20.get("explicit") == 1 and today20.get("calls") == 1,
          "提炼跨过零点：调完以后按现在的时刻记次数 —— 零点后记下的（明说「记住」的次数）还在，今天调了 1 次（以前会先重置回昨天、再重置，全丢）",
          (day0, cut.get("day"), today20))

    # ═════════ 21 e2e 测出来的：禁忌马上落盘 ═════════
    print("\n[21 他明说的禁忌马上落盘（AstrBot 收到 SIGTERM 时不跑插件的 terminate：e2e 重启测出来的）]")
    p21 = make()
    mj = p21.data_dir / "memory.json"
    await p21.on_message(Ev(AMU, "以后别叫我小木头了"))
    disk = json.loads(mj.read_text(encoding="utf-8")) if mj.exists() else {}
    check(any(t.get("what") == "小木头" and t.get("uid") == AMU for t in disk.get("taboos") or []),
          "记下禁忌的那一下就写进 memory.json（不等 5 秒一次的存档循环：进程被直接杀掉也不丢）", disk.get("taboos"))

    for pl in LIVE:
        try:
            await pl.terminate()
        except Exception as e_:  # noqa: BLE001
            print("  terminate 出错：", repr(e_))


asyncio.run(main())
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
