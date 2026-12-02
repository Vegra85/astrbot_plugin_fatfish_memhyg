#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LivingMemory 卫生层跟上新版（第 7 批，memhyg-01 / 15）：AstrBot 这一层（modules/lm_mod.py + main.py）的单测。
不用装 AstrBot、也不用装 LivingMemory：假的 astrbot 包（比 test_entry 多 filter.on_plugin_loaded / on_plugin_unloaded）、
假的 LivingMemory（处理器、记忆引擎、ConfigManager 都是编的），把真的 main.py 加载进来。几秒钟。
python tests/test_lm.py [插件目录 默认上一层]

1 版本两档：2.9.1 测过（在真 AstrBot 上跑过，日志开头跟以前一字不差）；2.15.0（只读过代码）、2.12.0 能挂没测过（照样挂，日志 / 面板带标注）；
  3.1.0 不挂，日志仍写「写入前过滤：没挂（版本 3.1.0 不在测过的范围」
2 写入前：它的总结里带用户档案的更新（profile_updates）→ 洗过才交回去，统计进今天的 lm.profile_dropped、日志写一句
3 召回后的运行时自检：新格式照常按遗忘曲线处理；只有档案的块不算改版；有「记忆 #」行却一条都认不出 →
  状态变成「它带给模型的那段格式变了，没在做」、面板不再显示「开」、日志只记一次；它换了版本才重新试
4 on_plugin_loaded / on_plugin_unloaded：两个钩子注册上了；LivingMemory 装上就立刻挂、卸下就立刻卸（卸下通知来的时候它还标着启用，
  之后 30 秒的轮询也不挂回去）；重新装上（新实例）照常挂；处理器还没初始化好 → 隔几秒再看（wait_ready）；已经停用的旧实例什么都不做
5 LivingMemory 私聊记忆（假 engine）：签名对得上、版本测过、作用域 legacy / session 才显示；私聊里列前 10 条，号码打码，编号带 L；
  群里、没测过的版本、签名对不上、作用域 user、关了按会话隔离、引擎还没好、读出错：整块不显示（/记忆 我的 跟以前一样）；
  /记忆 删 L<id> 先回预览，2 分钟内确认才调 archive_memories（audit 带 archived_by、reason），过期了重新预览；
  只能删 session_id 是他自己私聊会话的那几条（别人的、群里的、归档过的都「没有」）；群里、指了别人、没测过的版本：不删
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import importlib
import json
import re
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


# ───────── 假的 astrbot：main.py 用到的几样 + on_plugin_loaded / on_plugin_unloaded ─────────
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


REG = {"loaded": [], "unloaded": []}


class _Filter:
    class EventMessageType:
        ALL = "ALL"
        GROUP_MESSAGE = "GROUP_MESSAGE"

    @staticmethod
    def _keep(*_a, **_k):
        return lambda fn: fn

    event_message_type = on_astrbot_loaded = on_llm_request = on_llm_response = after_message_sent = _keep

    @staticmethod
    def on_plugin_loaded(**_k):
        def deco(fn):
            REG["loaded"].append(fn.__name__)
            return fn
        return deco

    @staticmethod
    def on_plugin_unloaded(**_k):
        def deco(fn):
            REG["unloaded"].append(fn.__name__)
            return fn
        return deco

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
LMM = importlib.import_module("memhyg_plugin.modules.lm_mod")
K = importlib.import_module("memhyg_plugin.core.lmhook")
fk = importlib.import_module("memhyg_plugin.fishkit")

BOT, AMU, XC, WANG = "99999", "10001", "20002", "10009"
G1 = "7001"
P_AMU, P_XC, P_G1 = f"napcat:FriendMessage:{AMU}", f"napcat:FriendMessage:{XC}", f"napcat:GroupMessage:{G1}"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-lm-"))
DAY = 86400.0
LM_MOD = "data.plugins.astrbot_plugin_livingmemory.main"


class FakeConst:
    MEMORY_INJECTION_HEADER = "<RAG-Faiss-Memory>"
    MEMORY_INJECTION_FOOTER = "</RAG-Faiss-Memory>"


sys.modules["data.plugins.astrbot_plugin_livingmemory.core.base.constants"] = FakeConst   # 它自己的常量（召回那部分读它核对头尾）


