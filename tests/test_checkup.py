#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""体检的单测（第 8 批，统一做法三）：不用装 AstrBot，用一个假的 astrbot 包顶上，把真的 main.py 加载进来。几秒钟。
python tests/test_checkup.py [插件目录 默认上一层]

1 每条规则（core/checkup.py 的纯函数）触发、不触发各一例（v0.3.0 起分四级：要处理 / 建议 / 提示 / 正常，另有查不了）；
  任何一项出异常就变 skip，不影响别的项；每一项都是三.2 的那几个字段；全新安装（AstrBot 出厂设置 + 插件默认配置）没有要处理、建议；
  要处理 / 建议带 faq（q 是 README「常见问题」里的症状），提示、正常不带；peers：认得 11 个同类插件、只列装了的
2 每个 plugin: 引用在 _conf_schema.json 里真有，「where」里的中文名一字不差；组里的高级项写了「（先打开这一组的「显示高级项」）」，
  收在「还要调别的」里的写了选哪一组（体检的每一项 + 常见问题表；哪些新手默认看不到另外照 AstrBot 的显示规则算一遍对照）
3 聊天文字（fishkit 1.2.0 的 check_chat）：只列要处理 / 建议，最多 6 条、要处理在前、多的写「还有 N 条」，提示、正常只数个数；
  群里只给 global 和本群的项；不出现号码和群名；只读那一句；一句话状态、/记忆 第一行那句也是 fishkit 出的
4 权限：AstrBot 管理员能用（私聊里看全部）；群主、群管理员（原始事件里的 role）在本群能用；名片叫「群主」的普通群友、私聊里的普通人、
  别家机器人被拒（回一句）；同一个群 30 秒内只回一次；结果缓存 60 秒（force 不用缓存）
5 开机日志（fishkit.check_log）：只有要处理 / 建议（一条一行；提示不写成警告）再加一行汇总；同一项 30 分钟内不重复记；
  体检只读（不调模型、不改配置、不写存档）
6 面板 doctor 接口：注册了 GET；返回三.2 的结构 + headline（一句话状态）+ peers，打码、没有内部字段；refresh=1 / force=1 不用缓存
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import copy
import importlib
import importlib.machinery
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


# ───────── 假的 astrbot ─────────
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
    on_plugin_loaded = on_plugin_unloaded = on_platform_loaded = _keep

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


class Query(dict):
    pass


WEB = types.SimpleNamespace(query=Query())
LOG = Log()
for name in ("astrbot", "astrbot.api", "astrbot.api.event", "astrbot.api.provider", "astrbot.api.star", "astrbot.core",
             "astrbot.core.agent", "astrbot.core.agent.message", "astrbot.api.web"):
    m = types.ModuleType(name)
    m.__path__ = []
    m.__spec__ = importlib.machinery.ModuleSpec(name, None)
    sys.modules[name] = m
api = sys.modules["astrbot.api"]
api.logger, api.sp, api.AstrBotConfig = LOG, FakeSP(), dict
sys.modules["astrbot"].__version__ = "4.29.4"
sys.modules["astrbot.api.web"].request = WEB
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
CK = importlib.import_module("memhyg_plugin.core.checkup")
LMH = importlib.import_module("memhyg_plugin.core.lmhook")
CM = importlib.import_module("memhyg_plugin.modules.checkup_mod")
fk = importlib.import_module("memhyg_plugin.fishkit")

BOT, AMU, XC, WANG, OWNER, BOTX = "99999", "10001", "20002", "10009", "40004", "60006"
G1, G2 = "7001", "7002"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-checkup-"))
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8-sig"))
FIELDS = ("id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope")


class Bot:
    def __init__(self, ids=(BOT,)):
        self._wsr_api_clients = {i: object() for i in ids}


class Plat:
    def __init__(self, name="aiocqhttp", ids=(BOT,)):
        self.name, self.bot = name, Bot(ids)

    def meta(self):
        return types.SimpleNamespace(name=self.name, id="napcat")


class Ctx:
    def __init__(self, admins=(WANG,), plats=None, platform_conf=None, stars=None, agent=False):
        self.admins = list(admins)
        self.platform_manager = types.SimpleNamespace(platform_insts=list(plats if plats is not None else [Plat()]))
        self.provider_manager = types.SimpleNamespace(inst_map={"cheap": object()})
        self.platform_conf = platform_conf if platform_conf is not None else [{"type": "aiocqhttp", "enable": True}]
        self.stars = dict(stars or {})
        self.registered_web_apis, self.prompts, self.calls = [], [], 0
        if agent:
            self.agent = types.SimpleNamespace()

    def get_registered_star(self, name):
        return self.stars.get(name)

    def get_all_stars(self):
        return list(self.stars.values())

    def get_config(self, umo=None):
        return {"admins_id": self.admins, "platform": self.platform_conf,
                "provider_settings": {"streaming_response": False},
                "agent_runner": {"config": {"compression": {"overflow_strategy": "llm_compress"}}}}

    def get_provider_by_id(self, pid):
        return types.SimpleNamespace(text_chat=lambda *a, **k: None) if pid == "cheap" else None

    def register_web_api(self, route, fn, methods, desc):
        self.registered_web_apis.append((route, fn, methods, desc))

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.calls += 1
        return types.SimpleNamespace(role="assistant", completion_text=json.dumps({"facts": []}))


class Ev:
    def __init__(self, uid, text="/记忆 体检", gid="", card="阿木", role="member", admin=False, post_type="message"):
        self.uid, self.gid, self.card, self.admin = str(uid), str(gid), card, admin
        self.message_str, self.is_at_or_wake_command = text, True
        self._extra, self.result, self.call_llm = {"activated_handlers": []}, None, False
        snd = {"user_id": uid, "card": card, "nickname": card, "role": role}
        raw = {"message_type": "group" if gid else "private", "sender": snd, "message_id": "1", "self_id": BOT,
               "message": [{"type": "text", "data": {"text": text}}]}
        if post_type:
            raw["post_type"] = post_type
        self.message_obj = types.SimpleNamespace(message_id="1", raw_message=raw, message=[], self_id=BOT)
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
        return self.admin

    def get_result(self):
        return self.result

    def is_private_chat(self):
        return not self.gid

    def get_messages(self):
        return []

    def plain_result(self, t):
        return t

    def should_call_llm(self, v):
        self.call_llm = bool(v)


_n = [0]
LIVE = []


def make(cfg=None, ctx=None):
    _n[0] += 1
    StarTools.base = TMP / f"p{_n[0]}"
    pl = MAIN.FatfishMemHyg(ctx or Ctx(), cfg if cfg is not None else {"extract": {"provider_id": "cheap", "daily_max": 20}})
    LIVE.append(pl)
    return pl


