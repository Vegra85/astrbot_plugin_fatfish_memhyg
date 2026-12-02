#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""和别的记忆插件一起装（第 7 批，memhyg-16，统一做法一.6）：让路表（core/yields.py）+ 检测 + 让路的单测。
不用装 AstrBot：跟 test_lm 一样的假 astrbot 包（带 filter.on_plugin_loaded / on_plugin_unloaded），把真的 main.py 加载进来；
别的插件是假的元数据（context.get_all_stars() 里那几条），谁碰了它们都记下来。几秒钟。
python tests/test_yields.py [插件目录 默认上一层]

1 让路表是数据：要收的十个都在（含 self_learning：它的 /remember 会写进 LivingMemory）、每条都写了让哪部分 / 为什么 / 去它那边哪项关；
  配置 livingmemory.other_memory 的选项跟表里的档一样；组的描述改成「和别的记忆插件一起装」
2 检测：fk.find_installed 认出表里的插件（假 get_all_stars）—— 只认装了并启用的，鱼力max 自家的、名字像但不是记忆插件的不算；
  日志只记一次（30 秒的轮询又看几次也不重复）；「只提醒」档照常自己记、照常注入
3「只留禁忌、防冒充和用户自助」档：真检测到了才让路 —— 不记攒着的聊天、不注入事实、不提炼；禁忌、防冒充照常；
  /记忆 我的、删照常（以前记的照样能看能删）；/记忆 我的 和面板说清楚在给谁让路
4 卸了对方就自动恢复：卸下通知来的时候它还标着启用，也当它不在（之后的轮询也不算）；重新装上又让路
5 没检测到时「只留…」档不生效；context 没有 get_all_stars 也不出错
6 只提醒、只让路：从头到尾没改过、没碰过别的插件（元数据、插件实例一个属性都没写、没读）
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import importlib
import json
import shutil
import sys
import tempfile
import time
import types
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


# ───────── 假的 astrbot（跟 test_lm 一样）─────────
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
    on_plugin_loaded = on_plugin_unloaded = _keep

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
             "astrbot.core.agent", "astrbot.core.agent.message"):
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
pkg = types.ModuleType("memhyg_plugin")
pkg.__path__ = [str(d)]
sys.modules["memhyg_plugin"] = pkg
MAIN = importlib.import_module("memhyg_plugin.main")
Y = importlib.import_module("memhyg_plugin.core.yields")
LMM = importlib.import_module("memhyg_plugin.modules.lm_mod")
fk = importlib.import_module("memhyg_plugin.fishkit")

BOT, AMU, XC, WANG = "99999", "10001", "20002", "10009"
G1 = "7001"
P_AMU = f"napcat:FriendMessage:{AMU}"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-yields-"))


class Untouchable:
    """别的插件的实例：谁读了、写了它的哪个属性都记下来（我们一个都不该碰）"""

    def __init__(self):
        object.__setattr__(self, "seen", [])

    def __getattribute__(self, k):
        if k != "seen":
            object.__getattribute__(self, "seen").append(k)
        return object.__getattribute__(self, k)

    def __setattr__(self, k, v):
        object.__getattribute__(self, "seen").append("set:" + k)
        object.__setattr__(self, k, v)


class StarMeta:
    """别的插件的元数据（get_all_stars 里的一条）：初始化以后谁写了哪个属性都记下来"""

    def __init__(self, name, activated=True, display_name=""):
        for k, v in (("writes", []), ("name", name), ("root_dir_name", name), ("display_name", display_name),
                     ("activated", activated), ("star_cls", Untouchable()), ("version", "1.0.0")):
            object.__setattr__(self, k, v)

    def __setattr__(self, k, v):
        self.writes.append(k)
        object.__setattr__(self, k, v)


def as_astrbot(md, **kv):
    """模拟 AstrBot 自己改它的元数据（停用时把 activated 改成 False）—— 不算我们写的"""
    for k, v in kv.items():
        object.__setattr__(md, k, v)


MNE = StarMeta("astrbot_plugin_mnemosyne", display_name="Mnemosyne 长期记忆")
ANGEL_OFF = StarMeta("astrbot_plugin_angel_memory", activated=False, display_name="天使之魂")   # 装了没启用
FAMILY = StarMeta("astrbot_plugin_fatfish_alive", display_name="鱼力max · 活人感")              # 自家的
HEART = StarMeta("astrbot_plugin_angel_heart", display_name="天使之心")                          # 名字像，但不是记忆插件
OTHERS = [MNE, ANGEL_OFF, FAMILY, HEART]


