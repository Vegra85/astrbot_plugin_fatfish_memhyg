#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""消息入口的单测（第 4 批：4.30 兼容 + 流式降级 + 报错识别 + 撤回、别家机器人、提炼模型回错格式）。
不用装 AstrBot：用一个假的 astrbot 包顶上（比 test_modules 的多几样：filter / Star / StarTools / sp），把真的 main.py 加载进来，
钩子（hook_allows、最低优先级的消息 handler、on_llm_response）都走 main.py 那一层。几秒钟。
python tests/test_entry.py [插件目录 默认上一层]

1 4.30（假 context 带 agent）：机器人正在回时被并进那一轮的那句 —— on_llm_request 不来、带 _follow_up_captured，照样转正进 pending；
  默认链路被拦（call_llm=True）、被停掉、指令、不是真人发的、群里没找它的：都不记；暂记以后才被停掉 / 拦下的丢掉；
  兄弟插件（活人感「攒一攒」）把几句并成一条：只记成一行，被并进去的暂记行去掉；还没定的这次先不交给模型；
  处理完了、没被并进去：认得内部键 → 丢掉，认不出 → 转正（宁可多记）；15 分钟还没定 → 转正；认内部键看的是 AstrBot 自己的源码
2 4.29.4（假 context 没有 agent）：最低优先级的 handler 也先暂记 —— 同一个人在工具循环里补的那句被截走（_follow_up_captured）照样转正，
  没被截走的照旧在 on_llm_request 里转正；处理完了没叫模型的丢掉；认不出规则（unknown）的照旧什么都不暂记
3 会话开关：假 sp 的 session_plugin_config 关了本插件 → 不注入、不记这一句、不记机器人的话；别的会话照常；4.30 上直接放行
4 on_llm_request 前后 req.contexts、req.system_prompt 原样不动（注入只进本轮临时段）；拿不到 TextPart 时这一轮不注入
5 报错：结果带 _llm_error_code、是人格自定义的报错文案、以 ERROR_HEADS 开头（含 4.30 的 LLM_RESULT 报错）、4.29.4 的 GENERAL_RESULT 报错、
  第三方 Agent Runner 的报错，都不记成机器人说的话（带回退检查）
6 流式：fk.turn_streaming 为真时靠 on_llm_response 记机器人那一行，一个事件只记一行（4.30 一轮里来好几次）；role=err 不记；非流式照旧 after_sent
7 撤回（memhyg-06）：还在攒着的那句删掉、立即落盘（机器人回它的那一行也删）；提炼进行中被撤回 → 回来的结果里出处含它的不存；
  已存的：出处只有它的「忘掉」（why=原话撤回了），好几条的只从 src 里去掉；已改的旧说法也忘掉（不再附「以前记的是…」）；
  禁忌的出处是它的删掉；通知比消息先到 → 这条到了不记；id 是 int 还是 str 都认；别的群同号的不动；群管撤回也算；
  guard.recall_forget 关了不处理；立即落盘没写成，重启读 pending.json 也不接回来；日志不带号码、名字；入口不 stop_event、不改唤醒
8 别家机器人（memhyg-24）：raw sender 带 is_robot / is_bot、在 guard.bot_ids 里、认 AI 的 is_bot 返回 True 的 → role=other_bot；
  给提炼模型看时标「某某（别家机器人）」；只靠这几行当出处的条不存（blocked.other_bot）；落盘再读进来还是 other_bot
9 parse_ex（memhyg-09）：剥 <think>（没闭合的尾巴也剥）；{"facts": []} 算认得；认不出 → 这批行留着、计 parse_fail、这个会话退避、
  账本照记次数（真花了 token）、熔断不算；连着两次才放弃并写一条事件；extract.parse 仍返回列表；最近一次失败的类型记下来
10 能力：开机 host_caps 存起来（TextPart、面板接口、运行中追加的规则、认不认得内部键、不适用的几条）
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import copy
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
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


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
    """AstrBot 的 sp：只认 session_plugin_config（4.29.4 WebUI「会话管理」按会话关插件写的就是它）"""

    def __init__(self):
        self.off = {}    # umo → [关掉的插件]
        self.reads = 0

    async def get_async(self, scope, scope_id, key, default=None):
        self.reads += 1
        if key == "session_plugin_config" and scope_id in self.off:
            return {scope_id: {"disabled_plugins": list(self.off[scope_id])}}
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
SP = FakeSP()
for name in ("astrbot", "astrbot.api", "astrbot.api.event", "astrbot.api.provider", "astrbot.api.star", "astrbot.core",
             "astrbot.core.agent", "astrbot.core.agent.message", "astrbot.core.pipeline", "astrbot.core.pipeline.process_stage",
             "astrbot.core.pipeline.process_stage.follow_up"):
    m = types.ModuleType(name)
    m.__path__ = []
    sys.modules[name] = m
api = sys.modules["astrbot.api"]
api.logger, api.sp, api.AstrBotConfig = LOG, SP, dict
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
E = importlib.import_module("memhyg_plugin.core.extract")
S = importlib.import_module("memhyg_plugin.core.store")
fk = importlib.import_module("memhyg_plugin.fishkit")

# 编的号码（5 位以内）和名字
BOT, AMU, XC, WANG, XJ = "99999", "10001", "20002", "10009", "30003"
G1, G2 = "7001", "7002"
P_AMU, P_XC = f"napcat:FriendMessage:{AMU}", f"napcat:FriendMessage:{XC}"
P_G1, P_G2 = f"napcat:GroupMessage:{G1}", f"napcat:GroupMessage:{G2}"
IDS = [AMU, XC, WANG, XJ, G1, G2]
NAMES = ["阿木", "小橙", "老王", "小机"]
TMP = Path(tempfile.mkdtemp(prefix="memhyg-entry-"))
AIGUARD = "astrbot_plugin_fatfish_aiguard"


class CommandFilter:
    """跟 AstrBot 的指令过滤器同名（fishkit.is_command 按类名认）"""


class Ctx:
    """假的 AstrBot context。agent=True：4.30（有 context.agent）；streaming：这个会话开着流式输出；
    reply：提炼模型回什么（字符串 / 函数(prompt) / async 函数）；peers：兄弟插件（认 AI）"""

    def __init__(self, agent=False, streaming=False, reply=None, peers=None, admins=(WANG,)):
        if agent:
            self.agent = types.SimpleNamespace()
        self.streaming, self.reply, self.peers, self.admins = streaming, reply, dict(peers or {}), list(admins)
        self.registered_web_apis, self.prompts, self.mode = [], [], "ok"

    def get_registered_star(self, name):
        return self.peers.get(name)

    def get_config(self, umo=None):
        return {"admins_id": self.admins, "provider_settings": {"streaming_response": self.streaming}}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.prompts.append(prompt)
        if self.mode == "timeout":
            raise asyncio.TimeoutError()
        out = self.reply(prompt) if callable(self.reply) else (self.reply if self.reply is not None else gen_kw(prompt))
        if asyncio.iscoroutine(out):
            out = await out
        return types.SimpleNamespace(role="assistant", completion_text=out)


class Plain:
    def __init__(self, text):
        self.text = text


class Result:
    """要发的结果：chain 里一段字；result_content_type 的 name（LLM_RESULT / GENERAL_RESULT / AGENT_RUNNER_ERROR）"""

    def __init__(self, text, kind="LLM_RESULT"):
        self.chain, self.type = [Plain(text)], None
        self.result_content_type = types.SimpleNamespace(name=kind)

    def is_llm_result(self):
        return self.result_content_type.name == "LLM_RESULT"

    def is_model_result(self):
        return self.result_content_type.name in ("LLM_RESULT", "AGENT_RUNNER_ERROR")

    def get_plain_text(self):
        return "".join(c.text for c in self.chain)


class Ev:
    """一条 QQ 消息（aiocqhttp，原始事件带 post_type）。_execution_active：AstrBot 处理这条的流水线还没跑完"""

    def __init__(self, uid, text, gid="", card="阿木", mid="1", wake=True, role="member", platform="aiocqhttp",
                 post_type="message", sender_extra=None):
        self.uid, self.gid, self.card = str(uid), str(gid), card
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result, self.call_llm, self._stopped = {}, None, False, False
        self._execution_active = True
        self.platform = platform
        snd = {"user_id": uid, "card": card, "nickname": card, "role": role}
        snd.update(sender_extra or {})
        raw = {"message_type": "group" if gid else "private", "sender": snd, "message_id": mid, "self_id": BOT,
               "message": [{"type": "text", "data": {"text": text}}]}
        if post_type:
            raw["post_type"] = post_type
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
        return self.platform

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

    def stop_event(self):
        self._stopped = True

    def should_call_llm(self, v):
        self.call_llm = bool(v)

    def is_private_chat(self):
        return not self.gid

    def get_messages(self):
        return []