async def run(gen):
    out = []
    async for x in gen:
        out.append(x)
    return "\n".join(str(x) for x in out)


def ids(items):
    return {x["id"]: x for x in items}


def base():
    """一份「都正常」的事实（单测直接喂给 core/checkup.py）"""
    return {
        # 版本号不写死（统一做法六.5）：照 main.py 的 VERSION（跟 metadata.yaml 一样，tests/test_docs.py 对）
        "plugin": MAIN.PLUGIN_NAME, "name": "鱼力max · 记忆卫生", "version": "v" + str(MAIN.VERSION).lstrip("vV"), "astrbot": "4.29.4", "at": 1,
        "booting": False,
        "config": {"main": {"enabled": True, "private": True, "group": True, "groups": []}, "extract": {"daily_max": 20, "provider_id": "cheap"},
                   "recall": {"reaction": True}},
        "schema": SCHEMA, "mode": "standalone",
        "platforms": {"configured": [{"type": "aiocqhttp", "enable": True}], "qq": [{"connected": True, "n": 1}]},
        "session": None,
        "caps": {"temp_part": True, "web": True, "steering": "same_sender", "steer_key": False, "run_end_reason": False, "plugin_hooks": True,
                 "hook_filter": "session_plugin_config", "stream_seen": None},
        "not_applicable": [("web_search", "本插件不用网页搜索")],
        "model": {"provider_id": "cheap", "exists": True, "providers_loaded": True, "last_model": "cheap", "chat_model": False},
        "spend": {"daily_max": 20, "booked": 3, "calls": 3, "left": 17, "tokens": {"in": 300, "hit": 0, "out": 50}, "est": False,
                  "breaker_open": False, "streak": 0, "parse_fail": 0, "token_max": 0},
        "store": {"readonly": False, "health": "", "broken": 0, "writable": True, "last_write_ago": 30, "last_write_hm": "13:40",
                  "backup": "2026-11-26", "pending_health": ""},
        "tz": {"source": "astrbot", "label": "北京时间", "ok": True, "warn": ""},
        "profiles": [{"name": "默认", "cfg": {"admins_id": [WANG], "provider_settings": {"streaming_response": False},
                                             "agent_runner": {"config": {"compression": {"overflow_strategy": "truncate_by_turns"}}}}}],
        "lm": {"installed": False}, "others": [], "other_mode": "remind", "aiguard": {"installed": True, "api": True},
        "progress": [], "here": "", "pending": {"scopes": 0, "lines": 0}, "lm_today": {}, "react_today": {},
    }


def one(f, fn):
    got = fn(f)
    return got if isinstance(got, list) else [got]


def st(f, fn):
    """这一条规则（可能出好几项）→ [级别]（error / warn / info / ok / skip）"""
    return [CK.level(x) for x in one(f, fn)]


def mod(f, path, value):
    f = copy.deepcopy(f)
    cur = f
    parts = path.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value
    return f