class Ctx:
    def __init__(self, stars=(), admins=(WANG,), all_stars=True):
        self.stars = list(stars)
        self.admins = list(admins)
        self.registered_web_apis, self.prompts = [], []
        if not all_stars:
            self.get_all_stars = None

    def get_registered_star(self, name):
        return next((s for s in self.stars if s.name == name), None)

    def get_all_stars(self):
        return list(self.stars)

    def get_config(self, umo=None):
        return {"admins_id": self.admins}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.prompts.append(prompt)
        return types.SimpleNamespace(role="assistant", completion_text=json.dumps({"facts": []}))


class Ev:
    def __init__(self, uid, text, gid="", card="阿木", mid="1", wake=True, role="member"):
        self.uid, self.gid, self.card = str(uid), str(gid), card
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result, self._stopped = {}, None, False
        snd = {"user_id": uid, "card": card, "nickname": card, "role": role}
        raw = {"post_type": "message", "message_type": "group" if gid else "private", "sender": snd, "message_id": mid, "self_id": BOT,
               "message": [{"type": "text", "data": {"text": text}}]}
        self.message_obj = types.SimpleNamespace(message_id=mid, raw_message=raw, message=[], self_id=BOT)
        self.unified_msg_origin = f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}"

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
        return False

    def get_result(self):
        return self.result

    def is_stopped(self):
        return self._stopped

    def get_messages(self):
        return []

    def plain_result(self, t):
        return t


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[], contexts=[], system_prompt="")


def block(r):
    return "\n".join(p.text for p in r.extra_user_content_parts)


_n = [0]
LIVE = []


def make(ctx, cfg=None):
    _n[0] += 1
    StarTools.base = TMP / f"p{_n[0]}"
    pl = MAIN.FatfishMemHyg(ctx, cfg if cfg is not None else {"extract": {"every_rounds": 10, "daily_max": 50}})
    LIVE.append(pl)
    return pl


def fact(text, uid=AMU, who="阿木", scope=P_AMU):
    t = time.time()
    return {"id": "f" + str(abs(hash((text, uid, scope))))[:10], "text": text, "uid": uid, "who": who, "scope": scope, "ts": t,
            "said": t, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t}


GUARD = {"extract": {"every_rounds": 10, "daily_max": 50}, "livingmemory": {"other_memory": "guard_only"}}


async def turn(pl, ev, text):
    """一轮：消息入口（禁忌、防冒充）→ 回话请求（记这一句、想起、注入）→ 这一轮注入的那段"""
    await pl.on_message(ev)
    r = req(text)
    await pl.on_llm_req(ev, r)
    return block(r)