def recall_ev(mid, gid="", uid=AMU, op=None):
    """撤回通知（aiocqhttp 把 notice 也变成普通事件进流水线：message_str 空、message_id 是随机的）"""
    ev = Ev(uid, "", gid=gid, mid="nt" + str(mid))
    raw = {"post_type": "notice", "notice_type": "group_recall" if gid else "friend_recall", "user_id": int(uid), "message_id": mid,
           "self_id": int(BOT), "time": int(time.time())}
    if gid:
        raw["group_id"] = int(gid)
        raw["operator_id"] = int(op or uid)
    ev.message_obj.raw_message = raw
    ev.is_at_or_wake_command = False
    return ev


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[], contexts=[], system_prompt="")


def resp(text, role="assistant"):
    return types.SimpleNamespace(role=role, completion_text=text)


KW = (("杭州", "阿木 住在杭州"), ("柯基", "小橙 家里养了一只柯基"), ("西湖", "阿木 订的酒店在西湖边"), ("开会", "阿木 明天要开会"),
      ("长沙", "小机 说它在长沙"), ("吉他", "阿木 在学吉他"))


def rows_of(prompt):
    """给提炼模型看的聊天记录 → [(行号, 那一行的字)]"""
    out = []
    for ln in prompt.splitlines():
        mm = re.match(r"^\[(\d+)\] [^\n]*?：(.*)$", ln)
        if mm:
            out.append((int(mm.group(1)), mm.group(2)))
    return out


def gen_kw(prompt):
    """假的提炼模型：按聊天里的关键词给事实（出处行号照写）"""
    facts = []
    for n, t in rows_of(prompt):
        for kw, fact in KW:
            if kw in t:
                facts.append({"text": fact, "src": [n], "importance": 3})
    return json.dumps({"facts": facts}, ensure_ascii=False)


_n = [0]
LIVE = []


def make(cfg=None, ctx=None):
    """真的 main.FatfishMemHyg（数据目录在临时目录里）"""
    _n[0] += 1
    StarTools.base = TMP / f"p{_n[0]}"
    pl = MAIN.FatfishMemHyg(ctx or Ctx(), cfg if cfg is not None else {"extract": {"every_rounds": 10, "daily_max": 50}})
    LIVE.append(pl)
    return pl


async def settle(pl):
    for _ in range(300):
        if not pl.mem.tasks and not pl.mem.bg:
            return
        await asyncio.sleep(0.01)


async def say(pl, ev, text=None):
    """一条消息走一遍：最高优先级的 handler → 最低优先级的 handler → （没被并进去的）回话请求"""
    await pl.on_message(ev)
    await pl.on_message_tail(ev)


def lines(pl, sc):
    return list((pl.mem.pending.get(sc) or {}).get("lines") or [])


def texts(pl, sc, role=None):
    return [ln["text"] for ln in lines(pl, sc) if role is None or ln.get("role") == role]


def blk(r):
    return "\n".join(p.text for p in r.extra_user_content_parts)