class Proc:
    """它的记忆处理器：总结完带用户档案的更新（2.11 起默认开）"""

    def __init__(self):
        self.calls = 0

    async def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        self.calls += 1
        return ("阿木明天要考高数", {"key_facts": ["阿木明天要考高数"], "summary_schema_version": "v2",
                                    "profile_updates": [{"section": "basic", "field": "性格", "value": "急躁", "operation": "set",
                                                         "evidence": [1], "confidence": 0.9},
                                                        {"section": "status", "field": "近况", "value": "明天要考高数", "operation": "set",
                                                         "evidence": [1], "confidence": 0.8}]}, 0.6)


class Engine:
    """它的记忆引擎：只有那两个公开方法（签名照 2.15：list_memories_page 全是按名字传的，archive_memories(memory_ids, *, audit)）"""

    def __init__(self, docs=(), boom=False):
        self.docs = [dict(x, meta=dict(x["meta"])) for x in docs]
        self.boom, self.calls = boom, []

    async def list_memories_page(self, *, session_id=None, keyword="", status="all", memory_type=None, scope=None, channel_id=None,
                                 sort_key="created_desc", page=1, page_size=20):
        self.calls.append(("list", session_id, keyword, status, page, page_size))
        if self.boom:
            raise RuntimeError("它的库读不了")
        rows = [x for x in self.docs if not session_id or x["meta"].get("session_id") == session_id]
        if status and status != "all":
            rows = [x for x in rows if x["meta"].get("status", "active") == status]
        if keyword:
            rows = [x for x in rows if str(x["id"]) == keyword or keyword in x["text"]]
        rows.sort(key=lambda x: -x["meta"].get("create_time", 0))
        off = (max(1, page) - 1) * page_size
        items = [{"id": x["id"], "doc_id": f"d{x['id']}", "text": x["text"], "metadata": json.dumps(x["meta"], ensure_ascii=False),
                  "created_at": None, "updated_at": None} for x in rows[off: off + page_size]]
        return {"items": items, "total": len(rows), "page": page, "page_size": page_size, "has_more": off + page_size < len(rows)}

    async def archive_memories(self, memory_ids, *, audit=None):
        self.calls.append(("archive", list(memory_ids), dict(audit or {})))
        n = 0
        for x in self.docs:
            if x["id"] in memory_ids and x["meta"].get("status", "active") != "archived":
                x["meta"].update(audit or {})
                x["meta"]["status"] = "archived"
                n += 1
        return n


class EngineOld(Engine):
    """改了参数名的（它哪天改了接口）"""

    async def list_memories_page(self, *, session=None, status="all", page=1, page_size=20):
        return {"items": [], "total": 0}


class EngineLeaky(Engine):
    """按会话过滤坏掉了的（参数名对得上，但把别人的、群里的也一起给）：我们自己还要再对一遍 session_id"""

    async def list_memories_page(self, *, session_id=None, keyword="", status="all", memory_type=None, scope=None, channel_id=None,
                                 sort_key="created_desc", page=1, page_size=20):
        return await super().list_memories_page(session_id=None, keyword=keyword, status="all", page=page, page_size=page_size)


class CM:
    def __init__(self, mode="legacy", use_session=True):
        self.kv = {"filtering_settings.memory_scope_mode": mode, "filtering_settings.use_session_filtering": use_session}

    def get(self, key, default=None):
        v = self.kv.get(key)
        return default if v is None else v


def lm_star(version="2.15.0", proc="new", engine=None, mode="legacy", use_session=True):
    """假的 LivingMemory 元数据：每次一个新的插件实例（类名、模块名照它的样子：召回那部分按模块名找它的常量）"""
    cls = type("LivingMemoryPlugin", (), {})
    cls.__module__ = LM_MOD
    inst = cls()
    inst.initializer = types.SimpleNamespace(memory_processor=Proc() if proc == "new" else proc, memory_engine=engine)
    inst.config_manager = CM(mode, use_session)
    return types.SimpleNamespace(name=K.NAME, root_dir_name=K.NAME, display_name="LivingMemory", version=version, activated=True,
                                 star_cls=inst)