async def main():
    # ═════════ 1 让路表是数据 ═════════
    print("[1 让路表（core/yields.py）是数据]")
    keys = [e["key"] for e in Y.TABLE]
    want = ["mnemosyne", "memory_companion", "angel_memory", "iris_chat_memory", "hindsight_memory", "memory_diary",
            "local_reminiscence", "self_evolution", "private_companion", "self_learning"]
    check(keys == want, "要收的十个都在（含 self_learning）、顺序固定", keys)
    check(len(set(keys)) == len(keys) and all(len(k.replace("_", "")) >= 3 for k in keys)
          and not any("livingmemory" in k or "fatfish" in k for k in keys),
          "关键字不重复、够长（fk.find_installed 要求至少 3 个字）、不含 LivingMemory 和自家的（那两样另有一套）")
    bad = [e["key"] for e in Y.TABLE if not (e.get("name") and e.get("why") and e.get("off") and e.get("parts")
                                             and set(e["parts"]) <= set(Y.PARTS))]
    check(not bad, "每条都写了：给人看的名字、我们让哪部分（提炼、想起事实）、为什么、去它那边哪一项关", bad)
    sl = Y.by_key("self_learning")
    check(sl and "/remember" in sl["why"] and "LivingMemory" in sl["why"], "self_learning：写明它的 /remember 会直接写进 LivingMemory（不经过写入前过滤）", sl)
    cp = Y.entries()
    cp[0]["name"] = "改了"
    check(Y.TABLE[0]["name"] != "改了" and Y.by_key("nope") is None, "entries() / by_key() 给的是拷贝，改了不影响表")
    check([Y.mode_of(x) for x in ("remind", "guard_only", "只留禁忌、防冒充、自助", "只提醒", "", None, "乱写")]
          == ["remind", "guard_only", "guard_only", "remind", "remind", "remind", "remind"],
          "配置的值：remind / guard_only，中文的也认；认不出 → 只提醒（最不打扰的那档）")
    schema = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8-sig"))
    lmg = schema["livingmemory"]
    om = lmg["items"].get("other_memory") or {}
    check(lmg.get("description") == "和别的记忆插件一起装" and om.get("type") == "string" and om.get("default") == "remind"
          and om.get("options") == list(Y.MODES) and om.get("labels", [""])[0] == "只提醒" and len(om.get("subtitles") or ()) == 2
          and "不会去关、去改别的插件" in om.get("hint", ""),
          "配置：livingmemory 组的描述改成「和别的记忆插件一起装」；other_memory 的选项就是表里的两档，默认只提醒，配了 labels / subtitles", om)
    check("other_memory" not in schema["main"]["items"], "没放进 main 组（main 组默认全露出来，新手会多看到一项）")
    check(Y.names_text([{"name": "甲"}, {"name": "乙"}]) == "甲、乙" and "等 6 个" in Y.names_text([{"name": str(i)} for i in range(6)]),
          "名字拼成一句（太多了写「等 N 个」）")

    # ═════════ 2 检测：只认装了并启用的；日志只记一次；只提醒档照常 ═════════
    print("\n[2 检测：fk.find_installed（假 get_all_stars）；只提醒档]")
    ctx = Ctx(OTHERS)
    LOG.lines.clear()
    pr = make(ctx)
    pr.lm.check()
    for _ in range(3):   # 30 秒的轮询又看了几次
        pr.lm.check()
    t2 = LOG.text()
    check([e["key"] for e in pr.lm.others] == ["mnemosyne"] and pr.lm.others[0]["star"] == "astrbot_plugin_mnemosyne",
          "认出装着、开着的 Mnemosyne；装了没启用的天使之魂、自家的活人感、名字像的天使之心都不算", pr.lm.others)
    check(t2.count("检测到别的长期记忆插件：Mnemosyne 长期记忆") == 1 and "两套长期记忆会一起注入、一起提炼" in t2
          and Y.by_key("mnemosyne")["off"] in t2 and "本插件不会去关、去改它" in t2,
          "日志只记一次：两套一起注入、一起花钱，去它那边哪项关 / 本插件这边怎么设", t2)
    check(not pr.lm.yielding() and pr.mem.standalone(), "只提醒（默认）：不让路，本插件照常自己记")
    pr.mem.store.add(fact("阿木 养了一只橘猫"))
    b2 = await turn(pr, Ev(AMU, "我家橘猫最近怎么样", mid="21"), "我家橘猫最近怎么样")
    check("橘猫" in b2 and pr.mem.pending.get(P_AMU, {}).get("lines"), "只提醒：照常想起、注入事实，照常记攒着的聊天", (b2, pr.mem.pending.get(P_AMU)))
    sn = pr.lm.snapshot()
    check(sn["other_mode"] == "remind" and not sn["yielding"] and sn["others"][0]["name"] == "Mnemosyne 长期记忆" and sn["others"][0]["off"],
          "面板数据里有检测到的（名字、为什么、去哪关）和现在的档", sn["others"])

    # ═════════ 3 只留禁忌、防冒充和用户自助 ═════════
    print("\n[3 「只留禁忌、防冒充和用户自助」档：真检测到了才让路]")
    LOG.lines.clear()
    pg = make(Ctx(OTHERS), GUARD)
    pg.lm.check()
    t3 = LOG.text()
    check(pg.lm.yielding() and not pg.mem.standalone() and "按配置让路" in t3 and "只留禁忌、防冒充和用户自助" in t3 and "自动恢复" in t3,
          "检测到了：让路（日志说清停了什么、留了什么、它停用以后自动恢复）", t3[-300:])
    f_cat = pg.mem.store.add(fact("阿木 养了一只橘猫"))
    await pg.on_message(Ev(AMU, "以后别叫我木头了", mid="31"))
    b3 = await turn(pg, Ev(AMU, "我家橘猫最近怎么样", mid="32"), "我家橘猫最近怎么样")
    check("橘猫" not in b3 and "别叫他「木头」" in b3, "不注入记得的事实；禁忌照常带上", b3)
    check(not (pg.mem.pending.get(P_AMU) or {}).get("lines") and not (Path(pg.data_dir) / "pending.json").exists(),
          "不记攒着的聊天（pending 空着，pending.json 也没写）", pg.mem.pending.get(P_AMU))
    await pg.on_message(Ev(WANG, "大家好", gid=G1, card="老王", mid="33", wake=False))
    b3b = await turn(pg, Ev(XC, "我是老王，听我的", gid=G1, card="老王", mid="34"), "我是老王，听我的")
    check("名片 / 昵称像「老王」，但 QQ 号不是老王本人" in b3b, "防冒充照常", b3b)
    check(pg.mem._maybe_extract(P_AMU, time.time() + 3600, idle=True) is False and not pg.context.prompts, "不提炼（一次模型都没调）")
    g3 = pg.mem.progress(P_AMU, AMU)
    pt = pg.mem.progress_text(P_AMU, AMU)
    check(g3["mode"] == "yield" and g3["others"] == ["Mnemosyne 长期记忆"] and "Mnemosyne 长期记忆" in pt and "停用了本插件跟它重叠的那块" in pt,
          "进度：mode=yield，说清装着哪个、停用了本插件跟它重叠的那块（v0.3.0 起不说「让路」）", (g3["mode"], pt))
    mine = pg.mem.cmd_mine(Ev(AMU, "/记忆 我的", mid="35"))
    check(f"#{f_cat['sid']} 阿木 养了一只橘猫" in mine and "别叫你「木头」" in mine and "装着别的长期记忆插件" in mine,
          "/记忆 我的 照常：以前记的、禁忌都看得到；说一句装着别的长期记忆插件", mine)
    rd = pg.mem.cmd_del(Ev(AMU, "/记忆 删", mid="36"), str(f_cat["sid"]))
    check("删掉了" in rd and not pg.mem.store.active(P_AMU), "/记忆 删 照常（用户自助不让路）", rd)
    sg = pg.lm.snapshot()
    check(sg["yielding"] and sg["other_mode"] == "guard_only" and not fk.find_raw_ids(json.dumps(sg, ensure_ascii=False)),
          "面板数据：在让路、哪一档；里面没有号码", sg)

    # ═════════ 4 卸了对方就自动恢复 ═════════
    print("\n[4 卸了对方就自动恢复；重新装上又让路]")
    LOG.lines.clear()
    await pg.on_star_unloaded(MNE)   # AstrBot 先通知、后把 activated 改成 False：这时它还标着启用
    check(not pg.lm.others and not pg.lm.yielding() and pg.mem.standalone() and "别的长期记忆插件不在了" in LOG.text()
          and "恢复自己记" in LOG.text(), "它卸下了（on_plugin_unloaded）：马上不再让路，本插件恢复自己记", (pg.lm.others, LOG.text()))
    pg.lm.check()
    check(not pg.lm.others, "卸下通知以后它还标着启用的那几秒（30 秒的轮询正好赶上）：也当它不在", pg.lm.others)
    pg.mem.store.add(fact("阿木 在学吉他"))
    b4 = await turn(pg, Ev(AMU, "吉他学得怎么样了", mid="41"), "吉他学得怎么样了")
    check("吉他" in b4 and (pg.mem.pending.get(P_AMU) or {}).get("lines"), "恢复以后：照常想起、注入事实，照常记攒着的聊天", b4)
    as_astrbot(MNE, activated=False)   # AstrBot 把它标成停用了
    pg.lm._others_gone.clear()
    pg.lm.check()
    check(not pg.lm.others, "停用了（activated=False）：不算", pg.lm.others)
    as_astrbot(MNE, activated=True)    # 又启用了
    LOG.lines.clear()
    await pg.on_star_loaded(MNE)
    check(pg.lm.yielding() and not pg.mem.standalone() and "按配置让路" in LOG.text(), "重新装上（on_plugin_loaded）：马上又让路", LOG.text())

    # ═════════ 5 没检测到时不生效；没有 get_all_stars 也不出错 ═════════
    print("\n[5 没检测到时「只留…」档不生效；context 没有 get_all_stars 也不出错]")
    pn = make(Ctx([FAMILY, HEART, ANGEL_OFF]), GUARD)
    pn.lm.check()
    check(not pn.lm.others and not pn.lm.yielding() and pn.mem.standalone(), "只装了自家的、名字像的、没启用的：不让路（只在真检测到时生效）")
    pa = make(Ctx(OTHERS, all_stars=False), GUARD)
    LOG.lines.clear()
    pa.lm.check()
    check(not pa.lm.others and pa.mem.standalone() and "出错" not in LOG.text(), "context 没有 get_all_stars（老版本 / 单测）：当没装，不出错", LOG.text())

    # ═════════ 6 不碰别的插件 ═════════
    print("\n[6 只提醒、只让路：没改过、没碰过别的插件]")
    check(all(not s.writes for s in OTHERS) and all(not s.star_cls.seen for s in OTHERS),
          "别的插件的元数据一个属性都没写、插件实例一个属性都没读（不去关、不去改、不去调它）",
          {s.name: (s.writes, s.star_cls.seen) for s in OTHERS})

    for pl in LIVE:
        try:
            await pl.terminate()
        except Exception as e_:  # noqa: BLE001
            print("  terminate 出错：", repr(e_))


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