async def main():
    # ═════════ 1 每条规则：触发 / 不触发 ═════════
    print("[1 每条规则触发、不触发各一例；出异常变 skip、不影响别的项]")
    B = base()
    rep_ok = CK.run_all(B)
    probs = [x for x in rep_ok["items"] if x["status"] in ("error", "warn")]
    check(not probs, "（准备）都正常的那份事实：没有错误 / 警告", [(x["id"], x["title"]) for x in probs])
    check(all(all(k in x for k in FIELDS) for x in rep_ok["items"]) and all(x["status"] in CK.STATUS for x in rep_ok["items"])
          and all(x["scope"] == "global" or x["scope"].startswith("group:") for x in rep_ok["items"]),
          "每一项都是三.2 的那几个字段（id / group / status / title / now / why / fix / where / ref / scope）", rep_ok["items"][:1])
    check(set(rep_ok) >= {"plugin", "name", "version", "astrbot", "at", "summary", "items"} and rep_ok["summary"]["error"] == 0,
          "整份结果：plugin / name / version / astrbot / at / summary / items")
    cases = [
        ("版本（没测过的只提示）", CK.chk_version, B, mod(B, "astrbot", "4.28.0"), "info"),
        ("版本（4.30 测试版也算测过）", CK.chk_version, mod(B, "astrbot", "4.30.0-beta.2"), mod(B, "astrbot", ""), "skip"),
        ("平台：没有 aiocqhttp", CK.chk_platform, B, mod(mod(B, "platforms.qq", []), "platforms.configured", [{"type": "discord", "enable": True}]), "error"),
        ("平台：没连上", CK.chk_platform, B, mod(B, "platforms.qq", [{"connected": False, "n": 0}]), "warn"),
        ("平台：开机时还没加载", CK.chk_platform, B, mod(mod(B, "platforms.qq", []), "booting", True), "skip"),
        ("总开关（用户自己关的：建议）", CK.chk_enabled, B, mod(B, "config.main.enabled", False), "warn"),
        ("私聊、群里都关（用户自己关的：建议）", CK.chk_enabled, B, mod(mod(B, "config.main.private", False), "config.main.group", False), "warn"),
        ("本轮临时段（AstrBot 太老：提示）", CK.chk_temp_part, B, mod(B, "caps.temp_part", False), "info"),
        ("面板（AstrBot 太老：提示）", CK.chk_web, B, mod(B, "caps.web", False), "info"),
        ("运行中追加（4.30 认不出内部键：提示）", CK.chk_steering, mod(mod(B, "caps.steering", "any_sender"), "caps.steer_key", True),
         mod(B, "caps.steering", "any_sender"), "info"),
        ("运行中追加（认不出规则）", CK.chk_steering, B, mod(B, "caps.steering", ""), "skip"),
        ("插件装上 / 卸下", CK.chk_plugin_hooks, B, mod(B, "caps.plugin_hooks", False), "info"),
        ("整理记忆用的模型：留空（对话模型；十.1：没另选便宜模型只提示）", CK.chk_model, B, mod(B, "model.provider_id", ""), "info"),
        ("整理记忆用的模型：选的找不到了", CK.chk_model, B, mod(B, "model.exists", False), "warn"),
        ("整理记忆用的模型：开机时模型还没加载", CK.chk_model, B, mod(mod(mod(B, "model.exists", False), "model.providers_loaded", False), "booting", True), "skip"),
        ("整理记忆关着（每天 0 次）", CK.chk_model, B, mod(B, "config.extract.daily_max", 0), "info"),
        ("花费：连续失败先停", CK.chk_spend, B, mod(B, "spend.breaker_open", True), "warn"),
        ("花费：格式认不出", CK.chk_spend, B, mod(B, "spend.parse_fail", 2), "warn"),
        ("花费：今天用完（照设定在走：提示）", CK.chk_spend, B, mod(B, "spend.left", 0), "info"),
        ("花费：token 到上限", CK.chk_spend, B, mod(mod(B, "spend.token_max", 100), "spend.left", 3), "info"),
        ("存档：只读", CK.chk_store, B, mod(B, "store.readonly", True), "error"),
        ("存档：写不进去", CK.chk_store, B, mod(B, "store.writable", False), "error"),
        ("存档：坏过", CK.chk_store, B, mod(B, "store.health", "存档坏过，已经用 2026-11-25 的备份恢复了"), "warn"),
        ("存档：pending 坏过（不用改：提示）", CK.chk_store, B, mod(B, "store.pending_health", "坏过"), "info"),
        ("存档：留着以前的坏档", CK.chk_store, B, mod(B, "store.broken", 2), "info"),
        ("时区", CK.chk_tz, B, mod(mod(B, "tz.warn", "时区「Asia/Beijing」认不出：本插件按北京时间算"), "tz.name", "Asia/Beijing"), "warn"),
        ("时区：AstrBot 没配", CK.chk_tz, B, mod(B, "tz.warn", "AstrBot 没配时区：按北京时间算"), "info"),
        ("时区：Asia/Shanghai 但没装时区数据（按北京时间算，结果一样）", CK.chk_tz, B,
         mod(mod(B, "tz.warn", "时区「Asia/Shanghai」认不出（多半是写错或没装 tzdata）：本插件按北京时间算"), "tz.name", "Asia/Shanghai"), "info"),
        ("LivingMemory 还在初始化", CK.chk_lm,
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "write": True, "write_on": True}),
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "write": False, "write_on": True,
                       "write_why": CK.LM_NOT_READY}), "skip"),
        ("上下文压缩（4.29 的键）", CK.chk_compress, B,
         mod(B, "profiles", [{"name": "默认", "cfg": {"agent_runner": {"config": {"compression": {"overflow_strategy": "llm_compress"}}}}}]), "info"),
        ("上下文压缩（4.30 的键）", CK.chk_compress, mod(mod(B, "astrbot", "4.30.0b2"), "profiles",
                                                     [{"name": "默认", "cfg": {"agent": {"config": {"compression": {"overflow_strategy": "truncate_by_turns"}}}}}]),
         mod(mod(B, "astrbot", "4.30.0b2"), "profiles", [{"name": "默认", "cfg": {"agent": {"config": {"compression": {"overflow_strategy": "llm_compress"}}}}}]),
         "info"),
        ("流式输出", CK.chk_streaming, B, mod(B, "profiles", [{"name": "默认", "cfg": {"provider_settings": {"streaming_response": True}}}]), "info"),
        ("AstrBot 管理员里没有 QQ 号", CK.chk_admins, B, mod(B, "profiles", [{"name": "默认", "cfg": {"admins_id": ["astrbot"]}}]), "info"),
        ("LivingMemory 设成不管它", CK.chk_lm, B, mod(B, "lm", {"installed": True, "mode": "ignore", "version": "2.15.0"}), "warn"),
        ("LivingMemory 写入前过滤没挂上", CK.chk_lm,
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "tier": "tested", "write": True, "write_on": True}),
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "3.1.0", "tier": "out", "write": False, "write_on": True,
                       "write_why": "版本 3.1.0 不在测过的范围"}), "warn"),
        ("LivingMemory 写入前过滤关着", CK.chk_lm, B,
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "write": False, "write_on": False}), "warn"),
        ("LivingMemory 召回后按遗忘曲线没在做", CK.chk_lm,
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "write": True, "write_on": True, "recall_on": True,
                       "recall": True}),
         mod(B, "lm", {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "write": True, "write_on": True, "recall_on": True,
                       "recall": False, "recall_why": "它带给模型的那段格式变了，没在做"}), "warn"),
        ("别的长期记忆插件（只提醒）", CK.chk_others, B, mod(B, "others", [{"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "off": "停用它"}]), "warn"),
        ("别的长期记忆插件（让路）", CK.chk_others, B,
         mod(mod(B, "others", [{"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "off": "停用它"}]), "other_mode", "guard_only"), "info"),
        ("认 AI 没装", CK.chk_aiguard, B, mod(B, "aiguard", {"installed": False, "api": False}), "info"),
        ("「你记错了」管不管用", CK.chk_reaction, B, mod(B, "config.recall.reaction", False), "info"),
        ("数字配置超出范围", CK.chk_numbers, B, mod(B, "config.extract.daily_max", 99999), "warn"),
        ("模糊门槛比清楚还大", CK.chk_numbers, B, mod(mod(B, "config.forget.fuzzy", 0.3), "config.forget.faint", 0.6), "warn"),
    ]
    for title, fn, ok_f, bad_f, want in cases:
        a, b_ = st(ok_f, fn), st(bad_f, fn)
        good = all(s == "ok" for s in a)
        hit = want in b_
        check(good and hit, f"{title}：不触发 → 正常（或者不写这一条）；触发 → {CK.STATUS_NAME[want]}", (a, b_))
    nq = one(mod(mod(B, "platforms.qq", []), "platforms.configured", [{"type": "discord", "enable": True}]), CK.chk_platform)[0]
    nq2 = one(mod(mod(B, "platforms.qq", []), "platforms.configured", [{"type": "aiocqhttp", "enable": False}]), CK.chk_platform)[0]
    check("没配 QQ 平台" in nq["now"] and nq2["status"] == "error" and "没启用" in nq2["now"], "平台：没配 / 配了没启用，说得分得开", (nq, nq2))
    check(CK.LM_NOT_READY == LMH.NOT_READY, "「它还没初始化好」跟 lmhook 那边是同一句（体检认得出 LivingMemory 还在初始化）")
    check(CK.LM_TESTED == LMH.TESTED_TEXT, "体检里写的「实测过的 LivingMemory 版本」跟 lmhook 那边是同一个", (CK.LM_TESTED, LMH.TESTED_TEXT))
    s0 = mod(B, "session", {"checked": 3, "hits": []})
    s1 = mod(B, "session", {"checked": 3, "hits": [{"show": "群#abcd", "g": "abcdefghijkl", "plugin_off": True},
                                                   {"private": True, "llm_off": True}]})
    it0, it1 = one(s0, CK.chk_session), one(s1, CK.chk_session)
    check(one(B, CK.chk_session) == [] and st(s0, CK.chk_session) == ["ok"]
          and [(x["status"], x["scope"]) for x in it1] == [("info", "group:群#abcd"), ("info", "global")] and not any("tip" in x for x in it1),
          "会话覆盖：4.29（None）不报；4.30 读到了才报（提示；群的那条只给本群看，私聊的只给总数）", (it0, it1))
    check(one(B, CK.chk_na) == [] and not [x for x in rep_ok["items"] if x["id"].startswith("cap.na")],
          "统一做法里本插件用不到的那几条：v0.3.0 起不再列（灰色的「不适用」只会让人以为哪里坏了）")
    pg = mod(mod(B, "progress", [{"show": "群#abcd", "g": "abcdefghijkl", "rounds": 3, "text": "这里攒了 3 轮聊天还没整理：还差 7 轮会整理一次。"}]),
             "pending", {"scopes": 1, "lines": 3})
    ip = one(pg, CK.chk_progress)
    check(len(ip) == 2 and ip[1]["scope"] == "group:群#abcd" and "还差 7 轮" in ip[1]["now"] and one(mod(pg, "mode", "lm"), CK.chk_progress) == [],
          "攒了几句：全局一条总数 + 每个攒着的群一条（只给本群看）；LivingMemory 在记时不报", ip)
    lw = mod(mod(B, "lm", {"installed": True, "found": True, "write": True}), "lm_today", {"cleaned": 3, "profile_dropped": 2})
    iw = one(lw, CK.chk_lm_wash)
    check(one(B, CK.chk_lm_wash) == [] and "洗了 3 次" in iw[0]["now"] and "用户档案的更新拦下 2" in iw[0]["now"],
          "LivingMemory 档案洗了几条：挂着写入前过滤时才报", iw)
    rr = one(mod(B, "react_today", {"correct": 2, "avoid": 1}), CK.chk_reaction)
    check("说记错了 2 次" in rr[0]["now"] and "别提了 1 次" in rr[0]["now"], "「你记错了」「别提了」：今天认了几次", rr)
    broken = mod(B, "store", CK.Err("PermissionError"))

    def boom(_f):
        raise RuntimeError("坏了 10001")

    rb = CK.run_all(broken, checks=CK.CHECKS + (("own.boom", CK.G_OWN, "会出错的一项", boom),))
    ib = ids(rb["items"])
    check(ib["store"]["status"] == "skip" and "查不了" in ib["store"]["now"] and ib["own.boom"]["status"] == "skip"
          and "10001" not in ib["own.boom"]["now"] and ib["core.version"]["status"] == "ok" and len(rb["items"]) == len(rep_ok["items"]) + 1,
          "某一样事实读不出来 / 某一项抛异常：那一项变 skip「这一项查不了」（原因里的号码打掉），别的项照常", (ib["store"], ib["own.boom"]))

    # 十.1：全新安装（AstrBot 出厂设置：管理员 ID 只有 astrbot、上下文压缩选「由 LLM 压缩」；插件默认配置：整理记忆的模型留空；没装认 AI）
    fresh = mod(mod(mod(mod(B, "config.extract.provider_id", ""), "model", {"provider_id": "", "exists": None, "providers_loaded": True,
                                                                            "last_model": "", "chat_model": False}),
                        "profiles", [{"name": "默认", "cfg": {"admins_id": ["astrbot"], "provider_settings": {"streaming_response": False},
                                                             "agent_runner": {"config": {"compression": {"overflow_strategy": "llm_compress"}}}}}]),
                "aiguard", {"installed": False, "api": False})
    rf = CK.run_all(fresh)
    infos = sorted(x["id"] for x in rf["items"] if x["status"] == "info")
    check(rf["summary"]["error"] == 0 and rf["summary"]["warn"] == 0
          and infos == ["astrbot.admins", "astrbot.compress", "model.extract", "peer.aiguard"] and set(rf["summary"]) == set(CK.STATUS),
          "全新安装：没有要处理、建议（状态条是绿的）；四条提示：管理员 ID 里没有 QQ 号、上下文压缩由 LLM 压缩、整理记忆用对话模型、没装认 AI",
          [(x["id"], x["status"]) for x in rf["items"] if x["status"] not in ("ok", "skip")])
    check(fk.check_headline(fk.check_counts(rf["items"]), rf["items"]) == "正常" and not any("tip" in x for x in rf["items"]),
          "全新安装的一句话状态：「正常」（fishkit.check_headline）；不再用老写法 tip=True")
    firsts = sorted(x["id"] for x in rf["items"] if x.get("first"))
    nref = [x["id"] for x in rf["items"] if x["status"] in ("error", "warn", "info") and not x.get("ref")]
    chat_f = fk.check_chat(dict(rf, items=rf["items"]), tips=2, panel_at="WebUI 左侧「扩展功能」→「记忆卫生面板」")
    check(firsts == ["astrbot.admins", "model.extract"] and not nref and chat_f.count("（新手先做）") == 2
          and chat_f.index("整理记忆用的是对话模型") < chat_f.index("另有") and "上下文压缩" not in chat_f.split("另有")[0],
          "全新安装最该做的两条标「新手先做」（十一.2：选个便宜的模型、管理员 ID 填 QQ 号）；每条提示都有 ref（「去改」从它推）；"
          "群里的体检多列的 2 条提示就是这两条", (firsts, nref, chat_f))
    hd = CK.run_all(mod(fresh, "holds", [{"what": "先别记", "where": "所有群", "until_text": "21:00"},
                                         {"what": "先别记", "where": "群#abcd", "until_text": "明天 08:00"}]))
    ih = next((x for x in hd["items"] if x["id"] == "own.holds"), {})
    check(ih.get("status") == "info" and ih.get("ref") == "panel:" and ih["now"] == "所有群先别记（到 21:00）；群#abcd 先别记（到明天 08:00）"
          and not [x for x in rf["items"] if x["id"] == "own.holds"] and hd["summary"]["warn"] == 0,
          "「这一阵」有临时设置：出一条提示（不亮状态条、写到几点、去哪撤销）；全新安装没有这一条（十一.4）", ih)
    check(rf["peers"] == {"known": ["LivingMemory"] + [e["name"] for e in CK.Y.TABLE], "installed": []} and len(rf["peers"]["known"]) == 11
          and not [x for x in rf["items"] if x["id"] in ("peer.lm", "peer.others")],
          "同类插件只列装了的（十.1）：一个都没装 → 没有一条；peers 写着认得 11 个（LivingMemory + 10 个别的长期记忆插件）、装了 0 个", rf.get("peers"))
    ro = CK.run_all(mod(mod(B, "others", [{"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "off": "停用它"}]),
                        "lm", {"installed": True, "mode": "ignore", "version": "2.15.0"}))
    check(ro["peers"]["installed"] == ["LivingMemory", "Mnemosyne 长期记忆"], "peers：装了的按表里的顺序（LivingMemory 在前）", ro["peers"])
    # faq（十.1）：只给要处理 / 建议配，q 跟 README「常见问题」里的症状一字不差
    rq = CK.run_all(mod(mod(mod(mod(B, "config.main.enabled", False), "model.exists", False), "tz.warn", "时区「Mars/X」认不出"),
                        "others", [{"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "off": "停用它"}]))
    want = {"core.enabled": "装了没反应 / 没记住我说的", "model.extract": "花钱太多", "tz": "「明天」换成的日期不对", "peer.others": "花钱太多"}
    got_ = {k: (ids(rq["items"]).get(k) or {}).get("faq", {}).get("q") for k in want}
    check(got_ == want and all((ids(rq["items"]).get(k) or {}).get("faq", {}).get("a") for k in want),
          "要处理 / 建议带 faq：q 是 README 常见问题的症状、a 是一两句怎么办", got_)
    check(not [x for x in rq["items"] + rf["items"] if x.get("faq") and x["status"] not in ("error", "warn")], "提示、正常不带 faq")
    syms = {e["symptom"] for e in CK.FAQ}
    check({fid for _, fid in CK.FAQ_OF} <= {e["id"] for e in CK.FAQ} and all(x["faq"]["q"] in syms for x in rq["items"] if x.get("faq")),
          "每个 faq.q 都是 FAQ 表里的症状（README 常见问题就是这张表）")
    hl = fk.check_headline(fk.check_counts(rq["items"]), rq["items"])
    check(hl.startswith("有 4 条建议：「开启 鱼力max · 记忆卫生」关着：什么都不记 → 打开"),
          "一句话状态（fishkit.check_headline）：没有要处理时写建议，第一条的标题 → 怎么改（「开启」是用户自己关的：建议；标题写配置页上真有的项名）", hl)
    blob_ = json.dumps(rf, ensure_ascii=False) + json.dumps(rq, ensure_ascii=False)
    check(not [w for w in ("提炼", "注入", "让路", "熔断", "mark_as_temp", "_follow_up_captured", "on_plugin_loaded", "astrbot.api.web") if w in blob_],
          "体检的标题、现在、影响、改里不出现自造词（提炼、注入、让路、熔断）和函数名、内部键名（十.4、体验调研）",
          [w for w in ("提炼", "注入", "让路", "熔断", "mark_as_temp", "_follow_up_captured", "on_plugin_loaded", "astrbot.api.web") if w in blob_])

    # ═════════ 2 plugin: 引用、中文名、高级项 ═════════
    print("\n[2 plugin: 引用都在 _conf_schema.json 里、中文名一字不差、高级项写了「先打开「显示高级项」」]")
    worst = [f_ for _t, _fn, _o, f_, _w in cases]
    items = []
    for f_ in [B] + worst + [s1, pg, lw]:
        items += CK.run_all(f_)["items"]
    refd = [x for x in items if x.get("refs") or str(x.get("ref") or "").startswith("plugin:")]

    def ref_problems(xs, schema):
        """plugin: 引用（v0.3.0 起 where 由 fishkit 1.3.0 的位置表出，十一.1）：项在 schema 里、中文名一字不差（where 或「改：」那句里）；
        主 ref 那一项的 where 写「插件卡片上的齿轮 →」、组里的高级项写先打开、收在「还要调别的」里的写选哪一组；
        不在配置页显示的（invisible）照实写「不在配置页显示」、只能手改配置文件"""
        out = []
        for x in xs:
            for r in x.get("refs") or [x["ref"]]:
                if not r.startswith("plugin:"):
                    continue
                key = r.split(":", 1)[1]
                node = CK.node_of(key, schema)[1]
                if node is None:
                    out.append((x["id"], r, "schema 里没有"))
                    continue
                if f"「{node['description']}」" not in x["where"] + x.get("fix", ""):
                    out.append((x["id"], r, "中文名对不上", x["where"]))
                if r != x.get("ref"):
                    continue
                if CK.is_hidden(key, schema):
                    if "不在配置页显示" not in x["where"]:
                        out.append((x["id"], r, "不显示的没写明", x["where"]))
                    continue
                if CK.is_adv(key, schema) and CK.ADV not in x["where"]:
                    out.append((x["id"], r, "高级项没写先打开", x["where"]))
                sec = CK.in_section(key, schema)
                if sec and f"「{CK.SECTION}」选「{CK.group_name(key, schema)}」" not in x["where"]:
                    out.append((x["id"], r, "收在「还要调别的」里的没写选哪一组", x["where"]))
                if not x["where"].startswith("插件卡片上的齿轮 →"):
                    out.append((x["id"], r, "没写插件卡片上的齿轮", x["where"]))
        return out

    bad = ref_problems(refd, SCHEMA)
    check(refd and not bad, f"体检里 {len(refd)} 项带 plugin: 引用：都在 schema 里、中文名一字不差、组里的高级项写了先打开「显示高级项」、"
          "收在「还要调别的」里的写了选哪一组", bad)
    check(len({r for x in refd for r in x.get("refs") or [x["ref"]]}) >= 10, "（覆盖面）触发的那几项里提到了十来个不同的配置项",
          sorted({r for x in refd for r in x.get("refs") or [x["ref"]]}))
    fbad = []
    rows = CK.faq_rows(SCHEMA)
    for e in rows:
        for fx in e["fix"]:
            r = fx["ref"]
            if r.startswith("plugin:"):
                key = r.split(":", 1)[1]
                node = CK.node_of(key, SCHEMA)[1]
                if node is None or fx["name"] != node.get("description") or f"「{node['description']}」" not in fx["where"]:
                    fbad.append((e["id"], r))
                elif CK.is_adv(key, SCHEMA) != (CK.ADV in fx["where"]):
                    fbad.append((e["id"], r, "高级项"))
            elif r.startswith("astrbot:") and (fk.astr_where(r.split(":", 1)[1])["missing"] or r.split(":", 1)[1] not in fk.ASTR_WHERE
                                               or not fx["where"] or fx["where"].startswith("配置文件（右上搜")):
                fbad.append((e["id"], r, "AstrBot 位置不在 fishkit 的位置表里"))
    check(not fbad and rows[0]["symptom"].startswith("装了没反应") and "/记忆 体检" in rows[-1]["look"] and 4 <= len(rows) <= 8
          and all(e["a"] for e in rows),
          f"常见问题表（{len(rows)} 行，README 第一屏放得下）：引用都在、中文名一字不差、高级项写了先打开；第一行「装了没反应」，"
          "最后一行指向体检；每行都有一两句怎么办（体检里那条常见问题用）", fbad)
    check(set(CK.faq_refs()) <= {f"plugin:{g}.{k}" for g, v in SCHEMA.items() if v.get("type") == "object" for k in v["items"]}
          | {f"astrbot:{k}" for k in fk.ASTR_WHERE}, "常见问题表提到的配置项都存在（AstrBot 的在 fishkit 的位置表里）")
    # 哪些是高级项：照 AstrBot 的显示规则另外算一遍（condition 只看同一层），跟 is_adv 对得上
    shown = []
    for g, v in SCHEMA.items():
        if v.get("type") != "object" or v.get("condition"):
            continue
        for k, it in v["items"].items():
            if k != "show_advanced" and not it.get("condition"):
                shown.append(f"{g}.{k}")
    leaves = [f"{g}.{k}" for g, v in SCHEMA.items() if v.get("type") == "object" for k in v["items"] if k != "show_advanced"]
    mism = [k for k in leaves if CK.not_default(k, SCHEMA) == (k in shown)]
    check(not mism and len(shown) == 5, "not_default 跟 AstrBot 的显示规则对得上（新手默认看得到的正好那 5 项；「开启」收在组里的「显示高级项」）",
          (mism, shown))
    check(CK.where_of("plugin:forget.half_life_1", SCHEMA) == "插件卡片上的齿轮 →「还要调别的」选「遗忘曲线」→「1 级（随口一提）半衰期：几天」"
          and CK.where_of("plugin:main.enabled", SCHEMA) == "插件卡片上的齿轮 →「在哪儿用」→「开启 鱼力max · 记忆卫生」（先打开这一组的「显示高级项」）"
          and CK.where_of("plugin:extract.daily_max", SCHEMA) == "插件卡片上的齿轮 →「整理记忆」→「每天最多整理几次（花费上限）」"
          and "不在配置页显示" in CK.where_of("plugin:extract.tz", SCHEMA)
          and CK.where_of("astrbot:timezone", SCHEMA, "4.29.4") == "系统设置（左侧栏最底下）→ 常规 → 基础运行 →「时区」"
          and CK.where_of("astrbot:session", SCHEMA, "") == "4.29：左侧「自定义规则」；4.30：配置文件 →「管理会话配置映射」"
          and CK.where_of("astrbot:provider_settings.streaming_response", SCHEMA, "4.30.0b2") == "配置文件 → AI → 通用设置 → 消息处理 →「流式输出」",
          "去哪改（十一.1，fishkit 1.3.0 的位置表）：整组收起来的写「还要调别的」选哪一组；组里的细项写先打开这一组的「显示高级项」；"
          "不显示的写明；AstrBot 的写 WebUI 上真有的点法（时区在系统设置；4.30 的会话设置两版都写）",
          (CK.where_of("plugin:forget.half_life_1", SCHEMA), CK.where_of("plugin:main.enabled", SCHEMA)))
    mut = copy.deepcopy(SCHEMA)
    mut["extract"]["items"]["provider_id"]["description"] = "改了名字的提炼模型"
    xm = [dict(x, where=x["where"].replace(SCHEMA["extract"]["items"]["provider_id"]["description"], "写死的老名字")) for x in refd]
    xa = [dict(x, where=x["where"].replace(CK.ADV, "")) for x in refd]
    xm2 = next(x for x in CK.run_all(mod(mod(B, "model.provider_id", ""), "schema", mut))["items"] if x["id"] == "model.extract")
    check(ref_problems(xm, SCHEMA) and ref_problems(xa, SCHEMA) and "「改了名字的提炼模型」" in xm2["where"],
          "回退检查：where 里写死了老名字、高级项漏了「先打开」→ 上面那条报得出来；schema 改了名，where 跟着现取")

    # ═════════ 3 聊天文字 ═════════
    print("\n[3 聊天文字：最多 6 条、错误在前、群里只给全局和本群的、不出现号码和群名]")
    many = mod(mod(mod(mod(mod(mod(mod(B, "config.main.enabled", False), "caps.temp_part", False), "caps.web", False), "model.provider_id", ""),
                       "spend.parse_fail", 1), "store.health", "坏过"), "astrbot", "4.28.0")
    many = mod(mod(mod(mod(many, "platforms", {"configured": [{"type": "discord", "enable": True}], "qq": []}),
                       "tz.warn", "时区「Mars/X」认不出"), "config.extract.daily_max", 99999),
               "others", [{"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "off": "停用它"}])
    many = mod(mod(many, "lm", {"installed": True, "mode": "ignore", "version": "2.15.0"}),
               "session", {"checked": 2, "hits": [{"show": "群#abcd", "g": "abcdefghijkl", "plugin_off": True},
                                                 {"show": "群#wxyz", "g": "wxyzwxyzwxyz", "llm_off": True}]})
    rm = CK.run_all(many)
    txt = fk.check_chat(dict(rm, items=CK.visible(rm["items"], g="abcdefghijkl")), limit=fk.CHECK_CHAT_MAX)
    tagged = re.findall(r"^【(要处理|建议|提示)】(\d+)\.", txt, re.M)
    n_prob = len(CK.problems(CK.visible(rm["items"], g="abcdefghijkl")))
    check(len(tagged) == 6 and tagged[0][0] == "要处理" and [n for _t, n in tagged] == [str(i) for i in range(1, 7)]
          and f"还有 {n_prob - 6} 条" in txt and n_prob > 6,
          "最多列 6 条、要处理在前、编号连着；多的写「还有 N 条」（fishkit.check_chat）", txt)
    order = [t for t, _n in tagged]
    check(order == sorted(order, key=["要处理", "建议"].index) and "【提示】" not in txt and re.search(r"另有 \d+ 条提示", txt),
          "要处理 → 建议；提示不列出来，只数个数（十.1）", order)
    vis = CK.visible(rm["items"], g="abcdefghijkl")
    check(any(x.get("_g") == "abcdefghijkl" for x in vis) and not any(x.get("_g") == "wxyzwxyzwxyz" for x in vis)
          and all(x["scope"] == "global" or x.get("_g") == "abcdefghijkl" for x in vis),
          "群里只给 global 和本群的（别的群的那条不给）", [(x["id"], x["scope"]) for x in vis if x["scope"] != "global"])
    check(not re.search(r"\d{5,}", txt) and "只读，没改任何设置" in txt and not re.search("[\U0001F300-\U0001FAFF]", txt),
          "没有 5 位以上的数字、没有 emoji；末行写「只读，没改任何设置」", txt[-200:])
    allp = fk.check_chat(dict(rm, items=CK.visible(rm["items"], all_=True)), limit=CK.PRIVATE_MAX)
    n_g = sum(1 for x in vis if CK.level(x) == "info")
    n_all = sum(1 for x in rm["items"] if CK.level(x) == "info")
    check(f"另有 {n_all} 条提示" in allp and f"另有 {n_g} 条提示" in txt and n_all == n_g + 1 and "还有" not in allp.split("\n")[-3],
          "私聊里的 AstrBot 管理员：全部都给（私聊多列几条；别的群那条提示也算进去）", (allp[-200:], n_g, n_all))
    cl = fk.check_chat(rep_ok)
    check(cl.split("\n")[0].endswith("：正常") and "【" not in cl and re.search(r"另有 .*\d+ 项正常", cl), "全正常：头一行「正常」，正常的只数个数", cl)
    c_ = fk.check_counts(rm["items"])
    check(fk.check_status_line(c_, CK.CMD).startswith(f"体检：有 {c_['error']} 件事要处理、{c_['warn']} 条建议（发 /记忆 体检 看）")
          and fk.check_status_line(fk.check_counts(rep_ok["items"]), CK.CMD) == "体检：正常",
          "/记忆 体检那一行汇总（fishkit.check_status_line）：有问题写几件几条；只有提示 → 「体检：正常」")

    # ═════════ 4 权限、节流、缓存（真的 main.py）═════════
    print("\n[4 /记忆 体检：谁能用、30 秒只回一次、结果缓存 60 秒]")
    ctx = Ctx(stars={"astrbot_plugin_fatfish_aiguard": types.SimpleNamespace(activated=True, star_cls=types.SimpleNamespace(
        is_bot=lambda uid: str(uid) == BOTX))})
    pl = make(None, ctx)
    pl.mem.store.add({"id": "fck1", "text": "阿木 养了一只橘猫", "uid": AMU, "who": "阿木", "scope": f"napcat:GroupMessage:{G1}",
                      "ts": time.time(), "said": time.time(), "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": time.time()})
    pl.mem.pending[f"napcat:GroupMessage:{G1}"] = {"lines": [{"mid": "1", "uid": AMU, "name": "阿木", "role": "user", "text": "在吗",
                                                              "ts": time.time()}], "last": time.time(), "fail_at": 0.0, "fails": 0}
    out_admin = await run(pl.cmd_checkup(Ev(WANG, gid="", card="老王", admin=True)))
    check(out_admin.startswith("鱼力max · 记忆卫生") and "体检（AstrBot 4.29.4）" in out_admin and "只读" in out_admin,
          "AstrBot 管理员私聊：能用（私聊里看全部）", out_admin[:200])
    out_flag = await run(pl.cmd_checkup(Ev(AMU, gid=G2, card="阿木", admin=True)))
    check(out_flag.startswith("鱼力max"), "AstrBot 管理员在群里（不是群主、群管理员）：也能用", out_flag[:80])
    out_owner = await run(pl.cmd_checkup(Ev(OWNER, gid=G1, card="阿珍", role="owner")))
    here = pl.checkup._here_item(f"napcat:GroupMessage:{G1}", pl.mem.masker.key("g", G1))
    check(out_owner.startswith("鱼力max") and fk.find_raw_ids(out_owner) == [] and G1 not in out_owner
          and "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。" in out_owner
          and out_owner.endswith("面板：WebUI 左侧「扩展功能」→「记忆卫生面板」（最上面点开「体检明细」）")
          and here["status"] == "ok" and "还没整理的 1 轮" in here["title"],
          "本群群主（原始事件里 role=owner）：在本群能用；本群「还没整理的聊天」那条现算（正常项，只数个数）；没有号码、群号；"
          "倒数第二行「只读…要改的请 AstrBot 管理员在 WebUI 里改」、最后一行写面板在哪（十一.2）", (out_owner, here))
    out_adm = await run(pl.cmd_checkup(Ev("50005", gid="7003", card="阿亮", role="admin")))
    check(out_adm.startswith("鱼力max"), "群管理员（role=admin）：在本群能用", out_adm[:80])
    out_fake = await run(pl.cmd_checkup(Ev("50006", gid="7004", card="群主", role="member")))
    check(out_fake == CM.DENY, "名片改成「群主」的普通群友：被拒（只认 QQ 给的身份）", out_fake)
    out_fake2 = await run(pl.cmd_checkup(Ev("50007", gid="7005", card="管理员", role="owner", post_type=None)))
    check(out_fake2 == CM.DENY, "别的插件拼的假事件（没有 post_type）写着 role=owner：不算", out_fake2)
    out_priv = await run(pl.cmd_checkup(Ev(XC, gid="", card="小橙")))
    check(out_priv == CM.DENY, "私聊里的普通人：被拒（私聊没有群身份）", out_priv)
    out_bot = await run(pl.cmd_checkup(Ev(BOTX, gid="7006", card="小机", role="admin")))
    check(out_bot == CM.DENY, "认 AI 认出来的别家机器人（就算是群管理员）：被拒", out_bot)
    ev_again = Ev("50008", gid=G1, card="阿亮", role="admin")
    again = await run(pl.cmd_checkup(ev_again))
    check(again == "" and ev_again.call_llm is True, "同一个群 30 秒内只回一次（换个管理员也不再回）；不回的那次也不把这一句交给模型", again)
    deny2 = await run(pl.cmd_checkup(Ev("50006", gid="7004", card="群主", role="member")))
    check(deny2 == "", "被拒的那句同一个人 30 秒内也只回一次", deny2)
    for k in list(pl.checkup._said):
        pl.checkup._said[k] -= 31
    again2 = await run(pl.cmd_checkup(Ev(OWNER, gid=G1, card="阿珍", role="owner")))
    check(again2.startswith("鱼力max"), "过了 30 秒：又能回了", again2[:60])
    r1 = pl.checkup.report()
    r2 = pl.checkup.report()
    ts0 = pl.checkup._cache[0]
    pl.checkup._cache = (ts0 - 61, r1)
    r3 = pl.checkup.report()
    r4 = pl.checkup.report(force=True)
    check(r1 is r2 and r3 is not r1 and r4 is not r3, "结果缓存 60 秒（过了 60 秒、force=1 重新查）")
    grp_items = CK.visible(pl.checkup.report()["items"], g=pl.mem.masker.key("g", G1))
    check(all(x["scope"] == "global" or x.get("_g") == pl.mem.masker.key("g", G1) for x in grp_items),
          "群里看到的只有全局项和本群的", [(x["id"], x["scope"]) for x in grp_items if x["scope"] != "global"])

    # ═════════ 5 开机日志、只读 ═════════
    print("\n[5 开机日志：只有问题行 + 一行汇总；只读]")
    pb = make({"extract": {"provider_id": "", "daily_max": 99999}}, Ctx(plats=[], platform_conf=[]))
    disk_before = sorted(p_.name for p_ in Path(pb.data_dir).iterdir()) if Path(pb.data_dir).exists() else []
    cfg_before = copy.deepcopy(dict(pb.config))
    LOG.lines.clear()
    rb2 = await pb.checkup.boot("开机")
    got = [m_ for _lv, m_ in LOG.lines if m_.startswith("[记忆卫生]")]
    probs2 = [x for x in rb2["items"] if x["status"] in ("error", "warn")]
    check(len(got) == len(probs2) + 1 and all("体检【要处理】" in x or "体检【建议】" in x for x in got[:-1]) and "体检（开机）：" in got[-1]
          and len(probs2) >= 2 and not any("对话模型" in x for x in got[:-1]),
          f"开机日志：只有要处理 / 建议（{len(probs2)} 条：没有 QQ 平台、数字超范围；整理记忆用对话模型只是提示、不进日志）+ 最后一行汇总", got)
    check(all(lv == "warning" for lv, m_ in LOG.lines[:-1] if m_.startswith("[记忆卫生] 体检【")) and not any("【正常】" in x or "【提示】" in x for x in got)
          and "条提示" in got[-1] and "只读" in got[-1],
          "问题行是 warning；正常的、提示的不进日志（汇总那行只数个数）", got[-2:])
    LOG.lines.clear()
    pb.mem._xstate()["model"] = "othermodel"   # 「现在」那半句变了（最近一次用的模型），还是同一项
    await pb.checkup.boot("平台加载完")
    got2 = [m_ for _lv, m_ in LOG.lines if m_.startswith("[记忆卫生]")]
    check(len(got2) == 1 and "体检（平台加载完）：" in got2[0], "第二次（平台加载完）：同一项 30 分钟内不重复记（「现在」变了也算同一项），只记汇总", got2)
    pb.checkup._logged = {k: v - 1801 for k, v in pb.checkup._logged.items()}
    LOG.lines.clear()
    await pb.checkup.boot("开机")
    check(len([m_ for _lv, m_ in LOG.lines if "体检【" in m_]) == len(probs2), "过了 30 分钟：照样再记", LOG.lines[-2:])
    disk_after = sorted(p_.name for p_ in Path(pb.data_dir).iterdir()) if Path(pb.data_dir).exists() else []
    check(pb.context.calls == 0 and dict(pb.config) == cfg_before and disk_before == disk_after,
          "体检只读：没调模型、没改配置、没多写文件", (pb.context.calls, disk_before, disk_after))
    pboot = make(None, Ctx(plats=[]))
    rbt = await pboot.checkup.boot("开机", booting=True)
    plat = ids(rbt["items"])["core.platform"]
    check(plat["status"] == "skip" and "开机" in plat["now"], "冷启动开机那一次：平台还没加载 → 记「查不了」（不误报错误）", plat)
    t = pb.checkup.schedule("开机", delay=30)
    t2 = pb.checkup.schedule("开机", delay=30)
    check(t is not None and t is t2 and t in pb.checkup.tasks, "同一个时机还没跑的那个在：不再起第二个（几个平台一起加载完只跑一次）")
    await pb.terminate()
    await asyncio.sleep(0)
    check(t.cancelled() or t.done(), "停用：还没跑的开机体检取消掉")

    # ═════════ 6 面板 doctor 接口 ═════════
    print("\n[6 面板 doctor 接口（GET）：三.2 的结构 + headline + peers，打码]")
    pw = make(None, Ctx())
    routes = {r[0]: r[2] for r in pw.context.registered_web_apis}
    check(routes.get(f"/{MAIN.PLUGIN_NAME}/doctor") == ["GET"] and pw.web_ok, "注册了 doctor（GET）", routes)
    pw.mem.pending[f"napcat:GroupMessage:{G1}"] = {"lines": [{"mid": "1", "uid": AMU, "name": "阿木", "role": "user", "text": "在吗",
                                                              "ts": time.time()}], "last": time.time(), "fail_at": 0.0, "fails": 0}
    WEB.query.clear()
    wd = await pw.web_doctor()
    data = wd.get("data") or {}
    blob = json.dumps(data, ensure_ascii=False)
    check(wd.get("status") == "ok" and {"summary", "items", "headline", "peers", "astrbot", "version"} <= set(data)
          and "faq" not in data and "line" not in data and set(data["summary"]) == set(CK.STATUS)
          and data["headline"] == fk.check_headline(data["summary"], data["items"])
          and all(all(k in x for k in FIELDS) for x in data["items"]) and "_g" not in blob,
          "返回三.2 的结构 + headline（一句话状态，fishkit.check_headline）+ peers；不再带整张「哪里不对」表；没有内部字段（_g）", sorted(data))
    check(not any(re.search(rf"(?<!\d){x}(?!\d)", blob) for x in (AMU, G1)) and "阿木" not in blob and "群#" in blob,
          "打码：没有号码、群号、名字（群写编码）", blob[:200])
    WEB.query["force"] = "1"
    c0 = pw.checkup._cache
    await pw.web_doctor()
    check(pw.checkup._cache is not c0, "带 force=1：重新查")
    WEB.query.clear()
    WEB.query["refresh"] = "1"
    c1 = pw.checkup._cache
    await pw.web_doctor()
    check(pw.checkup._cache is not c1, "带 refresh=1（面板外壳的「重新检查」）：也重新查")
    WEB.query.clear()
    snap = pw.snapshot()
    check(isinstance(snap.get("doctor"), dict) and set(snap["doctor"]) == {"error", "warn", "info", "ok", "skip", "at", "headline"},
          "面板 state 里顺带体检汇总（四级各几项 + 一句话状态）", snap.get("doctor"))
    pw._closed = True
    check((await pw.web_doctor()).get("status") == "error", "停了的旧实例：doctor 只说「停了」")
    pw._closed = False

    for p_ in LIVE:
        try:
            await p_.terminate()
        except Exception as e_:  # noqa: BLE001
            print("  terminate 出错：", repr(e_))


asyncio.run(main())
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