class Ctx:
    def __init__(self, lm=None, admins=(WANG,)):
        self.stars = {K.NAME: lm} if lm is not None else {}
        self.admins = list(admins)
        self.registered_web_apis, self.prompts = [], []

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

    def is_private_chat(self):
        return not self.gid

    def get_messages(self):
        return []

    def plain_result(self, t):
        return t


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[], contexts=[], system_prompt="")


_n = [0]
LIVE = []


def make(ctx, cfg=None):
    _n[0] += 1
    StarTools.base = TMP / f"p{_n[0]}"
    pl = MAIN.FatfishMemHyg(ctx, cfg if cfg is not None else {})
    LIVE.append(pl)
    return pl


async def run(gen):
    """指令（async generator）→ 回的那几句"""
    return [x async for x in gen]


def when(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def new_block(entries, profile=""):
    body = "\n\n".join(f"记忆 #{i} · 重要性 {imp:.2f} · {when(ts)} · 话题 杂事\nParticipants: 阿木#0001\n{txt}"
                       for i, (imp, ts, txt) in enumerate(entries, 1))
    mid = f"{profile}\n\n" if profile else ""
    return f"<RAG-Faiss-Memory>\n以下是记忆。\n\n{mid}{body}\n\n以上是记忆。\n</RAG-Faiss-Memory>"


async def main():
    now = time.time()
    # ═════════ 1 版本两档 ═════════
    print("[1 版本两档：测过 / 能挂没测过 / 不挂]")
    LOG.lines.clear()
    p91 = make(Ctx(lm_star("2.9.1")))
    p91.lm.check()
    t91 = LOG.text()
    check(p91.lm.state["write"] and p91.lm.state["tier"] == "tested"
          and "检测到 LivingMemory 2.9.1：当它的卫生层 —— 写入前过滤：挂上了；召回后按遗忘曲线：不做（配置里没开（默认关））" in t91
          and "没实测过" not in t91, "2.9.1：测过 —— 挂上，日志开头跟以前一字不差、不带标注", t91[-300:])
    LOG.lines.clear()
    p15 = make(Ctx(lm_star("2.15.0")))
    p15.lm.check()
    t15 = LOG.text()
    check(p15.lm.state["write"] and p15.lm.state["tier"] == "untested"
          and "检测到 LivingMemory 2.15.0：当它的卫生层 —— 写入前过滤：挂上了" in t15 and "能挂，但 2.15.0 没实测过（实测过的是 2.9.1）" in t15,
          "2.15.0：只读过代码、没在真 AstrBot 上跑过 —— 照样挂上（写入前过滤不看这一档），日志带「没实测过」的标注", t15[-300:])
    LOG.lines.clear()
    p12 = make(Ctx(lm_star("2.12.0")))
    p12.lm.check()
    t12 = LOG.text()
    s12 = p12.lm.snapshot()
    check(p12.lm.state["write"] and s12["tier"] == "untested" and "没实测过" in s12["tier_why"]
          and "检测到 LivingMemory 2.12.0：当它的卫生层 —— 写入前过滤：挂上了" in t12 and "能挂，但 2.12.0 没实测过（实测过的是 2.9.1）" in t12,
          "2.12.0：能挂没测过 —— 照样挂上；日志末尾、面板（tier / tier_why）带标注", (t12[-300:], s12.get("tier_why")))
    LOG.lines.clear()
    p31 = make(Ctx(lm_star("3.1.0")))
    p31.lm.check()
    t31 = LOG.text()
    check(not p31.lm.state["write"] and p31.lm.state["tier"] == "out" and p31.lm.layer_active() and not p31.mem.standalone()
          and "写入前过滤：没挂（版本 3.1.0 不在测过的范围" in t31 and "本插件自己的提炼照样暂停" in t31 and "设成「不管它」" in t31,
          "3.1.0：不挂；日志原话照旧（本插件自己的提炼照样暂停、想自己记怎么改）", t31[-400:])

    # ═════════ 2 写入前：用户档案的更新 ═════════
    print("\n[2 写入前：它的总结里带用户档案的更新]")
    proc = p15.lm.md.star_cls.initializer.memory_processor
    LOG.lines.clear()
    msgs = [types.SimpleNamespace(sender_id=AMU, sender_name="阿木", role="user", timestamp=now - 60, content="明天要考高数")]
    _c, meta, _i = await proc.process_conversation(messages=msgs, is_group_chat=False, persona_id=None)
    pu = meta.get("profile_updates") or []
    # 插件按自己的钟（默认北京时间）把「明天」换成日期；按本机时区算的话，UTC 的机器（GitHub 上的）16 点以后差一天
    tm = importlib.import_module("memhyg_plugin.core.dates").local(now + DAY, p15.mem.store.tz_hours()).strftime("%m-%d")
    check(len(pu) == 1 and pu[0]["field"] == "近况" and tm in pu[0]["value"] and "明天" not in pu[0]["value"],
          "挂上以后：档案更新里「性格：急躁」整条拿掉、status 的「明天」换成日期，再交给它", pu)
    lmday = p15.mem.store.today().get("lm") or {}
    check(lmday.get("profile_dropped") == 1 and "用户档案的更新拦下 1 条" in LOG.text(),
          "今天的统计 lm.profile_dropped 记一笔、日志写「用户档案的更新拦下 1 条」", (lmday, LOG.text()[-200:]))

    # ═════════ 3 召回后的运行时自检 ═════════
    print("\n[3 召回后：新格式照常；只有档案不算改版；条目头认不出 → 「它带给模型的那段格式变了，没在做」]")
    cfg_r = {"livingmemory": {"recall_fade": True}}
    pr = make(Ctx(lm_star("2.15.0")), cfg_r)
    pr.lm.check()
    check(pr.lm.state["recall"] and pr.lm.snapshot()["recall"], "（准备）召回后按遗忘曲线开着：读它的常量核对过头尾")
    blk = new_block([(0.5, now - DAY, "小橙养了柯基"), (0.1, now - 9 * DAY, "老王去了上海")])
    r1 = req("最近怎么样")
    r1.extra_user_content_parts.append(TextPart(blk).mark_as_temp())
    pr.lm.on_llm_request(Ev(XC, "最近怎么样", card="小橙"), r1)
    got = r1.extra_user_content_parts[0].text if r1.extra_user_content_parts else ""
    check("小橙养了柯基" in got and "老王去了上海" not in got and got.endswith("</RAG-Faiss-Memory>") and pr.lm.state["recall"],
          "2.10 以后的条目头：照常按遗忘曲线（想不起来的拿掉），状态还是开", got[-200:])
    prof = "<RAG-Faiss-Memory>\n以下是记忆。\n\n用户档案：基础：称呼=小鱼\n\n以上是记忆。\n</RAG-Faiss-Memory>"
    r2 = req("在吗")
    r2.extra_user_content_parts.append(TextPart(prof).mark_as_temp())
    LOG.lines.clear()
    pr.lm.on_llm_request(Ev(XC, "在吗", card="小橙"), r2)
    check(pr.lm.state["recall"] and r2.extra_user_content_parts[0].text == prof and "格式变了" not in LOG.text(),
          "只有档案、没有条目的块：原样不动，不算「格式变了」", pr.lm.state)
    odd = "<RAG-Faiss-Memory>\n以下是记忆。\n\n记忆 #1 | 重要性=0.50 | 2026-11-05\n小橙养了柯基\n\n以上是记忆。\n</RAG-Faiss-Memory>"
    for _ in range(3):
        r3 = req("小橙的柯基呢")
        r3.extra_user_content_parts.append(TextPart(odd).mark_as_temp())
        pr.lm.on_llm_request(Ev(XC, "小橙的柯基呢", card="小橙"), r3)
    pr.lm.check()
    pr.lm.check()
    t3 = LOG.text()
    snap = pr.lm.snapshot()
    check(not pr.lm.state["recall"] and pr.lm.state["recall_why"] == LMM.FMT_CHANGED == "它带给模型的那段格式变了，没在做"
          and not snap["recall"] and snap["recall_why"] == LMM.FMT_CHANGED and r3.extra_user_content_parts[0].text == odd,
          "有「记忆 #」行却一条都认不出：状态变成「它带给模型的那段格式变了，没在做」（面板不再显示「开」），那段原样不动", snap)
    check(t3.count("它带给模型的那段格式变了，没在做") == 1, "日志只记一次（又来了几轮、30 秒的轮询又看了两次）", t3)
    pr.lm.md.version = "2.15.1"
    pr.lm.check()
    check(pr.lm.state["recall"] and pr.lm._fmt_bad is None, "它换了版本：重新试（格式核对过了就照常开）", pr.lm.state)

    # ═════════ 4 on_plugin_loaded / on_plugin_unloaded ═════════
    print("\n[4 装上 / 卸下立刻重新看（on_plugin_loaded / on_plugin_unloaded）]")
    check("on_star_loaded" in REG["loaded"] and "on_star_unloaded" in REG["unloaded"],
          "main.py 用 filter.on_plugin_loaded / on_plugin_unloaded 注册了两个钩子（两个版本都有）", REG)
    check(MAIN._hook("没有这个钩子")(len) is len, "拿不到的钩子不注册（原样返回），插件照样能加载（只靠 30 秒的轮询）")
    ctx4 = Ctx()
    p4 = make(ctx4)
    p4.lm.check()
    check(not p4.lm.state["found"] and p4.mem.standalone(), "（准备）开机时没装 LivingMemory：单独用")
    md4 = lm_star("2.15.0")
    ctx4.stars[K.NAME] = md4
    proc4 = md4.star_cls.initializer.memory_processor
    p4.lm._checked = time.time()   # 30 秒的轮询还没到
    await p4.on_star_loaded(md4)
    check(p4.lm.hook.installed_on(proc4) and p4.lm.state["write"] and not p4.mem.standalone(),
          "它装上了（on_plugin_loaded）：立刻挂上，不用等 30 秒的轮询", p4.lm.state)
    LOG.lines.clear()
    await p4.on_star_unloaded(md4)   # AstrBot 先通知、后把 activated 改成 False：这时它在注册表里还标着启用
    check("process_conversation" not in proc4.__dict__ and not p4.lm.state["found"] and p4.lm.state["why"] == LMM.GONE_WHY
          and p4.mem.standalone() and "LivingMemory 没在用了（刚停用 / 卸下了）" in LOG.text(),
          "它卸下了（on_plugin_unloaded）：立刻卸下我们那一层，本插件恢复自己记", (p4.lm.state, LOG.text()[-200:]))
    p4.lm.check()
    check("process_conversation" not in proc4.__dict__ and not p4.lm.state["found"],
          "卸下通知以后它还标着启用的那几下（30 秒的轮询正好赶上）：不挂回去", p4.lm.state)
    md4b = lm_star("2.15.0")
    ctx4.stars[K.NAME] = md4b
    await p4.on_star_loaded(md4b)
    check(p4.lm.hook.installed_on(md4b.star_cls.initializer.memory_processor) and p4.lm.state["write"],
          "重新装上（新实例）：照常挂上新的", p4.lm.state)
    md4c = lm_star("2.15.0", proc=None)   # 后台还在初始化：处理器还是 None
    ctx4.stars[K.NAME] = md4c
    await p4.on_star_loaded(md4c)
    check(p4.lm.state["write_why"] == K.NOT_READY and p4._kicks, "处理器还没初始化好：先说「它还没初始化好」，起一个任务隔几秒再看",
          (p4.lm.state, p4._kicks))
    for t in list(p4._kicks):
        t.cancel()
    md4c.star_cls.initializer.memory_processor = Proc()
    ok_ready = await p4.lm.wait_ready(tries=5, gap=0.01)
    check(ok_ready and p4.lm.hook.installed_on(md4c.star_cls.initializer.memory_processor), "它初始化好了：隔几秒再看的那一下挂上（30 秒的轮询照旧兜着）")
    md_boot = lm_star("2.15.0", proc=None)   # 开机时它比本插件先加载、处理器还在后台初始化
    pboot = make(Ctx(md_boot))
    LOG.lines.clear()
    await pboot.initialize()
    kicked = bool(pboot._kicks)
    for t in list(pboot._kicks):
        t.cancel()
    check(kicked and pboot.lm.waiting() and "写入前过滤：等它初始化好就挂" in LOG.text() and "设成「不管它」" not in LOG.text(),
          "开机时它比本插件先加载、还在初始化：也起那个隔几秒再看的任务（不用等 30 秒）；日志说「等它初始化好就挂」，不当成挂不上", LOG.text()[-300:])
    p4old = make(ctx4)
    p4old.lm.check()   # 旧实例看到新实例挂着：不重复挂
    p4old._closed = True
    state_before = dict(p4old.lm.state)
    await p4old.on_star_unloaded(md4c)
    await p4old.on_star_loaded(md4c)
    check(p4.lm.hook.installed_on(md4c.star_cls.initializer.memory_processor) and p4old.lm.state == state_before and p4old.lm._gone is None,
          "已经停用的旧实例：收到装上 / 卸下通知什么都不做（不卸新实例那层、不记状态）")
    await p4.on_star_loaded(types.SimpleNamespace(name=MAIN.PLUGIN_NAME, root_dir_name=MAIN.PLUGIN_NAME, star_cls=p4))
    check(p4.lm.state["write"], "本插件自己加载完也会来一次通知：照常（不影响已经挂上的）")

    # ═════════ 5 LivingMemory 私聊记忆 ═════════
    print("\n[5 LivingMemory 里本人的私聊记忆：列出来、确认以后归档]")
    docs = [{"id": 10 + i, "text": f"阿木说他最近在学第{i}首吉他曲", "meta": {"session_id": P_AMU, "create_time": now - i * 3600}}
            for i in range(1, 13)]
    docs[2]["text"] = f"阿木说他的小号是 {XC[:4]}{AMU[-1]}，别告诉别人"   # 5 位的号（运行时拼）
    docs += [{"id": 30, "text": "小橙说她养了柯基", "meta": {"session_id": P_XC, "create_time": now - 100}},
             {"id": 31, "text": "群里聊了周末去爬山", "meta": {"session_id": P_G1, "create_time": now - 100}},
             {"id": 32, "text": "阿木以前说过的旧事", "meta": {"session_id": P_AMU, "create_time": now - 50, "status": "archived"}}]
    # 2.15.0 只读过代码、没实测过：私聊记忆的列出和归档（要改它的数据）先不开 —— 照着发的指令也说清楚为什么
    p5n = make(Ctx(lm_star("2.15.0", engine=Engine(docs))))
    p5n.lm.check()
    mine_n = await p5n.mem.cmd_mine_async(Ev(AMU, "/记忆 我的"))
    del_n = (await run(p5n.cmd_del(Ev(AMU, "/记忆 删 L12 确认"), "L12", "确认")))[0]
    check("LivingMemory 里你的私聊记忆" not in mine_n and not p5n.lm.private_caps()[0] and "没实测过" in p5n.lm.private_caps()[1]
          and "现在删不了 LivingMemory 记的" in del_n, "2.15.0（没实测过）：私聊记忆那一块不显示、不归档，说清楚是版本没实测过", (p5n.lm.private_caps(), del_n))
    # 下面按「这一版实测过以后」测那一块的逻辑：假装 2.15.0 在 TESTED 里（测完还原）
    tested_before = K.TESTED
    K.TESTED = tested_before + ((2, 15, 0),)
    eng = Engine(docs)
    ctx5 = Ctx(lm_star("2.15.0", engine=eng))
    p5 = make(ctx5)
    p5.lm.check()
    mine = await p5.mem.cmd_mine_async(Ev(AMU, "/记忆 我的"))
    lines_l = [ln for ln in mine.splitlines() if re.match(r"L\d+ ", ln)]
    check("LivingMemory 里你的私聊记忆 12 条，下面是最近的 10 条（L 开头的是它的编号）" in mine and len(lines_l) == 10 and lines_l[0].startswith("L11 ")
          and "/记忆 删 L<编号>" in mine, "私聊里 /记忆 我的：末尾一节「LivingMemory 里你的私聊记忆」，列前 10 条（最近的在前），编号带 L", mine)
    leak = XC[:4] + AMU[-1]
    check(leak not in mine and "[号]" in mine, "正文里的号码打码", [ln for ln in lines_l if "小号" in ln])
    check(not any(ln.startswith(("L30", "L31", "L32")) for ln in lines_l) and "小橙说她养了柯基" not in mine and "群里聊了" not in mine
          and "旧事" not in mine, "别人私聊的、群里的、已经归档的：不列", lines_l)
    check("它在私聊里记的你的事见下面" in mine and "没记你什么" in mine,
          "本插件那部分照旧（没记他的时候仍含「没记你什么」），说明那句改成「见下面」", mine.splitlines()[:3])
    check(all(c[1] == P_AMU and c[3] == "active" for c in eng.calls if c[0] == "list"),
          "只按他自己的私聊会话（session_id = 平台:FriendMessage:他的号）、在用的去它那边查", eng.calls[-1:])
    grp = await p5.mem.cmd_mine_async(Ev(AMU, "/记忆 我的", gid=G1))
    check("LivingMemory 里你的私聊记忆" not in grp, "群里 /记忆 我的：不显示这一节（私聊记忆不在群里亮出来）", grp)
    pg2 = await p5.mem.cmd_mine_async(Ev(AMU, "/记忆 我的 2"), "2")
    check("LivingMemory 里你的私聊记忆" not in pg2, "翻到第 2 页：不重复显示这一节", pg2)
    odd_ev = Ev(AMU, "/记忆 我的")
    odd_ev.unified_msg_origin = P_XC   # 会话对不上发消息的人（不该有，防一手）
    odd_mine = await p5.mem.cmd_mine_async(odd_ev)
    odd_del = (await run(p5.cmd_del(odd_ev, "L30", "确认")))[0]
    check("LivingMemory 里你的私聊记忆" not in odd_mine and "只能在私聊里删" in odd_del,
          "私聊会话的对方不是发消息的本人：不显示、不删（只认他自己的私聊会话）", (odd_mine[-120:], odd_del))

    async def mine_with(star):
        pl = make(Ctx(star))
        pl.lm.check()
        return pl, await pl.mem.cmd_mine_async(Ev(AMU, "/记忆 我的"))

    hidden = {}
    for label, star in (("没测过的版本", lm_star("2.12.0", engine=Engine(docs))), ("签名对不上", lm_star("2.15.0", engine=EngineOld(docs))),
                        ("作用域 user", lm_star("2.15.0", engine=Engine(docs), mode="user")),
                        ("关了按会话隔离", lm_star("2.15.0", engine=Engine(docs), use_session=False)),
                        ("引擎还没好", lm_star("2.15.0", engine=None)), ("读出错", lm_star("2.15.0", engine=Engine(docs, boom=True)))):
        _pl, txt = await mine_with(star)
        hidden[label] = "LivingMemory 里你的私聊记忆" not in txt and "装着 LivingMemory：它记的不在这里" in txt and "没记你什么" in txt
    check(all(hidden.values()), "没测过的版本、签名对不上、作用域 user、关了按会话隔离、引擎还没好、读出错：整块不显示，/记忆 我的 跟以前一样", hidden)
    _ps, sess = await mine_with(lm_star("2.15.0", engine=Engine(docs), mode="session"))
    check("LivingMemory 里你的私聊记忆 12 条" in sess, "作用域 session：照样显示", sess[-200:])
    caps = p5.lm.snapshot()["private"]
    check(caps["ok"] and p5.lm.private_caps() == (True, ""), "面板数据里有这一块能不能用（private.ok / why）", caps)

    # 删：先预览，2 分钟内确认才归档
    ev = Ev(AMU, "/记忆 删 L12")
    pre = (await run(p5.cmd_del(ev, "L12", "")))[0]
    check("要把 LivingMemory 记的 L12" in pre and "/记忆 删 L12 确认" in pre and "软删" in pre and not [c for c in eng.calls if c[0] == "archive"],
          "/记忆 删 L12：先回预览（会动哪一条、怎么确认），还没归档", pre)
    done = (await run(p5.cmd_del(Ev(AMU, "/记忆 删 L12 确认"), "L12", "确认")))[0]
    arch = [c for c in eng.calls if c[0] == "archive"]
    check("归档了 L12" in done and arch and arch[-1][1] == [12] and arch[-1][2].get("archived_by") == "fatfish_memhyg"
          and arch[-1][2].get("reason") == "本人要求", "2 分钟内确认：调它的 archive_memories([12], audit={archived_by, reason})", (done, arch))
    check(next(x for x in eng.docs if x["id"] == 12)["meta"].get("status") == "archived", "它那边这条成了「已归档」（它自己的软删）")
    evs = [e["text"] for e in p5.mem.store.data["events"]]
    check(any("归档了 LivingMemory 里自己的 1 条私聊记忆" in x and p5.masker.uid(AMU) in x for x in evs) and not any(AMU in x for x in evs),
          "留一条打码的审计（人#xxxx（本人）归档了…）", evs[-1:])
    mine2 = await p5.mem.cmd_mine_async(Ev(AMU, "/记忆 我的"))
    check("私聊记忆 11 条" in mine2 and not any(ln.startswith("L12 ") for ln in mine2.splitlines()), "再看：归档的那条不列了", mine2[-300:])
    for lid in ("L30", "L31", "L32"):
        r = (await run(p5.cmd_del(Ev(AMU, f"/记忆 删 {lid} 确认"), lid, "确认")))[0]
        check(f"没有 {lid}" in r, f"{lid}（别人私聊的 / 群里的 / 已经归档的）：删不了，说「没有」", r)
    check(len([c for c in eng.calls if c[0] == "archive"]) == 1, "别人的、群里的、归档过的：一次都没去调归档")
    await run(p5.cmd_del(Ev(AMU, "/记忆 删 L13"), "L13", ""))
    p5.lm.confirm[(AMU, 13)] = time.time() - 1   # 过了 2 分钟
    late = (await run(p5.cmd_del(Ev(AMU, "/记忆 删 L13 确认"), "L13", "确认")))[0]
    check("要把 LivingMemory 记的 L13" in late and len([c for c in eng.calls if c[0] == "archive"]) == 1, "确认晚了（过了 2 分钟）：重新预览，不归档", late)
    ing = (await run(p5.cmd_del(Ev(AMU, "/记忆 删 L13", gid=G1), "L13", "")))[0]
    other = (await run(p5.cmd_del(Ev(AMU, "/记忆 删 L13 20002"), "L13", XC)))[0]
    check("只能在私聊里删" in ing and "只能本人在私聊里删" in other, "群里删、指了别人：都不删", (ing, other))
    p12e = make(Ctx(lm_star("2.12.0", engine=Engine(docs))))
    p12e.lm.check()
    r12 = (await run(p12e.cmd_del(Ev(AMU, "/记忆 删 L13 确认"), "L13", "确认")))[0]
    check("现在删不了 LivingMemory 记的" in r12 and "没实测过" in r12, "没测过的版本：不删，说清为什么、去哪删", r12)
    pb = make(Ctx(lm_star("2.15.0", engine=Engine(docs, boom=True))))
    pb.lm.check()
    rb = (await run(pb.cmd_del(Ev(AMU, "/记忆 删 L13"), "L13", "")))[0]
    check("LivingMemory 那边出错了" in rb, "它那边出错：说一声，不崩", rb)
    rn = (await run(p5.cmd_del(Ev(AMU, "/记忆 删 3"), "3", "")))[0]
    check("没有这个编号" in rn and len([c for c in eng.calls if c[0] == "archive"]) == 1, "不带 L 的编号：照旧删本插件记的（不去动它的）", rn)
    leaky = EngineLeaky(docs)
    pl_ = make(Ctx(lm_star("2.15.0", engine=leaky)))
    pl_.lm.check()
    ml = await pl_.mem.cmd_mine_async(Ev(AMU, "/记忆 我的"))
    rl = [(await run(pl_.cmd_del(Ev(AMU, f"/记忆 删 {x} 确认"), x, "确认")))[0] for x in ("L30", "L31", "L32")]
    check("小橙说她养了柯基" not in ml and "群里聊了" not in ml and "旧事" not in ml and "L11 " in ml
          and all("没有 L" in x for x in rl) and not [c for c in leaky.calls if c[0] == "archive"],
          "它那边按会话过滤坏了（把别人的、群里的、归档的也给了）：我们自己再对一遍 session_id 和状态，照样只看、只删他自己私聊会话里在用的", (ml[-300:], rl))
    p5.mem.cmd_wipe(Ev(AMU, "/记忆 全删"))
    wipe = p5.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认"), "确认")
    check("LivingMemory 里记的不归本插件管" in wipe and "/lmem" in wipe and "/记忆 删 L<编号>" in wipe,
          "全删管不到它：照旧说清楚，另外告诉他私聊里的能一条条归档", wipe)
    check(not fk.find_raw_ids(LOG.text()) and AMU not in LOG.text(), "日志里没有号码", fk.find_raw_ids(LOG.text())[:3])
    K.TESTED = tested_before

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