def pend_disk(pl):
    try:
        return json.loads((Path(pl.data_dir) / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def disk_lines(pl, sc):
    return ((pend_disk(pl).get("scopes") or {}).get(sc) or {}).get("lines") or []


def fact(text, uid=AMU, who="阿木", scope=P_AMU, src=("1",), **kw):
    t = time.time()
    f = {"id": "f" + str(abs(hash((text, uid, scope, t))))[:10], "text": text, "uid": uid, "who": who, "scope": scope, "ts": t,
         "said": t, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t, "src": list(src)}
    f.update(kw)
    return f


async def main():
    # ═════════ 1 4.30：被并进正在回的那一轮的那句 ═════════
    print("[1 4.30（假 context 带 agent）：被并进正在回的那一轮的那句照样记得上]")
    ctx = Ctx(agent=True)
    p = make({"extract": {"every_rounds": 10, "daily_max": 50}}, ctx)
    p.mem._steer_ok = True   # 假环境里读不到 AstrBot 的源码：当它认得内部键（认不出的退路下面另测）
    check(p.mem.steer_mode() == "any_sender", "带 context.agent 的认成 4.30（运行中追加：谁的话都可能并进）", p.mem.steer_mode())
    e1 = Ev(AMU, "我明天要去杭州出差", mid="701")
    await say(p, e1)
    ln1 = lines(p, P_AMU)
    check(len(ln1) == 1 and ln1[0].get("tent") and p.mem.progress(P_AMU, AMU)["rounds"] == 0,
          "（准备）最低优先级的 handler 先暂记了这一句（还没定，不算一轮）", ln1)
    check(not e1._stopped and e1.is_at_or_wake_command is True and e1.call_llm is False,
          "入口不 stop_event、不改唤醒标记、不挡默认链路（别的插件照常看得到这条）")
    r1 = req("我明天要去杭州出差")
    await p.on_llm_req(e1, r1)
    ln1 = lines(p, P_AMU)
    check(len(ln1) == 1 and not ln1[0].get("tent") and "_ev" not in ln1[0] and e1.get_extra("memhyg_rec") == P_AMU,
          "回话请求来了：暂记的那句转正（只一行，不重复记）", ln1)
    e2 = Ev(AMU, "酒店订在西湖边", mid="702")
    await say(p, e2)
    e2.set_extra("_follow_up_captured", {"target_run_id": "t1"})   # AstrBot 把它并进了正在回的那一轮（on_llm_request 不会来）
    e2._execution_active = False
    check(len(lines(p, P_AMU)) == 2 and lines(p, P_AMU)[1].get("tent"), "机器人正在回时又来一句：先暂记", lines(p, P_AMU))
    e1.result = Result("好的，出差顺利")
    await p.after_sent(e1)
    got = [(ln.get("role"), ln["text"], bool(ln.get("tent"))) for ln in lines(p, P_AMU)]
    check(got == [("user", "我明天要去杭州出差", False), ("user", "酒店订在西湖边", False), ("assistant", "好的，出差顺利", False)],
          "这一轮回完：被并进去的那句（带 _follow_up_captured）转正进 pending，排在机器人那一行前面（回退检查：以前根本记不上）", got)
    await p.mem.save_async()
    check([x["text"] for x in disk_lines(p, P_AMU)] == ["我明天要去杭州出差", "酒店订在西湖边", "好的，出差顺利"],
          "转正以后才落盘（暂记行不落盘：事件引用只在内存）", disk_lines(p, P_AMU))
    p.mem.sub("extract")._d()["every_rounds"] = 2
    started = p.mem._maybe_extract(P_AMU, time.time())
    await settle(p)
    pr = ctx.prompts[-1] if ctx.prompts else ""
    check(started and "我明天要去杭州出差" in pr and "酒店订在西湖边" in pr and any("西湖" in f["text"] for f in p.mem.store.active()),
          "攒够了：被并进去的那句跟别的一起交给提炼模型、记下来了", pr[-300:])

    # 不记的几种
    pn = make(None, Ctx(agent=True))
    pn.mem._steer_ok = True
    eb = Ev(AMU, "被别的插件拦下的", mid="711")
    eb.call_llm = True   # 别的插件的闸门：should_call_llm(True) 挡了默认链路
    es = Ev(AMU, "被停掉的", mid="712")
    es._stopped = True
    ec = Ev(AMU, "记忆 我的", mid="713")
    ec.set_extra("activated_handlers", [types.SimpleNamespace(event_filters=[CommandFilter()])])
    ec2 = Ev(AMU, "/记忆 我的", mid="714")
    ec2.message_obj.raw_message["message"][0]["data"]["text"] = "/记忆 我的"
    ecr = Ev(AMU, "定时任务说的", mid="715", platform="cron")
    efk = Ev(AMU, "别的插件拼的假消息", mid="716", post_type=None)
    eng = Ev(XC, "群里没找它", gid=G1, card="小橙", mid="717", wake=False)
    for ev in (eb, es, ec, ec2, ecr, efk, eng):
        await say(pn, ev)
    check(not lines(pn, P_AMU) and not lines(pn, P_G1),
          "默认链路被拦（call_llm=True）、被停掉、指令（命中指令 / 「/」开头）、不是真人发的（定时任务、别的插件伪造的）、群里没找它的：都不暂记",
          {k: v["lines"] for k, v in pn.mem.pending.items()})
    for ev in (ecr, efk):   # 4.30 的定时任务唤醒、别的插件伪造的主动消息也会走到回话请求：请求里是任务说明，不是谁说的话
        await pn.on_llm_req(ev, req(ev.message_str))
    check(not lines(pn, P_AMU), "不是真人发的走到了回话请求：也不记（掉线补回重放的真人消息照记，见下）", lines(pn, P_AMU))
    erp = Ev(AMU, "掉线时说的那句", mid="720", post_type=None)
    erp.set_extra("fatfish_catchup", {"t": 1})   # 掉线补回重放的真人消息
    await pn.on_llm_req(erp, req("掉线时说的那句"))
    check(texts(pn, P_AMU) == ["掉线时说的那句"], "掉线补回重放的真人消息：照记", texts(pn, P_AMU))
    pn.mem.pending.clear()
    el = Ev(AMU, "暂记以后才被拦下的", mid="718")
    await say(pn, el)
    el._stopped = True   # 更晚的钩子（比如等待请求的钩子）把它停掉了
    el2 = Ev(AMU, "暂记以后默认链路被挡的", mid="719")
    await say(pn, el2)
    el2.call_llm = True
    pn.mem._settle(P_AMU, time.time())
    check(not lines(pn, P_AMU), "暂记以后才被停掉 / 被挡下的：定下来时丢掉", lines(pn, P_AMU))

    # 活人感「攒一攒」把几句并成一条
    pg = make(None, Ctx(agent=True))
    pg.mem._steer_ok = True
    a, b, c = Ev(AMU, "在吗", mid="721"), Ev(AMU, "问你个事", mid="722"), Ev(AMU, "明天几点开会", mid="723")
    ox = Ev(XC, "我也在", card="小橙", mid="724")
    for ev in (a, b, c):
        await say(pg, ev)
    await say(pg, ox)
    a._stopped = b._stopped = True        # 前两条被静悄悄停掉、并进了第三条
    c.set_extra("fatfish_gathered", 3)
    merged = "在吗\n问你个事\n明天几点开会"
    c.message_str = merged
    await pg.on_llm_req(c, req(merged))
    mine = [ln for ln in lines(pg, P_AMU) if ln.get("uid") == AMU]
    check(len(mine) == 1 and mine[0]["text"] == merged and not mine[0].get("tent"),
          "兄弟插件把几句并成一条：只记成一行（以并好的为准），被并进去的暂记行去掉", [(x["text"], x.get("tent")) for x in lines(pg, P_AMU)])
    check([x["text"] for x in lines(pg, P_XC)] == ["我也在"], "别人的暂记行不动", lines(pg, P_XC))
    a2, c2 = Ev(AMU, "嗯", mid="725"), Ev(AMU, "就这样吧", mid="726")
    for ev in (a2, c2):
        await say(pg, ev)
    await pg.on_llm_req(c2, req("嗯\n就这样吧"))   # 没写 fatfish_gathered：按整行对上也算
    check([x["text"] for x in lines(pg, P_AMU)][-1] == "嗯\n就这样吧" and "嗯" not in [x["text"] for x in lines(pg, P_AMU)],
          "没写并了几条、但请求里一行一句对得上：同样去掉", [x["text"] for x in lines(pg, P_AMU)])

    # 还没定的这次先不交给模型；处理完了没被并进去；一直定不下来
    cu = Ctx(agent=True)
    pu = make({"extract": {"every_rounds": 1, "daily_max": 50}}, cu)
    pu.mem._steer_ok = True
    w1 = Ev(AMU, "我在学吉他", mid="731")
    await say(pu, w1)
    await pu.on_llm_req(w1, req("我在学吉他"))   # 转正，攒够 1 轮 → 提炼
    w2 = Ev(AMU, "还在排队没定下来的这句", mid="732")
    await say(pu, w2)
    pu.mem._maybe_extract(P_AMU, time.time())
    await settle(pu)
    pr = cu.prompts[-1] if cu.prompts else ""
    left = [(x["text"], bool(x.get("tent"))) for x in lines(pu, P_AMU)]
    check("我在学吉他" in pr and "还在排队" not in pr and left == [("还在排队没定下来的这句", True)],
          "还没定的暂记行（流水线还在跑、没被并进去也没被停掉）：这次先不交给模型，留着", (pr[-200:], left))
    w2._execution_active = False   # 处理完了：没被并进去、也没走到 on_llm_request（比如这个会话关了 AI）
    pu.mem._settle(P_AMU, time.time())
    check(not lines(pu, P_AMU), "处理完了、没带 _follow_up_captured：认得内部键 → 丢掉（跟 4.29.4 一样，没叫模型的不记）", lines(pu, P_AMU))
    w3 = Ev(AMU, "内部键认不出时的这句", mid="733")
    await say(pu, w3)
    w3._execution_active = False
    pu.mem._steer_ok = False
    pu.mem._settle(P_AMU, time.time())
    check([(x["text"], bool(x.get("tent"))) for x in lines(pu, P_AMU)] == [("内部键认不出时的这句", False)],
          "认不出内部键（AstrBot 改了名）：一律转正（宁可多记一句找它的话）", lines(pu, P_AMU))
    pu.mem._steer_ok = True
    w4 = Ev(AMU, "一直定不下来的这句", mid="734")
    await say(pu, w4)
    pu.mem._settle(P_AMU, time.time() + MM.TENT_TTL - 5)
    still = bool(lines(pu, P_AMU)[-1].get("tent"))
    pu.mem._settle(P_AMU, time.time() + MM.TENT_TTL + 5)
    check(still and not lines(pu, P_AMU)[-1].get("tent"), f"一直定不下来：{MM.TENT_TTL // 60} 分钟以后转正", lines(pu, P_AMU)[-1])
    pb_ = make(None, Ctx(agent=True))
    pb_.mem._steer_ok = True
    wb = Ev(AMU, "退避时暂记的这句", mid="735")
    await say(pb_, wb)
    pb_.mem.pending[P_AMU].update(fail_at=time.time(), fails=1)   # 这个会话上次提炼失败了，正在退避
    wb._stopped = True
    started_b = pb_.mem._maybe_extract(P_AMU, time.time())
    check(not started_b and not lines(pb_, P_AMU), "会话在退避（不提炼）：暂记行照样定下来（被停掉的丢掉，事件引用早点放掉）", lines(pb_, P_AMU))
    # 认不认得内部键：看装着的 AstrBot 已经加载的那个模块的代码常量（v0.2.1 起不读它的源码文件：不读本插件目录以外的文件）
    src = TMP / "fakesrc"
    src.mkdir()
    fake_mods = {   # 跟 AstrBot 一样：键写在类的协程方法里（两版都在 InternalAgentSubStage.process 里 set_extra）
        "memhyg_fake_has": 'class Stage:\n    async def process(self, event, follow_up):\n        event.set_extra("_follow_up_captured", follow_up)\n',
        "memhyg_fake_nested": 'def outer(event):\n    def inner(v):\n        event.set_extra("_follow_up_captured", v)\n    return inner\n',
        "memhyg_fake_gone": 'class Stage:\n    async def process(self, event, follow_up):\n        event.set_extra("_steered_into", follow_up)\n',
        "memhyg_fake_comment": ('# 以前用的是 _follow_up_captured\ndef f(event):\n    """不再标 _follow_up_captured 了"""\n'
                                '    event.set_extra("_steered_into", 1)\n'),
    }
    for n_, body in fake_mods.items():
        (src / f"{n_}.py").write_text(body, encoding="utf-8")
    sys.path.insert(0, str(src))
    importlib.invalidate_caches()
    for n_ in fake_mods:
        importlib.import_module(n_)   # 先加载好（真 AstrBot 早就 import 过它自己的这个模块）
    import builtins
    orig_src = MM.STEER_SRC
    reads = []
    orig_rw = (Path.read_text, Path.read_bytes, builtins.open)

    def spy(fn):
        def w(*a, **k):
            reads.append(str(a[0])[-60:] if a else "?")
            return fn(*a, **k)
        return w

    try:
        Path.read_text, Path.read_bytes, builtins.open = (spy(f) for f in orig_rw)
        res = []
        for modname in (*fake_mods, "memhyg_no_such_module"):
            MM.STEER_SRC = modname
            pu.mem._steer_ok = None
            res.append(pu.mem.steer_key_ok())
    finally:
        Path.read_text, Path.read_bytes, builtins.open = orig_rw
        MM.STEER_SRC = orig_src
        sys.path.remove(str(src))
    check(res == [True, True, False, False, False],
          "认内部键看的是 AstrBot 已经加载的代码：方法里、嵌套函数里用着这个键 → 认得；改了名、只在注释 / 文档字符串里提到、"
          "模块加载不了 → 认不出（走转正的退路）", res)
    check(not reads, "认内部键不读任何文件（不读 AstrBot 的源码文件）", reads[:5])

    # ═════════ 2 4.29.4 ═════════
    print("\n[2 4.29.4（假 context 没有 agent）：同一个人在工具循环里补的那句被并进去，也记得上]")
    c4 = Ctx(agent=False)
    q = make({"extract": {"every_rounds": 10, "daily_max": 50}}, c4)
    q.mem._steer_ok = True   # 假环境里读不到 AstrBot 的源码：当它认得内部键（4.29.4 internal.py:203-219 也设 _follow_up_captured）
    check(q.mem.steer_mode() == "same_sender", "没有 context.agent、有 _ACTIVE_AGENT_RUNNERS：认成 4.29.4", q.mem.steer_mode())
    f1 = Ev(AMU, "我在学吉他", mid="741")
    await say(q, f1)
    ln41 = lines(q, P_AMU)
    check(len(ln41) == 1 and ln41[0].get("tent") and q.mem.progress(P_AMU, AMU)["rounds"] == 0,
          "最低优先级的 handler 先暂记这一句（还没定，不算一轮；4.29.4 同一个人在工具循环里补的话会被截走，on_llm_request 不来）", ln41)
    await q.on_llm_req(f1, req("我在学吉他"))
    f1.result = Result("加油")
    await q.after_sent(f1)
    check([(x["role"], x["text"]) for x in lines(q, P_AMU)] == [("user", "我在学吉他"), ("assistant", "加油")]
          and not any(x.get("tent") for x in lines(q, P_AMU)),
          "回话请求里记一行、发完记机器人那一行（跟以前一样）", lines(q, P_AMU))
    g1, g2 = Ev(AMU, "在吗", mid="742"), Ev(AMU, "明天几点开会", mid="743")
    for ev in (g1, g2):
        await say(q, ev)
    g1._stopped = True
    await q.on_llm_req(g2, req("在吗\n明天几点开会"))
    check(texts(q, P_AMU, "user")[-1] == "在吗\n明天几点开会" and len(texts(q, P_AMU, "user")) == 2,
          "活人感「攒一攒」并成一条：照旧记成一轮（并好的那句）", texts(q, P_AMU))
    # 机器人在工具循环里时他又补了一句：被并进下一次工具结果（_follow_up_captured），on_llm_request 不来 —— 照样转正
    f3 = Ev(AMU, "顺便帮我查下明天的天气", mid="744")
    await say(q, f3)
    f3.set_extra("_follow_up_captured", {"target_run_id": "741"})
    f3._execution_active = False
    f2 = Ev(AMU, "我明天要去杭州", mid="745")
    await say(q, f2)
    await q.on_llm_req(f2, req("我明天要去杭州"))
    f2.result = Result("好的，查到了")
    await q.after_sent(f2)
    got4 = [(x["role"], x["text"], bool(x.get("tent"))) for x in lines(q, P_AMU)][-3:]
    check(got4 == [("user", "顺便帮我查下明天的天气", False), ("user", "我明天要去杭州", False), ("assistant", "好的，查到了", False)],
          "被截走的那句（带 _follow_up_captured）：回完这一轮照样转正（回退检查：以前 4.29.4 上它永远记不上）；没被截走的照旧在 on_llm_request 里转正", got4)
    f4 = Ev(AMU, "处理完了也没叫模型的这句", mid="746")
    await say(q, f4)
    f4._execution_active = False
    q.mem._settle(P_AMU, time.time())
    check("处理完了也没叫模型的这句" not in texts(q, P_AMU), "处理完了、没被截走、也没走到 on_llm_request：丢掉（跟以前一样，没叫模型的不记）", texts(q, P_AMU))
    unk = make({"extract": {"every_rounds": 10, "daily_max": 50}}, Ctx(agent=False))
    unk.mem._steer = "unknown"
    await say(unk, Ev(AMU, "认不出规则时的这句", mid="747"))
    check(not lines(unk, P_AMU), "认不出「运行中追加」的规则（unknown）：最低优先级的 handler 照旧什么都不记", lines(unk, P_AMU))

    # ═════════ 3 会话开关 ═════════
    print("\n[3 会话开关：4.29.4 上按会话关了本插件，钩子也停；4.30 上 AstrBot 自己挡，直接放行]")
    fk._HOOK_CACHE.clear()
    SP.off = {P_XC: [MAIN.PLUGIN_NAME]}
    h = make(None, Ctx(agent=False))
    now = time.time()
    h.mem.store.add_taboo(XC, "小橙", "叫", "橙子", P_XC, "9", now)
    h.mem.store.add_taboo(AMU, "阿木", "叫", "木头", P_AMU, "8", now)
    hx = Ev(XC, "在吗", card="小橙", mid="751")
    rx = req("在吗")
    await h.on_llm_req(hx, rx)
    await h.on_llm_req_late(hx, rx)
    check(not rx.extra_user_content_parts and not lines(h, P_XC) and SP.reads >= 1,
          "这个会话里关了本插件：回话请求不注入、也不记这一句（回退检查：4.29.4 以前钩子照样跑）", (blk(rx), lines(h, P_XC)))
    h.mem.pending[P_XC] = {"lines": [{"mid": "750", "uid": XC, "name": "小橙", "role": "user", "text": "之前攒的", "ts": now}],
                           "last": now, "fail_at": 0.0, "fails": 0}
    hx.set_extra("memhyg_rec", P_XC)
    hx.result = Result("你好呀")
    await h.after_sent(hx)
    await h.on_llm_resp(hx, resp("你好呀"))
    check(texts(h, P_XC, "assistant") == [], "发完 / 模型回了：也不记机器人的话", lines(h, P_XC))
    ha = Ev(AMU, "在吗", mid="752")
    ra = req("在吗")
    await h.on_llm_req(ha, ra)
    check("别叫他「木头」" in blk(ra) and lines(h, P_AMU), "别的会话照常：注入、记这一句", blk(ra))
    fk._HOOK_CACHE.clear()
    h30 = make(None, Ctx(agent=True))
    h30.mem.store.add_taboo(XC, "小橙", "叫", "橙子", P_XC, "9", now)
    reads = SP.reads
    hx3 = Ev(XC, "在吗", card="小橙", mid="753")
    rx3 = req("在吗")
    await h30.on_llm_req(hx3, rx3)
    check("别叫他「橙子」" in blk(rx3) and SP.reads == reads, "4.30：钩子开头直接放行（AstrBot 自己按会话挡，不读 sp）", blk(rx3))
    SP.off = {}
    fk._HOOK_CACHE.clear()

    # ═════════ 4 contexts / system_prompt 不动；没有 TextPart 不注入 ═════════
    print("\n[4 回话请求前后 req.contexts、req.system_prompt 原样不动；拿不到 TextPart 时这一轮不注入]")
    k = make(None, Ctx(agent=True))
    k.mem.store.add(fact("阿木 养了一只橘猫", src=("760",)))
    k.mem.store.add_taboo(AMU, "阿木", "叫", "木头", P_AMU, "8", time.time())
    ek = Ev(AMU, "我家橘猫最近怎么样", mid="761")
    rk = req("我家橘猫最近怎么样")
    rk.contexts = [{"role": "user", "content": "以前说过的话"}, {"role": "assistant", "content": "以前回的话"}]
    rk.system_prompt = "你是一个 QQ 机器人"
    before = copy.deepcopy((rk.contexts, rk.system_prompt))
    await say(k, ek)
    await k.on_llm_req(ek, rk)
    await k.on_llm_req_late(ek, rk)
    check((rk.contexts, rk.system_prompt) == before and "橘猫" in blk(rk) and all(p_._no_save for p_ in rk.extra_user_content_parts),
          "contexts、system_prompt 原样；记得的事只进本轮临时段（mark_as_temp）", blk(rk))
    orig_tp = MM.TextPart
    MM.TextPart = None
    try:
        ek2 = Ev(AMU, "我家橘猫最近怎么样", mid="762")
        rk2 = req("我家橘猫最近怎么样")
        rk2.system_prompt = "你是一个 QQ 机器人"
        await say(k, ek2)
        await k.on_llm_req(ek2, rk2)
    finally:
        MM.TextPart = orig_tp
    check(not rk2.extra_user_content_parts and rk2.system_prompt == "你是一个 QQ 机器人" and not ek2.get_extra("memhyg_tent"),
          "拿不到 TextPart：这一轮不注入，也不退回去改 system_prompt（fk.inject_facts 会退回去改，所以不用它）", (blk(rk2), rk2.system_prompt))

    # ═════════ 5 报错不当成机器人说的话 ═════════
    print("\n[5 AstrBot 的报错文案不记成机器人说的话]")
    rp = make(None, Ctx(agent=True))

    async def turn(text, mid, result, extra=None):
        ev = Ev(AMU, text, mid=mid)
        await say(rp, ev)
        await rp.on_llm_req(ev, req(text))
        ev._extra.update(extra or {})
        ev.result = result
        await rp.after_sent(ev)
        return texts(rp, P_AMU, "assistant")

    bots0 = await turn("第一句", "771", Result("LLM 请求失败：模型不存在"), {"_llm_error_code": "noProvider"})
    bots1 = await turn("第二句", "772", Result("呜呜我出错了，等会儿再试"), {"persona_custom_error_message": "呜呜我出错了，等会儿再试"})
    bots2 = await turn("第三句", "773", Result("Error occurred during AI execution.\nLLM 请求失败：连不上"))
    bots3 = await turn("第四句", "774", Result("LLM 响应错误: 连不上", kind="GENERAL_RESULT"))
    bots4 = await turn("第五句", "775", Result("第三方 runner 出错了", kind="AGENT_RUNNER_ERROR"))
    check(bots0 == [] and bots1 == [] and bots2 == [] and bots3 == [] and bots4 == [],
          "带 _llm_error_code 的、人格自定义的报错文案、ERROR_HEADS 开头的（4.30 的 LLM_RESULT 报错）、4.29.4 的 GENERAL_RESULT 报错、"
          "第三方 Agent Runner 的报错：都不记", (bots0, bots1, bots2, bots3, bots4))
    bots5 = await turn("第六句", "776", Result("好的，记下了"))
    check(bots5 == ["好的，记下了"], "正常的模型回复照记", bots5)
    bots5b = await turn("第六句半", "778", Result("这是别的插件的固定回复", kind="GENERAL_RESULT"))
    check(bots5b == ["好的，记下了"], "不是模型回的（指令回复、别的插件的固定回复）：不记", bots5b)
    orig_rt = MM.fk.reply_text
    MM.fk.reply_text = lambda ev, **kw: orig_rt(ev, skip_errors=False)
    try:
        bots6 = await turn("第七句", "777", Result("Error occurred during AI execution.\nLLM 请求失败：连不上"))
    finally:
        MM.fk.reply_text = orig_rt
    check("Error occurred during AI execution.\nLLM 请求失败：连不上" in bots6,
          "回退检查：不滤报错的话，4.30 的 LLM_RESULT 报错会被记成机器人说的话（上面那条测得出这个毛病）", bots6)

    # ═════════ 6 流式 ═════════
    print("\n[6 流式输出：靠 on_llm_response 记机器人那一行，一个事件只记一行]")
    cs = Ctx(agent=True, streaming=True)
    st = make(None, cs)
    es1 = Ev(AMU, "明天几点开会", mid="781")
    await say(st, es1)
    await st.on_llm_req(es1, req("明天几点开会"))
    check(fk.turn_streaming(cs, es1), "（准备）这个会话开着流式（fk.turn_streaming）")
    await st.on_llm_resp(es1, resp("<think>想一想</think>下午三点"))
    await st.on_llm_resp(es1, resp("下午三点"))            # 4.30 一轮里又来一次（一样的）
    await st.on_llm_resp(es1, resp("后天上午十点也有一个"))  # 又来一次（不一样）
    es1.result = Result("下午三点")
    await st.after_sent(es1)                                # 万一 after_message_sent 也来了
    bl = texts(st, P_AMU, "assistant")
    check(bl == ["下午三点\n后天上午十点也有一个"] and st.mem.stream_seen > 0,
          "按模型原文（去掉思考段）记机器人那一行；同一个事件来几次都只记一行（一样的不重复）；after_sent 不再多记", bl)
    es2 = Ev(AMU, "再问一句", mid="782")
    await say(st, es2)
    await st.on_llm_req(es2, req("再问一句"))
    await st.on_llm_resp(es2, resp("LLM 响应错误: 连不上", role="err"))
    await st.on_llm_resp(es2, resp("Output stopped."))
    check(texts(st, P_AMU, "assistant") == bl, "role=err、叫停文案：不记", texts(st, P_AMU, "assistant"))
    cn = Ctx(agent=True, streaming=False)
    nst = make(None, cn)
    en = Ev(AMU, "明天几点开会", mid="783")
    await say(nst, en)
    await nst.on_llm_req(en, req("明天几点开会"))
    await nst.on_llm_resp(en, resp("下午三点（模型原文）"))
    before_sent = texts(nst, P_AMU, "assistant")
    en.result = Result("下午三点（真发出去的）")
    await nst.after_sent(en)
    check(before_sent == [] and texts(nst, P_AMU, "assistant") == ["下午三点（真发出去的）"],
          "非流式：on_llm_response 不记，照旧在 after_sent 里记真发出去的那份", texts(nst, P_AMU))

    # ═════════ 7 撤回 ═════════
    print("\n[7 撤回：撤回的话不记，已经记下的也忘掉]")
    LOG.lines.clear()
    rc = make({"extract": {"every_rounds": 10, "daily_max": 50}}, Ctx(agent=True))
    x1 = Ev(AMU, "我家住在西湖区桂花小区", mid=801)          # OneBot 给的 message_id 是 int
    await say(rc, x1)
    await rc.on_llm_req(x1, req("我家住在西湖区桂花小区"))
    x1.result = Result("好的，桂花小区")
    await rc.after_sent(x1)
    x2 = Ev(AMU, "今天好累", mid=802)
    await say(rc, x2)
    await rc.on_llm_req(x2, req("今天好累"))
    await rc.mem.save_async()
    check(len(disk_lines(rc, P_AMU)) == 3, "（准备）攒了两句 + 机器人一行，落盘了", disk_lines(rc, P_AMU))
    notice = recall_ev("801")                                # 通知里的 id 是字符串：照样对得上
    await rc.on_message(notice)
    mem_left = [x["text"] for x in lines(rc, P_AMU)]
    disk_left = [x["text"] for x in disk_lines(rc, P_AMU)]   # 没有 await：看的是「立即」
    check(mem_left == ["今天好累"] and disk_left == ["今天好累"],
          "还在攒着的那句删掉（机器人回它的那一行也删），pending.json 立即重写；id 是 int 还是 str 都认", (mem_left, disk_left))
    check(not notice._stopped and notice.call_llm is False, "撤回通知：不 stop_event、不挡默认链路")
    # 提炼进行中被撤回
    gate = asyncio.Event()

    async def slow(prompt):
        await gate.wait()
        return gen_kw(prompt)

    cg = Ctx(agent=True, reply=slow)
    rg = make({"extract": {"every_rounds": 2, "daily_max": 50}}, cg)
    y1 = Ev(XC, "我住在杭州", gid=G1, card="小橙", mid="811")
    y2 = Ev(AMU, "我家养了一只柯基", gid=G1, mid="812")
    for ev, t in ((y1, "我住在杭州"), (y2, "我家养了一只柯基")):
        await say(rg, ev)
        await rg.on_llm_req(ev, req(t))
    await asyncio.sleep(0.05)
    check(rg.mem.busy, "（准备）攒够了，正在等提炼模型")
    await rg.on_message(recall_ev(811, gid=G1, uid=XC, op=WANG))   # 群管理员撤回的：也算
    gate.set()
    await settle(rg)
    got = [f["text"] for f in rg.mem.store.active()]
    check(not any("杭州" in t for t in got) and any("柯基" in t for t in got) and rg.mem.store.today()["blocked"].get("recalled") == 1,
          "提炼进行中被撤回的（群管撤回也算）：回来的结果里出处含它的条不存，别的照记；计 blocked.recalled", (got, rg.mem.store.today()["blocked"]))
    # 已经存下的
    rs = make(None, Ctx(agent=True))
    only = rs.mem.store.add(fact("阿木 住在西湖区", src=("821",)))
    many = rs.mem.store.add(fact("阿木 在学吉他", src=("822", "823")))
    old = rs.mem.store.add(fact("阿木 以前在北京上学", src=("824",), status="superseded", changed_ts=time.time()))
    new = rs.mem.store.add(fact("阿木 在上海上学", src=("825",), supersedes=[old["id"]]))
    other = rs.mem.store.add(fact("小橙 住在西湖区", uid=XC, who="小橙", scope=P_G2, src=("821",)))
    rs.mem.store.add_taboo(AMU, "阿木", "叫", "木头", P_AMU, "831", time.time())
    rs.mem.store.add_taboo(AMU, "阿木", "提", "考研", P_AMU, "832", time.time())
    rs.mem.store.add_taboo(AMU, "阿木", "提", "考研", P_AMU, "833", time.time())   # 同一件事说了两遍
    check(rs.mem.store.latest_old(new, 30) is old, "（准备）新说法想起来时会附「以前记的是…」")
    rs.mem.store.save(force=True)
    rs.mem.store.save(force=True)   # 第二次写之前把旧文件备份成 backups/memory.bak-<今天>.json（里面有这几条禁忌）
    bdir = Path(rs.data_dir) / "backups"

    def bak_text():
        return "\n".join(f.read_text(encoding="utf-8") for f in sorted(bdir.glob("memory.bak-*.json")))

    had = "木头" in bak_text() and "住在西湖区" in bak_text()
    for mid in (821, "822", 824, 831, 832):
        await rs.on_message(recall_ev(mid))
    await settle(rs)
    check(had and "木头" not in bak_text() and "考研" in bak_text() and "住在西湖区" in bak_text(),
          "禁忌是真删：每日备份里的这一条也删了（跟 /记忆 删 一样）；忘掉的记忆是软删，备份里不动", bak_text()[-300:])
    check(only["status"] == "forgotten" and only.get("why") == "原话撤回了" and only["id"] in [f["id"] for f in rs.mem.store.facts],
          "出处只有这一条的：变「忘掉」（why=原话撤回了，面板能找回）", only)
    check(many["status"] == "active" and many["src"] == ["823"], "出处有好几条的：只从 src 里去掉这一条（照样记得）", many)
    check(old["status"] == "forgotten" and rs.mem.store.latest_old(new, 30) is None,
          "已改的旧说法原话撤回了：也忘掉，想起新说法时不再附「以前记的是…」", old)
    check(other["status"] == "active" and other["src"] == ["821"], "别的群里同号的消息不动（按会话 + 消息 id 对号）", other)
    tb = {t["what"]: t.get("src") for t in rs.mem.store.data["taboos"]}
    check("木头" not in tb and tb.get("考研") == ["833"], "禁忌的出处是它的：删掉；说过两遍的只去掉这一遍", tb)
    # 通知比消息先到
    re_ = make(None, Ctx(agent=True))
    await re_.on_message(recall_ev(841))
    z = Ev(AMU, "以后别叫我木头了", mid=841)
    await say(re_, z)
    await re_.on_llm_req(z, req("以后别叫我木头了"))
    check(not lines(re_, P_AMU) and not re_.mem.store.data["taboos"], "撤回通知比消息先到：RecallBook 记着，这条到了不记（也不当禁忌）",
          (lines(re_, P_AMU), re_.mem.store.data["taboos"]))
    z2 = Ev(AMU, "我在学吉他", mid=842)
    await say(re_, z2)
    await re_.on_llm_req(z2, req("我在学吉他"))
    check(texts(re_, P_AMU) == ["我在学吉他"], "别的消息照常记", texts(re_, P_AMU))
    # 关掉
    roff = make({"guard": {"recall_forget": False}, "extract": {"every_rounds": 10, "daily_max": 50}}, Ctx(agent=True))
    fo = roff.mem.store.add(fact("阿木 住在西湖区", src=("851",)))
    zo = Ev(AMU, "今天好累", mid="852")
    await say(roff, zo)
    await roff.on_llm_req(zo, req("今天好累"))
    await roff.on_message(recall_ev(851))
    await roff.on_message(recall_ev(852))
    check(fo["status"] == "active" and texts(roff, P_AMU) == ["今天好累"], "guard.recall_forget 关掉：撤回不处理", (fo, texts(roff, P_AMU)))
    # 立即落盘没写成：重启读 pending.json 也不接回来
    cfg = {"extract": {"every_rounds": 10, "daily_max": 50}}
    rr = make(cfg, Ctx(agent=True))
    zr = Ev(AMU, "我的门牌号写错了", mid="861")
    await say(rr, zr)
    await rr.on_llm_req(zr, req("我的门牌号写错了"))
    await rr.mem.save_async()
    orig_flush = MM.MemoryMod._flush_pending_now
    MM.MemoryMod._flush_pending_now = lambda self: False
    try:
        await rr.on_message(recall_ev(861))
    finally:
        MM.MemoryMod._flush_pending_now = orig_flush
    on_disk = [x["text"] for x in disk_lines(rr, P_AMU)]
    rr.mem.store.save(force=True)
    rr._closed = True
    rr.mem.store.closed = True   # 这时候被强杀了
    StarTools.base = Path(rr.data_dir).parent
    rr2 = MAIN.FatfishMemHyg(Ctx(agent=True), cfg)
    LIVE.append(rr2)
    rr2.mem.progress(P_AMU, AMU)
    check(on_disk == ["我的门牌号写错了"] and not lines(rr2, P_AMU),
          "立即落盘那一下没写成（盘上还有）：存档里记着撤回了哪条，重启读 pending.json 时照样删掉", (on_disk, lines(rr2, P_AMU)))
    fn = MM._pending_scrub_mid("871", {"p": "napcat", "k": "friend", "u": AMU})
    broken = {"v": 1, "scopes": {P_AMU: {"lines": [{"mid": "871", "text": "撤回的"}, {"mid": "872", "text": "留着的"}]},
                                 P_XC: {"lines": [{"mid": "871", "text": "别人的同号"}]}}}
    out = fn(copy.deepcopy(broken))
    check(out and [x["mid"] for x in out["scopes"][P_AMU]["lines"]] == ["872"] and len(out["scopes"][P_XC]["lines"]) == 1
          and fn({"v": 1, "scopes": {}}) is None, "pending.json 的坏档里也按（会话、消息 id）删撤回的那句", out)
    recall_log = "\n".join(m for _, m in LOG.lines if "撤回" in m)
    check("有一条消息撤回了" in recall_log and not fk.find_raw_ids(recall_log) and not any(n in recall_log for n in NAMES)
          and "西湖" not in recall_log, "撤回的日志：只说删了 / 忘掉了几条，不带号码、名字、原话", recall_log[-400:])

    # ═════════ 8 别家机器人 ═════════
    print("\n[8 别家机器人：能当上下文，不能当出处]")
    peer = types.SimpleNamespace(activated=True, star_cls=types.SimpleNamespace(is_bot=lambda uid: str(uid) == "30004"))
    cb = Ctx(agent=False, peers={AIGUARD: peer})
    ob = make({"guard": {"bot_ids": ["30005"]}, "extract": {"every_rounds": 50, "daily_max": 50}, "main": {}}, cb)
    cases = [(XJ, "我在长沙", {"is_robot": True}), ("30006", "我是机器人", {"is_bot": 1}), ("30005", "我也是机器人", {}),
             ("30004", "认 AI 认出来的", {}), (AMU, "我住在杭州", {})]
    for i, (uid, t, extra) in enumerate(cases):
        ev = Ev(uid, t, gid=G1, card="小机" if uid != AMU else "阿木", mid=str(880 + i), sender_extra=extra)
        await say(ob, ev)
        await ob.on_llm_req(ev, req(t))
    roles = [(x["uid"], x["role"]) for x in lines(ob, P_G1)]
    check(roles == [(XJ, "other_bot"), ("30006", "other_bot"), ("30005", "other_bot"), ("30004", "other_bot"), (AMU, "user")],
          "raw sender 带 is_robot / is_bot、在 guard.bot_ids 里、认 AI 的 is_bot 说是的：记成 role=other_bot；真人照旧", roles)
    check(ob.mem.progress(P_G1)["rounds"] == 1, "别家机器人的话不算「攒了几轮」", ob.mem.progress(P_G1))
    _sys, user, _idm = E.build(lines(ob, P_G1), [], time.time())
    check("小机（别家机器人）：我在长沙" in user and XJ not in user and "别家机器人" in _sys,
          "给提炼模型看时标「某某（别家机器人）」，照旧不带号码；规矩里写明不能当依据", user[-400:])
    rep = E.apply(S.Store(TMP / "ob.json"), ob.mem.curve(), P_G1, lines(ob, P_G1),
                  [{"text": "小机 说它在长沙", "src": [1]}, {"text": "阿木 住在杭州", "src": [5]},
                   {"text": "阿木 住在杭州 小机 也说过", "src": [1, 5], "key": "阿木.住处"}], {}, time.time())
    added = [(f["text"], f["uid"], f["src"]) for f in rep["added"]]
    check(rep["blocked"].get("other_bot") == 1 and ("阿木 住在杭州", AMU, ["884"]) in added
          and all("880" not in f["src"] for f in rep["added"]),
          "只靠别家机器人那几行当出处的条不存（blocked.other_bot）；跟真人的混在一起的，出处只算真人那几行", (rep["blocked"], added))
    ob.mem._touch(P_G1)
    ob.mem._flush_pending_now()
    roles_disk = [x["role"] for x in disk_lines(ob, P_G1)]
    back = [MM._san_line(x)["role"] for x in disk_lines(ob, P_G1)]   # 重启读进来时每行照约定的字段再洗一遍
    check(roles_disk[:4] == ["other_bot"] * 4 and roles_disk[4] == "user" and back == roles_disk,
          "落盘再读进来还是 other_bot（不会变回真人）", (roles_disk, back))
    check(XJ not in ob.mem.bot_set() and "30005" in ob.mem.bot_set() and "30004" in ob.mem.bot_set() and AMU not in ob.mem.bot_set(),
          "给 LivingMemory 写入前过滤的「别家机器人」：配置里的 + 认 AI 认出来的（不把它们算作说话人）")

    async def async_is_bot(uid):
        return True

    bad = types.SimpleNamespace(activated=True, star_cls=types.SimpleNamespace(is_bot=async_is_bot))
    ob2 = make(None, Ctx(agent=False, peers={AIGUARD: bad}))
    check(not ob2.mem.is_other_bot_uid(AMU), "认 AI 的 is_bot 写成了 async（不合约定）：当不是（不出错、不误判）")

    # ═════════ 9 提炼模型回错格式 ═════════
    print("\n[9 parse_ex：剥思考段；认不出不悄悄丢；连着两次才放弃]")
    ok1 = E.parse_ex('<think>想想 {"a": 1} 怎么写</think>\n{"facts": [{"text": "阿木 住在杭州", "src": [1]}]}')
    ok2 = E.parse_ex('{"facts": []}\n<think>还没想完 {"facts": [{"text": "半截')
    ok3 = E.parse_ex('先想想 {"x": 1} 嗯</think>\n{"facts": [{"text": "小橙 养了柯基", "src": [2]}]}')
    ok4 = E.parse_ex('{"facts": []}')
    ok5 = E.parse_ex('好的：{"memories": [{"text": "阿木 在学吉他", "src": [1]}]}')
    check(ok1[1] and ok1[0][0]["text"] == "阿木 住在杭州" and ok2 == ([], True) and ok3[1] and ok3[0][0]["text"] == "小橙 养了柯基"
          and ok4 == ([], True) and ok5[1] and len(ok5[0]) == 1,
          "思考段（成对的、没闭合的尾巴、只剩结尾标签的）剥掉再认；{\"facts\": []} 算认得", (ok1, ok2, ok3, ok4, ok5))
    # 思考段里常有「第 [1] 行」、写了一半的 JSON 草稿：不剥的话要么认不出，要么把草稿当成了结果
    th1 = E.parse_ex('<think>先看格式 {"facts": [{"text": "草稿", "src": [1]}]}</think>没什么可记的')
    th2 = E.parse_ex('{"facts": [{"text": "阿木 在学吉他", "src": [1]}]}\n<think>再看看第 [1] 行，{"a": 1}')
    th3 = E.parse_ex('先想想第 [2] 行 {"x": 1}</think>\n{"facts": [{"text": "小橙 养了柯基", "src": [2]}]}')
    check(th1 == ([], False) and th2[1] and [x["text"] for x in th2[0]] == ["阿木 在学吉他"] and th3[1] and th3[0][0]["text"] == "小橙 养了柯基",
          "思考段里有方括号、JSON 草稿的：草稿不当结果；没闭合的尾巴、只剩结尾标签的照样剥掉（回退检查：不剥这几条认错 / 认不出）", (th1, th2, th3))
    bads = [E.parse_ex(x) for x in ("没什么可记的", '{"facts": [{"text": "阿木住在杭', '["阿木住在杭州"]', '{"answer": "阿木住在杭州"}',
                                    "<think>想了半天没想完", "")]
    check(all(b == ([], False) for b in bads), "回了一段话、JSON 被截断、一串字符串、字段不对、只有没想完的思考、空的：认不出", bads)
    check(E.parse("没什么可记的") == [] and E.parse('{"facts": []}') == [] and E.parse('[{"text":"x","src":[1]}]')[0]["text"] == "x"
          and isinstance(E.parse("<think>x</think>[]"), list), "extract.parse 仍返回列表（老断言不动）")
    check(E.parse("没什么可记的") == E.parse('{"facts": []}') and E.parse_ex("没什么可记的")[1] != E.parse_ex('{"facts": []}')[1],
          "回退检查：只看 parse 的话分不出「没什么可记的」和「格式不对」（所以要 parse_ex）")
    replies = ["我想一想……这段聊天里阿木说了他住在杭州", "<think>嗯"]
    cf = Ctx(agent=False, reply=lambda prompt: (replies.pop(0) if replies else "") or gen_kw(prompt))
    pf = make({"extract": {"every_rounds": 1, "daily_max": 50}}, cf)
    LOG.lines.clear()
    v1 = Ev(AMU, "我住在杭州", mid="901")
    await pf.on_llm_req(v1, req("我住在杭州"))
    await settle(pf)
    pp = pf.mem.pending[P_AMU]
    xs = pf.mem._xstate()
    check(texts(pf, P_AMU) == ["我住在杭州"] and pf.mem.store.today().get("parse_fail") == 1 and pf.mem.ledger.used("extract") == 1
          and pf.mem.store.today()["calls"] == 1 and pp["fails"] == 1 and pp["fail_at"] > 0 and xs.get("streak", 0) == 0
          and xs.get("last_fail", {}).get("kind") == "format" and not pf.mem.store.active(),
          "认不出：这批行留着（回退检查：以前当成「记下 0 条」全清了）、计 parse_fail、账本照记次数（真花了 token）、这个会话退避、熔断不算",
          (texts(pf, P_AMU), pf.mem.store.today(), pp, xs))
    check(any("不是约定的格式" in m and "先留着" in m for _, m in LOG.lines) and not any("提炼了一次" in m for _, m in LOG.lines),
          "日志说清楚：格式不对、这段先留着（不再说「提炼了一次：记下 0 条」）", LOG.text()[-300:])
    v2 = Ev(AMU, "我在学吉他", mid="902")
    await pf.on_llm_req(v2, req("我在学吉他"))   # 退避期间又来一句
    check(not pf.mem._maybe_extract(P_AMU, time.time()) and pf.mem._retry_at(pp) - pp["fail_at"] == MM.FAIL_BACKOFF,
          "这个会话退避（10 分钟内不再试）", pp)
    pp["fail_at"] = time.time() - 2 * MM.FAIL_BACKOFF   # 等够了
    pf.mem._maybe_extract(P_AMU, time.time())
    await settle(pf)
    evs = [e_["text"] for e_ in pf.mem.store.data["events"]]
    check(texts(pf, P_AMU) == ["我在学吉他"] and pf.mem.store.today().get("parse_fail") == 2 and pf.mem.ledger.used("extract") == 2
          and any("两次都没按格式回，这 1 句放弃了" in x for x in evs),
          "连着两次认不出：那一句才放弃（写一条事件）；后来的那句只认不出一次，留着", (texts(pf, P_AMU), evs[-2:]))
    pp["fail_at"] = 0.0
    pf.mem._maybe_extract(P_AMU, time.time())
    await settle(pf)
    check(not texts(pf, P_AMU) and any("吉他" in f["text"] for f in pf.mem.store.active()) and pp["fails"] == 0,
          "模型这次按格式回了：照常记下，这个会话的退避清零", (texts(pf, P_AMU), [f["text"] for f in pf.mem.store.active()], pp))
    sp_ = pf.mem.spend_info()
    check(sp_["parse_fail"] == 2 and sp_["last_fail"].get("name") == "格式不对", "面板 / 体检的花费数据里有今天格式不对几次、最近一次失败的类型",
          (sp_["parse_fail"], sp_["last_fail"]))
    ct = Ctx(agent=False)
    ct.mode = "timeout"
    pt = make({"extract": {"every_rounds": 1, "daily_max": 50}}, ct)
    await pt.on_llm_req(Ev(AMU, "我住在杭州", mid="911"), req("我住在杭州"))
    await settle(pt)
    lf = pt.mem.spend_info()["last_fail"]
    check(lf.get("kind") == "timeout" and lf.get("name") == "超时" and pt.mem.ledger.used("extract") == 0,
          "接口失败（超时）：最近一次失败记「超时」（只写类型）；名额退回，跟格式不对分开", lf)

    # ═════════ 10 能力 ═════════
    print("\n[10 能力：开机存起来，体检用]")
    cap = make(None, Ctx(agent=True))
    await cap.initialize()
    hc = cap.mem._host_caps or {}
    check(hc.get("steering") == "any_sender" and hc.get("text_part") is True and hc.get("web_api") is False
          and isinstance(hc.get("steer_key"), bool) and hc.get("hook_filter") == "astrbot"
          and {"gate_in_handler", "busy_before_turn", "web_search"} <= set(hc.get("not_applicable") or ()),
          "开机 host_caps 存起来：运行中追加的规则、TextPart、面板接口、认不认得内部键、钩子谁来挡、不适用的几条", hc)
    cap29 = make(None, Ctx(agent=False))
    check(cap29.mem.host_caps().get("hook_filter") == "session_plugin_config", "4.29.4：钩子靠 fk.hook_allows 查 session_plugin_config")

    # ═════════ 11 写入卫生（第 5 批）：拦下的原因在日志、事件、面板里名字一致 ═════════
    print("\n[11 写入卫生：转述、玩笑 / 假设拦下；对不上原话只计数；证件号洗掉 —— 日志、事件、面板用同一份名字]")
    body = "11" + "01" + "05" + f"{1990}{3:02d}{7:02d}" + "12" + "3"
    w18 = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    r18 = (12 - sum(int(c_) * k_ for c_, k_ in zip(body, w18)) % 11) % 11
    id18 = body + ("X" if r18 == 10 else str(r18))   # 运行时拼的 18 位身份证（校验位现算；文件里不放长数字）

    def gen_b5(prompt):
        out = []
        for n, t in rows_of(prompt):
            for kw, ft in (("脾气", "老王脾气很差"), ("富婆", "阿木是富婆"), ("内向", "阿木性格内向"), ("转学", "阿木 不喜欢喝奶茶了"),
                           ("身份证", "阿木的身份证号是" + id18)):
                if kw in t:
                    out.append({"text": ft, "src": [n]})
        return json.dumps({"facts": out}, ensure_ascii=False)

    c11 = Ctx(agent=False, reply=gen_b5)
    p11 = make({"extract": {"every_rounds": 5, "daily_max": 50}}, c11)
    LOG.lines.clear()
    for i, t in enumerate(("听说老王脾气很差", "我已经是富婆了（bushi）", "我性格比较内向", "我转学了，现在在上海",
                           f"我身份证号是{id18}，帮我记一下")):
        await p11.on_llm_req(Ev(AMU, t, mid=str(1101 + i)), req(t))
    await settle(p11)
    day = p11.mem.store.today()
    kept = [f["text"] for f in p11.mem.store.active()]
    check(day["blocked"].get("hearsay") == 1 and day["blocked"].get("joke") == 1 and "inferred" not in day["blocked"],
          "听说来的评价（转述）、带 bushi 的（玩笑 / 假设）都拦下，计在今天的 blocked 里", day["blocked"])
    check("阿木性格内向" in kept and "阿木 不喜欢喝奶茶了" in kept and "阿木的身份证号是[身份证号]" in kept and not any("富婆" in x for x in kept),
          "本人用第一人称说自己的（「我性格比较内向」）照样记；对不上原话的照样记；证件号换成占位", kept)
    check((day.get("shadow") or {}).get("ungrounded") == 1 and "ungrounded" not in day["blocked"] and day.get("secret", 0) >= 1,
          "对不上原话只计数（今天的 shadow，不算拦下）；洗掉的证件号计 secret", (day.get("shadow"), day.get("secret")))
    pr11 = c11.prompts[-1] if c11.prompts else ""
    mem_txt = Path(p11.mem.store.path).read_text(encoding="utf-8") if Path(p11.mem.store.path).exists() else json.dumps(p11.mem.store.data, ensure_ascii=False)
    check(pr11 and id18 not in pr11 and "[身份证号]" in pr11 and id18 not in json.dumps(p11.mem.store.data, ensure_ascii=False) and id18 not in mem_txt,
          "给提炼模型的原话、存档里都没有那个身份证号", pr11[-200:])
    log11 = LOG.text()
    names_ = MM.BLOCK_NAME
    want_log = f"拦下 {names_['hearsay']} 1、{names_['joke']} 1；{names_['ungrounded']} 1"
    check(want_log in log11 and "去掉密钥 / 证件号" in log11 and id18 not in log11, f"日志：「{want_log}」+ 去掉密钥 / 证件号几处", log11[-400:])
    evs11 = [e_["text"] for e_ in p11.mem.store.data["events"]]
    check(any(want_log in x for x in evs11), "事件记录（面板「最近发生的」）跟日志一样", evs11[-1:])
    snap11 = p11.mem.snapshot()
    check(snap11["block_names"] == MM.BLOCK_NAME and snap11["shadow_keys"] == ["ungrounded"]
          and snap11["today"]["blocked"].get("hearsay") == 1 and snap11["today"]["shadow"].get("ungrounded") == 1,
          "面板数据带 block_names（跟日志同一份）和 shadow_keys；今天的 blocked / shadow 也在", {k: snap11[k] for k in ("block_names", "shadow_keys")})
    check({"inferred": "推断", "hearsay": "转述", "joke": "玩笑 / 假设", "ungrounded": "对不上原话（只记不拦）", "recalled": "撤回了",
           "other_bot": "别家机器人", "bot_only": "只有机器人说过"}.items() <= MM.BLOCK_NAME.items(),
          "拦下的原因都有中文名：转述、玩笑 / 假设、对不上原话（只记不拦）、撤回了、别家机器人、只有机器人说过", MM.BLOCK_NAME)

    for pl in LIVE:
        try:
            await pl.terminate()
        except Exception as e_:  # noqa: BLE001
            print("  terminate 出错：", repr(e_))

    # 只写自己的目录（v0.2.1，插件市场规则）：真的 main.py 跑完上面这些以后，每个假 plugin_data（TMP/p*）下只有本插件自己的目录
    print("\n[只写自己的目录：plugin_data 下除了本插件的目录没有别的（不建 fatfish_common）；盐在本插件目录里]")
    bases = sorted(x for x in TMP.glob("p*") if x.is_dir())
    extra_ = {b.name: sorted(x.name for x in b.iterdir() if x.name != MAIN.PLUGIN_NAME) for b in bases}
    extra_ = {k: v for k, v in extra_.items() if v}
    no_salt = [b.name for b in bases if (b / MAIN.PLUGIN_NAME).is_dir() and not (b / MAIN.PLUGIN_NAME / "fishkit_mask_salt.txt").is_file()]
    check(bases and not extra_ and not no_salt,
          f"{len(bases)} 个插件实例跑完：plugin_data 下只有 {MAIN.PLUGIN_NAME}/，盐（fishkit_mask_salt.txt）在它里面", (extra_, no_salt))


asyncio.run(main())
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
