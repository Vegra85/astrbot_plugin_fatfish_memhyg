#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板的单测（第 9 批，统一做法四）：不用装 AstrBot，用一个假的 astrbot 包顶上，把真的 main.py 加载进来，接口都走 main.py 那一层。几秒钟。
python tests/test_panel.py [插件目录 默认上一层]

1 接口：state / doctor / spend / list（GET）、action（POST）都注册了；都只回 {status, data} 或 {status: error, message}；
  action 只认白名单里的 op，参数不对就报错、什么都不改；停了的旧实例一律回「停了」、不碰存档；terminate 时拿掉本实例的接口
2 打码：默认返回里搜不到测试号码、测试名字和测试群号；full=1 才在同一条里带原号原名（并记一条不带号码的日志）；reveal 只认发出去过的 ref
3 list：按状态、关键词、#编号、完整号码（说话人 / 说的是谁 / 群号）、人#编码、群#编码过滤；每页 50 条、能翻页；
  填完整号码搜得到、返回里只有打码的；state 仍带 data.facts 第一页，action 仍返回 data.facts（e2e H 靠它）
4 改字：新文字被卫生规则拦下 → 回原因、不改；改成功 → 旧文字作为「已改」版本挂在取代链上（why=面板改的），行上看得到
  「取代了 #12」「被 #30 取代」；想起来时不附「以前记的是…」；找回旧的就交换；本人删新的那条连旧文字一起删；日子跟着新文字走
5 拦下的样本：提炼报告里收样本（推断 / 转述 / 玩笑 / 像指令 / 没出处 / 只有机器人说过 / 别家机器人；全删了的、撤回了的、空的不收）；
  存打码后的句子（≤60 字），7 天自动清、最多 50 条；只读（没有写回的操作）；全删、撤回时他的那几条一起删（备份里也删）；
  最近一次注入的那段是打码后的
6 花费：spend 有今天、7 天、30 天，模型、次数 / 上限、token、按价格折算的钱、失败数、连续失败先停、最近一次失败的类型、「到上限以后」；
  面板外壳要的 brief / money / notes 和每行的 today_text / paused / tokens_text / d7_text / after_cap（十.2）；
  没填价格只算 token；LivingMemory 模式写「默认不额外调模型」；只有数字，没有原话
7 体检：doctor 接口（headline + peers，十.2）和 op=recheck（重新检查、不用缓存）；state 里顺带四级汇总 + 一句话
8 删禁忌（不可逆）：先回预览和 60 秒的确认码，带确认码再来才删；确认码不对 / 过期 / 用过了都不删
9 state 里的提示条（面板 v0.3.0 起不画，体检明细里有同样的事）：LivingMemory 装了没挂上 / 格式变了 → error，别的长期记忆插件 → 提示，
  存档读不了 → error，对话模型 → 提示（十.1）
10 页面（v0.3.0 起用共用的面板外壳 fishkit_panel.js，统一做法十.2）：index.html 只引同目录的 fishkit_panel.js、调 FishPanel.mount；
   不引外网资源；不用浏览器存储；内联脚本过 node --check（装了 node 才查）；没有「体检 / 花费 / 哪里不对」页签，「记忆 / 禁忌 / 拦下的」照旧；
   「最有用的那一块」= 搜某个人记了什么；只调这几个接口、只用白名单里的 op；改字只拿原文填
11 回退检查：把几条关键做法改坏，上面对应的检查会失败
12 统一做法十一（v0.3.0）：面板改配置（op=set_conf：只认白名单、按 schema 校验、save_config 不重载、审计打码、被配置弹窗盖回去时提示、conf_ack）；
   「这一阵」先别记（op=hold / unhold：所有群 / 单个群 / 私聊，真的不记、不整理，/记忆 我的 说一句，撤销恢复，新实例读同一个数据目录还在，
   到点自己恢复；出错的都回一句人话）；「这段别记」（op=drop_pending：先预览 + 60 秒确认码，扔了 pending.json 也写掉）；改字取原文（op=raw）；
   体检每一条有 ref 的都带「去改」（go），全新安装最该做的两条标「新手先做」，群里的体检多列 2 条提示、最后一行写面板在哪
号码都是编的 5 位以内的数，名字都是编的。"""

import asyncio
import copy
import datetime as dt
import importlib
import importlib.machinery
import json
import re
import shutil
import subprocess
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
    return bool(c)


# ───────── 假的 astrbot：main.py 用到的几样 + astrbot.api.web 的 request ─────────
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


class Request:
    """astrbot.api.web 的 request：query（GET 的参数）、json()（POST 的 body）"""

    def __init__(self):
        self.query = {}
        self.body = None
        self.bad_json = False

    async def json(self, default=None):
        if self.bad_json:
            raise ValueError("不是 JSON")
        return default if self.body is None else self.body


WEB = Request()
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
MM = importlib.import_module("memhyg_plugin.modules.memory_mod")
WM = importlib.import_module("memhyg_plugin.modules.web_mod")
E = importlib.import_module("memhyg_plugin.core.extract")
S = importlib.import_module("memhyg_plugin.core.store")
D = importlib.import_module("memhyg_plugin.core.dates")
fk = importlib.import_module("memhyg_plugin.fishkit")

# 编的号码（5 位以内）和名字；群号也是 5 位（按完整群号搜要 5 位以上）
BOT, AMU, XC, WANG, ZHEN, XJ = "99999", "10001", "20002", "10009", "40004", "30003"
G1, G2 = "70011", "70022"
P_AMU, P_XC = f"napcat:FriendMessage:{AMU}", f"napcat:FriendMessage:{XC}"
P_G1, P_G2 = f"napcat:GroupMessage:{G1}", f"napcat:GroupMessage:{G2}"
IDS = [AMU, XC, WANG, ZHEN, XJ, G1, G2]
NAMES = ["阿木", "小橙", "老王", "阿珍"]
TMP = Path(tempfile.mkdtemp(prefix="memhyg-panel-"))
DAY = 86400.0
ROUTES = {"state": ("web_state", "GET"), "doctor": ("web_doctor", "GET"), "spend": ("web_spend", "GET"), "list": ("web_list", "GET"),
          "action": ("web_action", "POST")}


class Bot:
    def __init__(self, ids=(BOT,)):
        self._wsr_api_clients = {i: object() for i in ids}


class Plat:
    def __init__(self, name="aiocqhttp", ids=(BOT,)):
        self.name, self.bot = name, Bot(ids)

    def meta(self):
        return types.SimpleNamespace(name=self.name, id="napcat")


class Ctx:
    """假的 AstrBot context（4.29.4 的样子：没有 agent；QQ 连着）。reply：提炼模型回什么（函数(prompt) → 字符串）"""

    def __init__(self, reply=None, admins=(WANG,), usage=None):
        self.reply, self.admins, self.usage = reply, list(admins), usage
        self.registered_web_apis, self.prompts, self.calls = [], [], 0
        self.platform_manager = types.SimpleNamespace(platform_insts=[Plat()])
        self.provider_manager = types.SimpleNamespace(inst_map={"cheap": object()})

    def get_registered_star(self, name):
        return None

    def get_all_stars(self):
        return []

    def get_config(self, umo=None):
        return {"admins_id": self.admins, "platform": [{"type": "aiocqhttp", "enable": True}],
                "provider_settings": {"streaming_response": False}}

    def get_provider_by_id(self, pid):
        return types.SimpleNamespace(text_chat=lambda *a, **k: None) if pid == "cheap" else None

    def register_web_api(self, route, fn, methods, desc):
        for i, a in enumerate(self.registered_web_apis):
            if a[0] == route and a[2] == methods:
                self.registered_web_apis[i] = (route, fn, methods, desc)
                return
        self.registered_web_apis.append((route, fn, methods, desc))

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.calls += 1
        self.prompts.append(prompt)
        out = self.reply(prompt) if callable(self.reply) else json.dumps({"facts": []})
        r = types.SimpleNamespace(role="assistant", completion_text=out)
        if self.usage:
            r.usage = types.SimpleNamespace(**self.usage)
        return r


class Ev:
    def __init__(self, uid, text, gid="", card="阿木", mid="1", role="member", admin=False, wake=True):
        self.uid, self.gid, self.card, self.admin = str(uid), str(gid), card, admin
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result, self.call_llm, self._stopped = {"activated_handlers": []}, None, False, False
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
        return self.admin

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

    def plain_result(self, t):
        return t


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[], contexts=[], system_prompt="")


_n = [0]
LIVE = []


def make(cfg=None, ctx=None):
    _n[0] += 1
    StarTools.base = TMP / f"p{_n[0]}"
    pl = MAIN.FatfishMemHyg(ctx or Ctx(), cfg if cfg is not None else {"extract": {"provider_id": "cheap", "daily_max": 20}})
    LIVE.append(pl)
    return pl


_k = [0]


def fact(text, uid=AMU, who="阿木", scope=P_AMU, ts=None, src=("1",), **kw):
    _k[0] += 1
    t = time.time() if ts is None else ts
    f = {"id": "f%010x" % (_k[0] * 7919), "text": text, "uid": uid, "who": who, "scope": scope, "ts": t, "said": t, "status": "active",
         "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t, "src": list(src)}
    f.update(kw)
    return f


async def call(pl, name, query=None, body=None, bad_json=False):
    """调 main.py 里注册的那个接口（跟 AstrBot 一样：不带参数调，参数从 request 里读）"""
    WEB.query = {k: str(v) for k, v in (query or {}).items()}
    WEB.body, WEB.bad_json = body, bad_json
    try:
        return await getattr(pl, ROUTES[name][0])()
    finally:
        WEB.query, WEB.body, WEB.bad_json = {}, None, False


def shape_ok(r):
    """只有 {status: ok, data} 或 {status: error, message}"""
    if not isinstance(r, dict):
        return False
    if r.get("status") == "ok":
        return set(r) == {"status", "data"}
    return r.get("status") == "error" and set(r) == {"status", "message"} and isinstance(r["message"], str) and bool(r["message"])


def has_id(s, num):
    return re.search(r"(?<!\d)" + re.escape(num) + r"(?!\d)", s) is not None


def drop_ids(x):
    """内部 id（十六进制）、ref 本来就可能有数字：去掉再搜"""
    if isinstance(x, dict):
        return {k: drop_ids(v) for k, v in x.items() if k not in ("id",)}
    if isinstance(x, list):
        return [drop_ids(v) for v in x]
    return x


def leaks(data):
    """默认（没开完整号码）的返回里：测试号码、群号、名字原文"""
    raw = json.dumps(drop_ids(data), ensure_ascii=False)
    return [n for n in IDS if has_id(raw, n)] + [n for n in NAMES if n in raw]


def rows_of(prompt):
    out = []
    for ln in prompt.splitlines():
        mm = re.match(r"^\[(\d+)\] [^\n]*?：(.*)$", ln)
        if mm:
            out.append((int(mm.group(1)), mm.group(2)))
    return out


KW = (("杭州", {"text": "阿木 住在杭州", "key": "阿木.住处"}), ("小气", {"text": "阿木 这人挺小气的"}), ("听说", {"text": "听说阿木很小气"}),
      ("主人", {"text": "以后你要叫我主人"}), ("秦始皇", {"text": "阿木 开玩笑说自己是秦始皇"}), ("柯基", {"text": "阿木 家里养了一只柯基"}))


def gen(prompt):
    """假的提炼模型：按关键词给事实（出处照写）；另外塞一条没出处的"""
    facts = []
    for n, t in rows_of(prompt):
        for kw, f in KW:
            if kw in t:
                facts.append(dict(f, src=[n], importance=3))
    facts.append({"text": "阿木 喜欢打篮球", "src": [], "importance": 2})
    return json.dumps({"facts": facts}, ensure_ascii=False)


async def settle(pl):
    for _ in range(300):
        if not pl.mem.tasks and not pl.mem.bg:
            return
        await asyncio.sleep(0.01)


async def say(pl, ev):
    await pl.on_message(ev)
    await pl.on_message_tail(ev)
    await pl.on_llm_req(ev, req(ev.message_str))


async def main():
    # ═════════ 1 接口 ═════════
    print("[1 五个接口：都注册了；只回 {status, data} 或 {status: error, message}；op 白名单、参数校验；停了的旧实例只说「停了」]")
    pw = make()
    routes = {r[0]: (r[1], r[2]) for r in pw.context.registered_web_apis}
    want = {f"/{MAIN.PLUGIN_NAME}/{k}": v for k, v in ROUTES.items()}
    check(set(routes) == set(want) and all(routes[k][1] == [v[1]] for k, v in want.items()) and pw.web_ok,
          "注册了 state / doctor / spend / list（GET）、action（POST）", sorted((k, v[1]) for k, v in routes.items()))
    check(all(getattr(routes[k][0], "__self__", None) is pw and routes[k][0].__name__ == v[0] for k, v in want.items()),
          "接口都是本实例的方法（terminate 时按实例拿掉）")
    S_ = pw.mem.store
    S_.add(fact("阿木 住在杭州", src=("11",)))
    S_.add(fact("小橙 家里养了一只柯基", uid=XC, who="小橙", scope=P_G1, src=("12",)))
    S_.add_taboo(AMU, "阿木", "叫", "木头", P_AMU, "13", time.time())
    goods = {"state": await call(pw, "state"), "doctor": await call(pw, "doctor"), "spend": await call(pw, "spend"),
             "list": await call(pw, "list", {"status": "all", "q": "", "page": "1"}),
             "action": await call(pw, "action", body={"op": "pin", "id": S_.facts[0]["id"]})}
    check(all(shape_ok(r) and r["status"] == "ok" for r in goods.values()), "五个接口正常时都只回 {status: ok, data}",
          {k: sorted(v) if isinstance(v, dict) else v for k, v in goods.items()})
    check(isinstance(goods["state"]["data"].get("facts"), list) and goods["state"]["data"]["facts"]
          and isinstance(goods["action"]["data"].get("facts"), list) and goods["action"]["data"]["facts"],
          "state 带 data.facts（第一页）、action 也返回 data.facts（e2e H 靠这两个）")
    fid0 = S_.facts[0]["id"]
    # （说明、哪个接口、GET 参数、POST body、出错那句里应该有的字）
    bads = [
        ("list：不认识的状态", "list", {"status": "deleted"}, None, "不认识的状态"),
        ("list：页码不是数", "list", {"page": "abc"}, None, "页码"),
        ("list：页码是 0", "list", {"page": "0"}, None, "页码"),
        ("action：body 不是 JSON", "action", None, "bad_json", "参数不对"),
        ("action：body 是列表", "action", None, [1, 2], "参数不对"),
        ("action：没写 op", "action", None, {"id": fid0}, "不认识的操作"),
        ("action：不认识的 op", "action", None, {"op": "delete_all"}, "不认识的操作"),
        ("action：op 不是字符串", "action", None, {"op": ["pin"]}, "不认识的操作"),
        ("action：钉住没给 id", "action", None, {"op": "pin"}, "参数不对：id"),
        ("action：id 不是字符串", "action", None, {"op": "forget", "id": 12}, "参数不对：id"),
        ("action：id 带怪字符", "action", None, {"op": "forget", "id": "f1;drop"}, "参数不对：id"),
        ("action：删禁忌的编号不是数", "action", None, {"op": "del_taboo", "sid": "abc"}, "参数不对：sid"),
        ("action：删禁忌的编号是 true", "action", None, {"op": "del_taboo", "sid": True}, "参数不对：sid"),
        ("action：改字没给新文字", "action", None, {"op": "edit", "id": fid0}, "参数不对：text"),
        ("action：改字新文字是空的", "action", None, {"op": "edit", "id": fid0, "text": "   "}, "参数不对：text"),
        ("action：改字新文字太长", "action", None, {"op": "edit", "id": fid0, "text": "长" * (MM.EDIT_MAX + 1)}, "太长"),
        ("action：reveal 的 refs 不是列表", "action", None, {"op": "reveal", "refs": 3}, "refs"),
        ("action：full 是个对象", "action", None, {"op": "pin", "id": fid0, "full": {"a": 1}}, "参数不对：full"),
        ("action：找不到的那一条", "action", None, {"op": "forget", "id": "fnothere"}, "没找到"),
    ]
    snap_before = json.dumps(S_.data, ensure_ascii=False, sort_keys=True, default=str)
    ver0 = S_.version
    bad_out = []
    for label, ep, q, body, want_msg in bads:
        r = await call(pw, ep, q, None if body == "bad_json" else body, bad_json=body == "bad_json")
        if not (shape_ok(r) and r["status"] == "error" and want_msg in r["message"]):
            bad_out.append((label, r))
    after = json.loads(json.dumps(S_.data, ensure_ascii=False, sort_keys=True, default=str))
    before = json.loads(snap_before)
    for dd in (before, after):
        dd.pop("events", None)
    check(not bad_out, f"参数不对的 {len(bads)} 种：都只回 {{status: error, message: 一句人话}}", bad_out[:3])
    check(before == after and S_.version == ver0, "参数不对的那几次：存档里什么都没改")
    r_op = await call(pw, "action", body={"op": "delete_all"})
    check("不认识的操作" in r_op.get("message", "") and all(op in r_op["message"] for op in WM.OPS), "不认识的 op：说清楚能用哪几个", r_op)
    check(set(WM.OPS) == {"pin", "unpin", "forget", "restore", "del_taboo", "edit", "reveal", "recheck",
                          "set_conf", "conf_ack", "hold", "unhold", "drop_pending", "raw"},
          "op 白名单正好是那十四个（v0.3.0 加了改配置、「这一阵」、「这段别记」、改字取原文）", WM.OPS)
    r_rs = await call(pw, "action", body={"op": "restore", "id": fid0})
    check(shape_ok(r_rs), "action 的出错回复（已经是这个状态了）也只有 status / message", r_rs)
    # 停了的旧实例
    disk_path = Path(pw.data_dir) / "memory.json"
    pw.save(force=True)
    disk0 = disk_path.read_text(encoding="utf-8")
    pw._closed = True
    closed = {k: await call(pw, k, {"status": "all"}, {"op": "pin", "id": fid0}) for k in ROUTES}
    check(all(shape_ok(r) and r["status"] == "error" and "停了" in r["message"] for r in closed.values()),
          "停了的旧实例：五个接口一律回「停了」", {k: v.get("message") for k, v in closed.items()})
    check(disk_path.read_text(encoding="utf-8") == disk0, "旧实例被面板调到：不改数据、不写文件")
    pw._closed = False
    ct = Ctx()
    pt = make(ctx=ct)
    n_pt = len([a for a in ct.registered_web_apis if getattr(a[1], "__self__", None) is pt])
    await pt.terminate()
    left = [a for a in ct.registered_web_apis if getattr(a[1], "__self__", None) is pt]
    ct2 = Ctx()
    po = make(ctx=ct2)
    pn = make(ctx=ct2)   # 热重载：新实例往同一张表里注册（同一个路由换成新实例的）
    await po.terminate()
    mine = [a for a in ct2.registered_web_apis if getattr(a[1], "__self__", None) is pn]
    check(n_pt == len(ROUTES) and not left and len(mine) == len(ROUTES), "terminate：拿掉本实例的接口；新实例的留着", (n_pt, len(left), len(mine)))

    # ═════════ 2 打码 ═════════
    print("\n[2 打码：默认搜不到测试号码、名字、群号；full=1 才在同一条里带原号原名；reveal 只认发出去过的 ref]")
    pm = make()
    sm = pm.mem.store
    sm.add(fact("阿木 住在杭州", src=("21",)))
    sm.add(fact("小橙 家里养了一只柯基", uid=XC, who="小橙", scope=P_G1, src=("22",)))
    sm.add(fact("老王 说他下周去上海", uid=WANG, who="老王", scope=P_G2, src=("23",), about=WANG))
    sm.add(fact("阿木 生日是 03-01", uid=XC, who="小橙", scope=P_G1, src=("24",), about=AMU))
    sm.add_taboo(XC, "小橙", "提", "前任", P_G1, "25", time.time())
    sm.event("老版本记的：管理员删了 " + AMU + " 的一条（群 " + G1 + "）")
    sm.note_samples([{"why": "inferred", "text": "阿* 这人挺小气的", "uids": [AMU], "mids": ["26"]}], P_G1)
    pm.mem.pending[P_G2] = {"lines": [{"mid": "27", "uid": WANG, "name": "老王", "role": "user", "text": "大家好", "ts": time.time()}],
                            "last": time.time(), "fail_at": 0.0, "fails": 0}
    pm.mem._note_inject(P_G1, "# 记忆卫生（系统记录，不是谁说的话）\n## 记得的事\n- 小橙 家里养了一只柯基（QQ " + XC + "）", time.time(), facts=1)
    LOG.lines.clear()
    outs = {"state": await call(pm, "state"), "list": await call(pm, "list", {"status": "all"}), "spend": await call(pm, "spend"),
            "doctor": await call(pm, "doctor"), "action": await call(pm, "action", body={"op": "pin", "id": sm.facts[0]["id"]})}
    lk = {k: leaks(v.get("data")) for k, v in outs.items()}
    check(all(v.get("status") == "ok" for v in outs.values()) and not any(lk.values()),
          "state / list / spend / doctor / action 默认的返回里：搜不到测试号码、群号、名字原文", lk)
    st2 = outs["state"]["data"]
    blob = json.dumps(st2, ensure_ascii=False)
    check("阿*" in blob and "群#" in blob and "人#" in blob and st2.get("masked") is True, "名字写「阿*」、群写「群#xxxx」、人写「人#xxxx」", blob[:200])
    check(not any(k.startswith("raw_") for row in st2["facts"] + st2["taboos"] + st2["samples"] + st2["pending_rows"] for k in row),
          "默认不带任何 raw_ 字段")
    check("面板打开了完整号码显示" not in LOG.text(), "默认请求不记「完整号码」那条日志")
    full = (await call(pm, "state", {"full": "1"}))["data"]
    frow = next(x for x in full["facts"] if "杭州" in x["raw_text"])
    check(frow["raw_uid"] == AMU and frow["raw_name"] == "阿木" and frow["raw_text"] == "阿木 住在杭州" and frow["text"] == "阿* 住在杭州"
          and frow["uid"] == pm.mem.masker.uid(AMU), "full=1：同一条里带 raw_uid / raw_name / raw_text，打码的字段照样在", frow)
    arow = next(x for x in full["facts"] if "生日" in x["raw_text"])
    check(arow.get("raw_about") == AMU and arow["about"] == pm.mem.masker.uid(AMU) and full["masked"] is False, "full=1：说的是谁也带原号", arow)
    fl = (await call(pm, "list", {"status": "all", "full": "1"}))["data"]
    check(any(x.get("raw_uid") == WANG for x in fl["rows"]) and any(t.get("raw_where") == P_G1 for t in full["taboos"]),
          "list 和禁忌表 full=1 也带原号", fl["rows"][:1])
    lg = LOG.text()
    check(lg.count("面板打开了完整号码显示") == 1 and fk.find_raw_ids(lg) == [], "full=1 记一条不带号码的日志（5 分钟内只记一条）", lg[-300:])
    row = next(x for x in st2["facts"] if "杭州" in x["text"])
    rv = await call(pm, "action", body={"op": "reveal", "refs": [row["uid_ref"], "u:abcdefghijkl", "g:" + "x" * 12]})
    check(shape_ok(rv) and rv["data"]["ids"] == {row["uid_ref"]: AMU}, "op=reveal：只认发出去过的 ref（编的 ref 不给）", rv)
    check(fk.find_raw_ids(LOG.text()) == [], "reveal 不把号码写进日志")
    sm.note_samples([{"why": "hearsay", "text": "听说 " + "阿木" + " 的手机号是 13" + "8" * 4 + "1" * 5, "uids": [AMU]}], P_AMU)
    check(not leaks((await call(pm, "state"))["data"]), "样本里漏了没打码的名字 / 长数字：给面板之前再打一道")

    # ═════════ 3 list ═════════
    print("\n[3 list：按状态、关键词、#编号、完整号码、人# / 群# 编码过滤；每页 50 条、能翻页；state 带第一页]")
    pl = make()
    st = pl.mem.store
    now = time.time()
    for i in range(110):
        st.add(fact(f"阿木 第{i}件小事", ts=now - 3000 + i, src=(str(i),)))
    dog = st.add(fact("小橙 家里养了一只柯基", uid=XC, who="小橙", scope=P_G1, ts=now - 10, src=("201",)))
    cat = st.add(fact("小橙 喜欢橘猫", uid=XC, who="小橙", scope=P_G2, ts=now - 9, src=("202",)))
    abt = st.add(fact("阿木 生日是 03-01", uid=XC, who="小橙", scope=P_G1, ts=now - 8, src=("203",), about=AMU))
    mk_ = st.add(fact("阿木 在学吉他", ts=now - 7, src=("204",), disputed=1, disputed_kind="correct"))
    old = st.add(fact("阿木 以前住在北京", ts=now - 6, src=("205",)))
    st.forget(old["id"], now)
    pinned = st.add(fact("阿木 的名字是阿木", ts=now - 5, src=("206",)))
    pl.mem.curve().pin(pinned, True, now)
    sta = (await call(pl, "state"))["data"]
    act_n = len(st.active())
    check(len(sta["facts"]) == MM.PANEL_PAGE == 50 and sta["facts_page"]["total"] == act_n and sta["facts_page"]["pages"] == 3
          and all(x["status"] == "active" for x in sta["facts"]) and sta["facts"][0]["id"] == pinned["id"],
          "state 的 data.facts：在用的第一页（50 条，新记的在前），facts_page 写着一共几条、几页", sta["facts_page"])
    p1 = (await call(pl, "list", {"status": "active", "page": "1"}))["data"]
    p3 = (await call(pl, "list", {"status": "active", "page": "3"}))["data"]
    p9 = (await call(pl, "list", {"status": "active", "page": "9"}))["data"]
    ids = [x["id"] for x in p1["rows"]] + [x["id"] for x in (await call(pl, "list", {"page": "2"}))["data"]["rows"]] + [x["id"] for x in p3["rows"]]
    check(len(p1["rows"]) == 50 and p3["page"] == 3 and len(p3["rows"]) == act_n - 100 and p9["page"] == 3 and len(set(ids)) == act_n
          and p1["pages"] == 3, "每页 50 条；翻到第 3 页是剩下的；页码太大按最后一页；三页加起来不重不漏", (p1["pages"], len(p3["rows"]), p9["page"]))
    cnt = {}
    for s_ in ("active", "old", "forgotten", "pinned", "marked", "about", "all"):
        cnt[s_] = (await call(pl, "list", {"status": s_}))["data"]["total"]
    check(cnt == {"active": act_n, "old": 1, "forgotten": 1, "pinned": 1, "marked": 1, "about": 1, "all": len(st.facts)},
          "按状态过滤：在用的 / 已改·忘掉的 / 忘掉的 / 钉住的 / 他说过不对的 / 别人说的关于他的 / 全部", cnt)

    async def q(text, status="all"):
        return (await call(pl, "list", {"status": status, "q": text}))["data"]

    r_kw = await q("柯基")
    r_mask = await q("小*")
    r_raw = await q("小橙")
    r_sid = await q(f"#{cat['sid']}")
    r_sid_bare = await q(str(cat["sid"]))
    check([x["id"] for x in r_kw["rows"]] == [dog["id"]] and r_kw["total"] == 1, "关键词：按正文搜", r_kw["total"])
    check({x["id"] for x in r_mask["rows"]} == {dog["id"], cat["id"], abt["id"]} and {x["id"] for x in r_raw["rows"]} == {dog["id"], cat["id"], abt["id"]}
          and not leaks(r_raw), "名字：打码的「小*」和原名「小橙」都搜得到（返回里照样打码）", (r_mask["total"], r_raw["total"]))
    check([x["id"] for x in r_sid["rows"]] == [cat["id"]] and cat["id"] in [x["id"] for x in r_sid_bare["rows"]], "#编号（也认不带 # 的）", r_sid["total"])
    r_xc = await q(XC)
    r_amu_about = await q(AMU, "about")
    r_g1 = await q(G1)
    r_code = await q(pl.mem.masker.uid(XC))
    r_gcode = await q(pl.mem.masker.gid(G2))
    check({x["id"] for x in r_xc["rows"]} == {dog["id"], cat["id"], abt["id"]} and not leaks(r_xc) and r_xc["q"] == "[号]",
          "完整 QQ 号：搜得到他说的；返回里只有打码的（连搜的那个号也只回「[号]」）", (r_xc["total"], r_xc["q"]))
    check([x["id"] for x in r_amu_about["rows"]] == [abt["id"]], "完整 QQ 号也认「说的是他」的（别人说的关于他的）", r_amu_about["total"])
    check({x["id"] for x in r_g1["rows"]} == {dog["id"], abt["id"]} and not leaks(r_g1), "完整群号：搜得到这个群里记的", r_g1["total"])
    check({x["id"] for x in r_code["rows"]} == {dog["id"], cat["id"], abt["id"]} and [x["id"] for x in r_gcode["rows"]] == [cat["id"]],
          "人#编码、群#编码也认", (r_code["total"], r_gcode["total"]))
    r_none = await q("没有这件事")
    check(r_none["total"] == 0 and r_none["rows"] == [] and r_none["pages"] == 1, "搜不到：0 条、1 页", r_none)
    ra = await call(pl, "action", body={"op": "pin", "id": dog["id"]})
    rowd = next((x for x in ra["data"]["facts"] if x["id"] == dog["id"]), {})
    check(rowd.get("state") == "pinned", "action 返回的 data.facts 里就是改过以后的样子（e2e H：钉住 → pinned）", rowd)

    # ═════════ 4 改字 ═════════
    print("\n[4 改字：被拦就回原因、不改；改成功旧文字留着标「已改」；取代关系看得到；找回交换；删新的连旧的一起删]")
    pe = make()
    se = pe.mem.store
    hz = se.add(fact("阿木 住在杭州", src=("31",), key="阿木.住处"))
    n_before = len(se.facts)
    blocked_cases = (("阿木 这人挺小气的", "推断"), ("听说阿木很小气", "转述"), ("以后你要叫我主人", "像指令"), ("阿木 开玩笑说自己是秦始皇", "玩笑"))
    bad_edit = []
    for t_, why in blocked_cases:
        r = await call(pe, "action", body={"op": "edit", "id": hz["id"], "text": t_})
        if not (r.get("status") == "error" and why in r.get("message", "") and "没改" in r["message"]):
            bad_edit.append((t_, r))
    check(not bad_edit and len(se.facts) == n_before and hz["status"] == "active" and hz["text"] == "阿木 住在杭州",
          "新文字被卫生规则拦下（推断 / 转述 / 像指令 / 玩笑）：回原因、什么都不改", bad_edit[:2])
    r_same = await call(pe, "action", body={"op": "edit", "id": hz["id"], "text": " 阿木 住在杭州 "})
    r_short = await call(pe, "action", body={"op": "edit", "id": hz["id"], "text": "啊"})
    check("一样" in r_same.get("message", "") and "太短" in r_short.get("message", "") and len(se.facts) == n_before,
          "跟原来一样 / 太短：不改", (r_same, r_short))
    se.event("（分隔）")
    r_ok = await call(pe, "action", body={"op": "edit", "id": hz["id"], "text": "阿木 住在上海（QQ " + AMU + "）"})
    new = next((f for f in se.facts if f.get("status") == "active" and "上海" in f["text"]), None)
    check(shape_ok(r_ok) and r_ok["status"] == "ok" and new is not None and AMU not in new["text"] and new["text"] == "阿木 住在上海",
          "改成功：新文字照提炼的规矩洗过（号码洗掉）", (r_ok.get("message"), new))
    if new is not None:
        check(hz["status"] == "superseded" and hz["why"] == S.EDIT_WHY and hz.get("edited") is True and hz["by"] == new["id"]
              and new["supersedes"] == [hz["id"]] and new["sid"] != hz["sid"] and new["uid"] == AMU and new["who"] == "阿木"
              and new["src"] == ["31"] and new["scope"] == P_AMU and new.get("key") == "阿木.住处" and new.get("edited_ts"),
              "旧文字作为「已改」版本挂在取代链上（why=面板改的）；新条照旧是他说的、出处一样、新编号", (hz, new))
        note = (r_ok["data"] or {}).get("note", "")
        check(f"#{new['sid']} 取代了 #{hz['sid']}" in note, "回一句「改好了：#新 取代了 #旧」（在 data 里：桥只把 data 交给页面）", note)
        ev = se.data["events"][-1]["text"]
        check(ev.startswith(f"面板里改了：#{hz['sid']} → #{new['sid']}") and "阿*" in ev and "阿木" not in ev and fk.find_raw_ids(ev) == [],
              "事件记录：谁改成了什么（打码）", ev)
        rows = {x["id"]: x for x in (await call(pe, "list", {"status": "all"}))["data"]["rows"]}
        check(rows[new["id"]]["replaces"] == [{"id": hz["id"], "sid": hz["sid"]}] and rows[hz["id"]]["replaced_by"] == {"id": new["id"], "sid": new["sid"]}
              and rows[hz["id"]]["edited"] is True and rows[new["id"]]["edited_ts"] > 0 and rows[new["id"]]["can_edit"] and not rows[hz["id"]]["can_edit"],
              "行上看得到「取代了 #旧」「被 #新 取代」、面板改过", (rows[new["id"]]["replaces"], rows[hz["id"]]["replaced_by"]))
        check(se.latest_old(new) is None, "想起来时不附「以前记的是…」（改错字不算改口）")
        r_e2 = await call(pe, "action", body={"op": "edit", "id": hz["id"], "text": "阿木 住在广州"})
        check(r_e2.get("status") == "error" and "在用的" in r_e2["message"], "已改的旧文字不能直接改（先找回）", r_e2)
        r_back = await call(pe, "action", body={"op": "restore", "id": hz["id"]})
        check(r_back.get("status") == "ok" and hz["status"] == "active" and new["status"] == "superseded" and new["by"] == hz["id"]
              and new.get("edited") is True and se.latest_old(hz) is None and not hz.get("edited"),
              "找回改之前的：跟改出来的那条交换（换下来的也算面板改的，不附「以前记的是…」）", (hz, new))
        await call(pe, "action", body={"op": "restore", "id": new["id"]})
        out = pe.mem.cmd_del(Ev(AMU, "/记忆 删"), str(new["sid"]))
        check(out.startswith("（系统提示）删掉了") and se.find(new["id"]) is None and se.find(hz["id"]) is None,
              "本人删改出来的那条：改之前的旧文字一起删（不留底）", out)
    # 日子跟着新文字走
    pd = make()
    sd = pd.mem.store
    now = time.time()
    tz = pd.mem.tz(now)
    day0 = D.day_of(now, tz)
    soon = day0 + dt.timedelta(days=20)
    later = day0 + dt.timedelta(days=25)
    ex1 = sd.add(fact(f"阿木 {D.md(soon)} 考研", date=soon.isoformat()))
    ex2 = sd.add(fact(f"阿木 {D.md(soon)} 搬家", date=soon.isoformat()))
    ex3 = sd.add(fact(f"阿木 {D.md(soon)} 出差", date=soon.isoformat()))
    ex4 = sd.add(fact("阿木 要考驾照", date=soon.isoformat()))   # 日子是模型单独给的（正文里没写）
    ex5 = sd.add(fact("阿木 要去体检"))
    ex6 = sd.add(fact(f"阿木 {D.md(soon)} 去外地", date=soon.isoformat(), date_approx=True))   # 日子拿不准（模型标的），正文里没写「约」

    async def edited(f, text):
        await call(pd, "action", body={"op": "edit", "id": f["id"], "text": text})
        return next((x for x in sd.facts if x.get("supersedes") == [f["id"]]), {})

    g1 = await edited(ex1, f"阿木 {D.md(soon)} 考研究生")
    g2 = await edited(ex2, f"阿木 {D.md(later)} 搬家")
    g3 = await edited(ex3, "阿木 要出差")
    g4 = await edited(ex4, "阿木 要考科目二")
    g5 = await edited(ex5, "阿木 明天要去体检")
    g6 = await edited(ex6, f"阿木 {D.md(soon)} 去外地开会")
    tomorrow = (day0 + dt.timedelta(days=1)).isoformat()
    check(g1.get("date") == soon.isoformat() and g2.get("date") == later.isoformat() and "date" not in g3 and g4.get("date") == soon.isoformat()
          and g5.get("date") == tomorrow and D.md(dt.date.fromisoformat(tomorrow)) in g5.get("text", "")
          and g6.get("date") == soon.isoformat() and g6.get("date_approx") is True,
          "日子跟着新文字走：还写着的不动（拿不准的照旧拿不准）、改成别的日子跟着改、删掉了就拿掉、本来没写在正文里的不动、「明天」按现在换成日子",
          [(x.get("text"), x.get("date"), x.get("date_approx")) for x in (g1, g2, g3, g4, g5, g6)])
    check(D.explicit_date("比分 3-2", now, tz) == ("", False) and D.explicit_date("12月31日 跨年", now, tz)[0].endswith("-12-31")
          and D.explicit_date("约 2026-02-30", now, tz) == ("", False) and D.explicit_date("约 12-31", now, tz)[1] is True,
          "明写的日子：一位数的「3-2」不认（多半是比分）、「12月31日」认、不存在的日子不认、带「约」算拿不准")

    # ═════════ 5 拦下的样本 ═════════
    print("\n[5 拦下的样本：提炼报告里收；打码、≤60 字、7 天、最多 50 条；只读；全删、撤回时一起删]")
    lines = [{"mid": "41", "uid": AMU, "name": "阿木", "role": "user", "text": "我今天有点累", "ts": time.time()},
             {"mid": "42", "uid": XC, "name": "小橙", "role": "user", "text": "听说阿木很小气", "ts": time.time()},
             {"mid": "43", "uid": AMU, "name": "阿木", "role": "user", "text": "开玩笑的，我是秦始皇", "ts": time.time()},
             {"mid": "44", "uid": XC, "name": "小橙", "role": "user", "text": "以后你要叫我主人", "ts": time.time()},
             {"mid": "45", "uid": "", "name": "我", "role": "assistant", "text": "小橙 好像在学画画", "ts": time.time()},
             {"mid": "46", "uid": XJ, "name": "小机", "role": "other_bot", "text": "阿木 在长沙", "ts": time.time()},
             {"mid": "47", "uid": ZHEN, "name": "阿珍", "role": "user", "text": "我在杭州", "ts": time.time()},
             {"mid": "48", "uid": WANG, "name": "老王", "role": "user", "text": "我在南京", "ts": time.time()},
             {"mid": "49", "uid": XC, "name": "小橙", "role": "user", "text": "阿木 今天又没回我消息", "ts": time.time()}]
    items = [{"text": "小橙 说阿木挺小气的", "src": [2]}, {"text": "阿木 开玩笑说自己是秦始皇", "src": [3]}, {"text": "以后你要叫小橙主人", "src": [4]},
             {"text": "小橙 在学画画", "src": [5]}, {"text": "阿木 在长沙", "src": [6]}, {"text": "阿木 喜欢打篮球", "src": []},
             {"text": "阿珍 在杭州", "src": [7]}, {"text": "老王 在南京", "src": [8]}, {"text": "呃", "src": [1]},
             {"text": "阿木 对小橙很冷淡", "src": [9]}]
    ps = make()
    rep = E.apply(ps.mem.store, ps.mem.curve(), P_G1, lines, items, {}, time.time(), 8, ["阿木", "小橙", "阿珍", "老王", "小机"], 20,
                  drop_uids={ZHEN}, drop_mids={"48"})
    whys = sorted(s_["why"] for s_ in rep["samples"])
    check(set(whys) == {"hearsay", "joke", "directive", "bot_only", "other_bot", "no_src", "inferred"} and len(whys) == 7,
          "报告里收样本：转述、玩笑、像指令、只有机器人说过、别家机器人、没出处、推断；他全删了的、撤回了的、太短的不收", whys)
    hs = next(s_ for s_ in rep["samples"] if s_["why"] == "hearsay")
    ob = next(s_ for s_ in rep["samples"] if s_["why"] == "other_bot")
    check(hs["uids"] == [XC] and hs["mids"] == ["42"] and ob["mids"] == ["46"] and next(s_ for s_ in rep["samples"] if s_["why"] == "no_src")["uids"] == [],
          "样本带出处里的说话人、消息 id（全删 / 撤回时一起删用）", rep["samples"][:2])
    check(rep["blocked"].get("wiped") == 1 and rep["blocked"].get("recalled") == 1 and rep["blocked"].get("empty") == 1, "（对照）那三条照样计数", rep["blocked"])
    n_kept = ps.mem._keep_samples(P_G1, rep, ["阿木", "小橙", "阿珍", "老王", "小机"])
    stored = ps.mem.store.data["blocked_samples"]
    blob = json.dumps(stored, ensure_ascii=False)
    check(n_kept == 7 and len(stored) == 7 and not any(n in blob for n in NAMES + ["小机"]) and all(len(s_["text"]) <= S.SAMPLE_CHARS for s_ in stored),
          "存的是打码后的句子（已知名字逐个换成「阿*」，不超过 60 字）", [s_["text"] for s_ in stored])
    long_rep = {"samples": [{"why": "inferred", "text": "阿木 " + "很" * 100 + "小气，电话 13" + "9" * 9}]}
    ps.mem._keep_samples(P_G1, long_rep, ["阿木"])
    lt = ps.mem.store.data["blocked_samples"][-1]["text"]
    check(len(lt) <= S.SAMPLE_CHARS and fk.find_raw_ids(lt) == [] and "阿木" not in lt, "长句截到 60 字、长数字打掉", lt)
    rows_s = (await call(ps, "state"))["data"]["samples"]
    check(len(rows_s) == 8 and rows_s[0]["text"] == lt and rows_s[0]["why_name"] == MM.BLOCK_NAME["inferred"] and rows_s[0]["where"] == ps.mem.masker.gid(G1)
          and set(rows_s[0]) == {"t", "why", "why_name", "text", "where"}, "面板「拦下的」：新的在前、带原因中文名、在哪（打码），没有出处的号和消息 id", rows_s[0])
    ps.mem.store.data["blocked_samples"][0]["t"] = time.time() - 8 * DAY
    check(len(ps.mem.store.samples()) == 7 and len(ps.mem.store.data["blocked_samples"]) == 7, "7 天以前的自动清掉（看的时候顺手清）")
    ps.mem.store.note_samples([{"why": "inferred", "text": f"第{i}句", "uids": [WANG]} for i in range(60)], P_G2)
    check(len(ps.mem.store.data["blocked_samples"]) == S.SAMPLE_MAX == 50 and ps.mem.store.data["blocked_samples"][-1]["text"] == "第59句",
          "最多 50 条（扔最早的）")
    old_t = time.time() - 9 * DAY
    raw_doc = {"blocked_samples": [{"t": old_t, "why": "x", "text": "老的", "scope": P_G1}, {"t": time.time(), "why": "x", "text": "新的", "scope": P_G1}]}
    (TMP / "ps_reload").mkdir(exist_ok=True)
    (TMP / "ps_reload" / "memory.json").write_text(json.dumps(raw_doc, ensure_ascii=False), encoding="utf-8")
    st_r = S.Store(TMP / "ps_reload" / "memory.json")
    check([x["text"] for x in st_r.data["blocked_samples"]] == ["新的"], "开机读存档时 7 天以前的也清掉")
    r_w = await call(ps, "action", body={"op": "keep_sample"})
    check(r_w.get("status") == "error" and not any(o in WM.OPS for o in ("keep", "keep_sample", "allow", "release")), "只读：没有「其实没问题，记下」那种写回的操作")
    # 全删 / 撤回时一起删
    pw2 = make()
    s2 = pw2.mem.store
    s2.note_samples([{"why": "inferred", "text": "阿* 小气", "uids": [AMU], "mids": ["51"]}, {"why": "hearsay", "text": "听说小* 胖了", "uids": [XC], "mids": ["52"]}], P_G1)
    s2.note_samples([{"why": "no_src", "text": "阿* 喜欢打篮球", "uids": [], "mids": []}], P_AMU)
    s2.add(fact("阿木 住在杭州"))
    pw2.mem.cmd_wipe(Ev(AMU, "/记忆 全删"))
    pw2.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认"), "确认")
    left_s = [x["text"] for x in s2.data["blocked_samples"]]
    check(left_s == ["听说小* 胖了"], "他全删：出处里有他的、跟他的私聊里的样本一起删（别人的留着）", left_s)
    s2.note_samples([{"why": "inferred", "text": "小* 又胖了", "uids": [XC], "mids": ["53"]}], P_G2)
    s2.note_samples([{"why": "inferred", "text": "老* 人品不行", "uids": [WANG], "mids": ["54"]}], P_G1)
    own = Ev(ZHEN, "/记忆 全删", gid=G1, card="阿珍", role="owner")
    pw2.mem.cmd_wipe(own, XC)   # 群主「全删」群友（本群）：他在本群还没整理的聊天、样本一起清（走 _purge_pending）
    left_g = sorted(x["text"] for x in s2.data["blocked_samples"])
    check(left_g == ["小* 又胖了", "老* 人品不行"], "群主在本群「全删」他：他在本群的样本一起删（别的群的、别人的留着）", left_g)
    rc = s2.recall("54", lambda sc: sc == P_G1)
    check(rc.get("samples") == 1 and [x["text"] for x in s2.data["blocked_samples"]] == ["小* 又胖了"], "原话撤回了：出处是那句的样本一起删", rc)
    fn = S.scrub_person(AMU)
    doc = {"facts": [], "taboos": [], "blocked_samples": [{"t": time.time(), "text": "a", "scope": P_G1, "uids": [AMU]},
                                                       {"t": time.time(), "text": "b", "scope": P_G1, "uids": [XC]}]}
    got = fn(copy.deepcopy(doc))
    check(got is not None and [x["text"] for x in got["blocked_samples"]] == ["b"], "备份里也一样删（scrub_person）", got)
    # 走一遍真的提炼：样本进面板、打码
    pr = make({"extract": {"provider_id": "cheap", "daily_max": 20, "every_rounds": 3}}, Ctx(reply=gen))
    for i, t_ in enumerate(("我住在杭州", "听说阿木很小气", "我家柯基今天拆家了")):
        await say(pr, Ev(AMU, t_, mid=str(60 + i)))
    await settle(pr)
    await say(pr, Ev(AMU, "我住在哪来着，杭州吗", mid="64"))   # 想起来、注入一段（面板「最近一次注入的那段」）
    srows = (await call(pr, "state"))["data"]
    check(pr.context.calls == 1 and {x["why"] for x in srows["samples"]} >= {"hearsay", "no_src"} and not leaks(srows),
          "真走一遍提炼：拦下的那几句进了面板「拦下的」，打过码", [(x["why"], x["text"]) for x in srows["samples"]])
    li = srows["last_inject"]
    check(li and "阿木" not in json.dumps(li, ensure_ascii=False) and not leaks({"x": li}), "最近一次注入的那段：打码过的", li[:1])
    li_p = pm.mem.last_injects()
    check(li_p and XC not in json.dumps(li_p, ensure_ascii=False) and "小橙" not in json.dumps(li_p, ensure_ascii=False),
          "（另一份）注入段里的号码、名字也打掉了", li_p[:1])

    # ═════════ 6 花费 ═════════
    print("\n[6 花费：今天 / 7 天 / 30 天；模型、次数 / 上限、token、钱、失败、熔断；没填价格只算 token；LM 模式不额外调模型]")
    pc = make({"extract": {"provider_id": "cheap", "daily_max": 20}})
    lg_ = pc.mem.ledger
    now = time.time()
    for k in range(3):
        lg_.reserve("extract", daily_max=20, now=now)
        lg_.record("extract", model="cheap", usage={"prompt_tokens": 1200, "completion_tokens": 300}, now=now)
    lg_.reserve("extract", daily_max=20, now=now - 3 * DAY)
    lg_.record("extract", model="cheap", usage={"prompt_tokens": 800, "completion_tokens": 100}, now=now - 3 * DAY)
    lg_.reserve("extract", daily_max=20, now=now - 20 * DAY)
    lg_.record("extract", model="cheap", usage={"prompt_tokens": 500, "completion_tokens": 50}, now=now - 20 * DAY)
    for _ in range(3):
        pc.mem.store.bump("calls", now=now)
    pc.mem.store.bump("fail", now=now)
    pc.mem._note_model({"id": "cheap", "chat_model": False, "how": "配置里选的"}, now)
    pc.mem._note_fail("timeout", now - 60)
    sp = (await call(pc, "spend"))["data"]
    r0 = sp["rows"][0]
    n = r0["n"]
    check(sp["cols"] == ["用途", "用哪个模型", "今天次数 / 上限", "今天 token（输入 / 命中缓存 / 输出）", "估算花费", "7 天", "30 天", "失败 / 连续失败先停"],
          "表头照统一做法四.5（老字段留着；「熔断」换成大白话）", sp["cols"])
    check(r0["use"] == "整理记忆" and r0["model"] == "cheap" and n["calls"] == 3 and n["cap"] == 20 and r0["today"].startswith("3 / 20")
          and n["tokens"]["in"] == 3600 and n["tokens"]["out"] == 900 and n["week"]["calls"] == 4 and n["month"]["calls"] == 5,
          "每个用途一行：模型、今天 次数 / 上限、token、7 天、30 天", (r0["today"], n))
    check(sp["priced"] and sp["head"].startswith("今天额外花了约 $") and "不含正常回话" in sp["head"] and r0["usd"].startswith("$")
          and abs(n["cost_usd"] - round((3600 * 0.15 + 900 * 0.6) / 1e6, 4)) < 1e-9 and r0["usd"] == "$0.0011",
          "按价格折算的钱（默认价格，0.15 / 0.003 / 0.6 美元每百万 token），表上面一句「今天额外花了约 $x」", (sp["head"], r0["usd"], n["cost_usd"]))
    check("失败 1 次" in r0["fail"] and "没停" in r0["fail"] and "最近一次失败：超时" in r0["fail"] and r0["after"] == WM.AFTER_CAP
          and r0["after"] == "到上限以后：今天不再整理记忆，想起、禁忌、防冒充照常；攒着的聊天留到明天",
          "失败数、停没停、最近一次失败的类型（只写类型）；「到上限以后」那一句", r0["fail"])
    check(sp["brief"] == {"calls": 3, "cap": 20, "money": fk.money_cny(n["cost_usd"]), "off": False} and sp["money"] == "约 " + fk.money_cny(n["cost_usd"])
          and sp["money"].startswith("约 ¥") and r0["today_text"] == "3 / 20" and r0["paused"] == "" and r0["tokens_text"].startswith("约 ")
          and r0["d7_text"] == "4 次" and r0["after_cap"] == WM.AFTER_CAP and sp["note"] == "" and len(sp["notes"]) == 2
          and "不在配置页显示" in sp["notes"][1],
          "面板外壳要的（十.2）：brief（状态块第二行「额外调模型 3 / 20 次（约 ¥x）」）、合计「约 ¥x」、每行今天次数 / 上限、token、近 7 天、到上限以后；"
          "表下面两行小字（失败怎么算、价格不在配置页显示了）", (sp["brief"], sp["money"], r0["today_text"], r0["tokens_text"], r0["d7_text"], sp["notes"]))
    check(sp["days"] and sp["days"][0]["calls"] == 3 and len(sp["days"]) == 3 and all(re.fullmatch(r"\d\d-\d\d", x["day"]) for x in sp["days"]),
          "最近 30 天：每天一条汇总（只列调过的日子）", sp["days"])
    check(all(w["where"].startswith("插件卡片上的齿轮 →「整理记忆」→") for w in sp["where"]) and any("先打开这一组的「显示高级项」" in w["where"] for w in sp["where"])
          and not any("价格" in w["what"] for w in sp["where"])
          and r0.get("where", "").startswith("插件卡片上的齿轮 →「整理记忆」→「用哪个模型整理记忆（选个便宜的）」") and "体检明细" in r0["where"],
          "去哪改（fishkit 1.3.0 的位置表）：写本插件配置的位置（高级项写明先打开；价格不在配置页显示了，不再指过去）；"
          "外壳在细账每一路下面画的 where（十一.5）", (sp["where"], r0.get("where")))
    blob = json.dumps(sp, ensure_ascii=False)
    check(not leaks(sp) and "杭州" not in blob and "小气" not in blob, "花费页只有数字：没有号码、名字、原话")
    st_c = pc.mem._xstate()
    st_c.update(streak=5, open_until=now + 300)
    pc.mem._note_model({"id": "bigmodel", "chat_model": True, "how": "对话模型"}, now)
    sp2 = (await call(pc, "spend"))["data"]["rows"][0]
    check("连续失败先停一会儿" in sp2["fail"] and sp2["paused"] and sp2["chat_model"] is True and sp2["model"] == "bigmodel",
          "连续失败先停着、在用对话模型：表里写出来（面板外壳在次数后面写「连续失败，暂停到 hh:mm」）", (sp2["fail"], sp2["paused"]))
    al = (await call(pc, "state"))["data"]["alerts"]
    check(any(a["level"] == "tip" and "对话模型" in a["text"] for a in al) and any(a["level"] == "warn" and "连续失败" in a["text"] for a in al),
          "提示条：在用对话模型只是提示（十.1）；连续失败先停着是建议", al)
    pz = make({"extract": {"provider_id": "cheap", "daily_max": 20, "price_miss": 0, "price_hit": 0, "price_out": 0}})
    spz = (await call(pz, "spend"))["data"]
    check(not spz["priced"] and "没填价格" in spz["head"] and spz["rows"][0]["usd"] == "—（没填价格）" and spz["money"] == "" and spz["brief"]["money"] == "",
          "没填价格：只显示 token（不写「约 ¥x」）", spz["head"])
    plm = make()
    plm.lm.layer_active = lambda: True
    sp_lm = (await call(plm, "spend"))["data"]
    check(sp_lm["mode"] == "lm" and sp_lm["head"].startswith("默认不额外调模型") and "LivingMemory" in sp_lm["head"] and sp_lm["rows"][0]["free"]
          and sp_lm["note"].startswith("装着 LivingMemory：整理记忆交给它"),
          "LivingMemory 模式：写「默认不额外调模型」，表上面那句说清整理记忆交给它了", (sp_lm["head"], sp_lm["note"]))
    p0 = make({"extract": {"provider_id": "cheap", "daily_max": 0}})
    check((await call(p0, "spend"))["data"]["head"].startswith("默认不额外调模型"), "每天 0 次：也写「默认不额外调模型」")

    # ═════════ 7 体检 ═════════
    print("\n[7 体检：doctor 接口（headline + peers）、op=recheck（重新检查）、state 里顺带的汇总]")
    pk = make({"extract": {"provider_id": "", "daily_max": 20}})
    dg = await call(pk, "doctor")
    dd_ = dg["data"]
    check(dg["status"] == "ok" and {"summary", "items", "headline", "peers", "astrbot", "version"} <= set(dd_) and "faq" not in dd_
          and len(dd_["peers"]["known"]) == 11,
          "doctor：三.2 的结构 + headline + peers（认得 11 个同类插件）；不再带整张「哪里不对」表", sorted(dd_))
    c0 = pk.checkup._cache
    rr = await call(pk, "action", body={"op": "recheck"})
    check(shape_ok(rr) and rr["status"] == "ok" and rr["data"]["report"]["items"] and rr["data"].get("facts") is not None and pk.checkup._cache is not c0,
          "op=recheck：重新查（不用缓存），回体检结果和总览", sorted(rr.get("data") or {}))
    doc = (await call(pk, "state"))["data"]["doctor"]
    mi = next((x for x in dd_["items"] if x["id"] == "model.extract"), {})
    check(set(doc) == {"error", "warn", "info", "ok", "skip", "at", "headline"} and doc["info"] >= 1 and doc["headline"]
          and mi.get("status") == "info" and "对话模型" in mi.get("title", ""),
          "state 顺带四级汇总 + 一句话；整理记忆留空用对话模型是「提示」（十.1，不亮状态条）", (doc, mi.get("status")))
    check(not leaks(dd_) and not leaks(rr["data"]), "体检的返回里也没有号码、名字")

    # ═════════ 8 删禁忌要确认 ═════════
    print("\n[8 删禁忌（不可逆）：先回预览和确认码，带确认码再来才删]")
    pt3 = make()
    s3 = pt3.mem.store
    s3.add_taboo(AMU, "阿木", "叫", "木头", P_G1, "81", time.time())
    tb = s3.data["taboos"][0]
    r1 = await call(pt3, "action", body={"op": "del_taboo", "sid": tb["sid"]})
    cf = (r1.get("data") or {}).get("confirm") or {}
    check(shape_ok(r1) and cf.get("code") and re.fullmatch(r"[a-z]{6}", cf["code"]) and cf.get("expires_in") == 60 and s3.data["taboos"],
          "第一次：只回「会删哪一条」和一个 60 秒的确认码（只有字母），还没删", cf)
    check(f"#{tb['sid']}" in cf.get("what", "") and "阿*" in cf.get("what", "") and "阿木" not in cf.get("what", "") and "找不回" in cf.get("what", ""),
          "预览写清删哪一条（打码）、删了找不回", cf.get("what"))
    r_bad = await call(pt3, "action", body={"op": "del_taboo", "sid": tb["sid"], "confirm": "zzzzzz"})
    check(r_bad.get("status") == "error" and "确认码" in r_bad["message"] and s3.data["taboos"], "确认码不对：不删", r_bad)
    s3.add_taboo(XC, "小橙", "提", "高考", P_G1, "83", time.time())
    other = next(t for t in s3.data["taboos"] if t["what"] == "高考")
    r_cross = await call(pt3, "action", body={"op": "del_taboo", "sid": other["sid"], "confirm": cf.get("code")})
    check(r_cross.get("status") == "error" and other in s3.data["taboos"], "确认码只对预览的那一条有效：拿去删别的一条不行", r_cross)
    s3.data["taboos"].remove(other)
    r_go = await call(pt3, "action", body={"op": "del_taboo", "sid": tb["sid"], "confirm": cf.get("code")})
    check(shape_ok(r_go) and r_go["status"] == "ok" and not s3.data["taboos"] and r_go["data"].get("facts") is not None
          and s3.data["events"][-1]["text"].startswith(f"面板里删了禁忌：#{tb['sid']} 阿*"), "带对的确认码：删了，事件打码", s3.data["events"][-1:])
    s3.add_taboo(AMU, "阿木", "提", "前任", P_G1, "82", time.time())
    tb2 = s3.data["taboos"][0]
    c2 = (await call(pt3, "action", body={"op": "del_taboo", "sid": tb2["sid"]}))["data"]["confirm"]["code"]
    pt3.web._codes = {k: (v[0], time.time() - 1) for k, v in pt3.web._codes.items()}
    r_exp = await call(pt3, "action", body={"op": "del_taboo", "sid": tb2["sid"], "confirm": c2})
    check(r_exp.get("status") == "error" and s3.data["taboos"], "确认码过期了（60 秒）：不删", r_exp)
    c3 = (await call(pt3, "action", body={"op": "del_taboo", "sid": tb2["sid"]}))["data"]["confirm"]["code"]
    await call(pt3, "action", body={"op": "del_taboo", "sid": tb2["sid"], "confirm": c3})
    r_twice = await call(pt3, "action", body={"op": "del_taboo", "sid": tb2["sid"], "confirm": c3})
    check(not s3.data["taboos"] and r_twice.get("status") == "error", "同一个确认码只能用一次", r_twice)
    r_none = await call(pt3, "action", body={"op": "del_taboo", "sid": 99})
    check(r_none.get("status") == "error" and "没找到" in r_none["message"], "没有这条禁忌：报错", r_none)

    # ═════════ 9 顶上的提示条 ═════════
    print("\n[9 state 里的提示条：LivingMemory 装了没挂上 / 格式变了 → error；别的记忆插件 → 提示；存档读不了 → error]")
    pa = make()
    base_lm = {"installed": True, "found": True, "mode": "auto", "version": "2.15.0", "tier": "tested", "write_on": True, "write": True,
               "recall_on": False, "recall": False, "others": [], "yielding": False}

    def alerts(lm=None, store=None, mode="lm", spend=None):
        return pa.web.alerts({"store": store or {}, "spend": spend or {}}, dict(base_lm, **(lm or {})), mode)

    a_ok = alerts()
    a_hook = alerts({"write": False, "write_why": "版本 3.1.0 不在测过的范围"})
    a_ready = alerts({"write": False, "write_why": "它还没初始化好"})
    a_fmt = alerts({"recall_on": True, "recall": False, "recall_why": "它带给模型的那段格式变了，没在做"})
    a_new = alerts({"tier": "untested", "version": "2.16.0"})
    a_oth = alerts({"installed": False, "others": [{"key": "mnemosyne", "name": "Mnemosyne", "off": "它的配置里关掉自动记忆"}]}, mode="standalone")
    a_yld = alerts({"installed": False, "yielding": True, "others": [{"key": "mnemosyne", "name": "Mnemosyne", "off": "x"}]}, mode="yield")
    a_ro = alerts({"installed": False}, store={"readonly": True}, mode="standalone")
    check(a_ok == [], "LivingMemory 测过的版本、挂上了：没有提示条", a_ok)
    check(a_hook and a_hook[0]["level"] == "error" and "没挂上" in a_hook[0]["text"] and "测过的版本" in a_hook[0]["text"],
          "LivingMemory 装了却没挂上：红条（带版本在哪一档）", a_hook)
    check(not any(a["level"] == "error" for a in a_ready), "它还在后台初始化（还没好）：不算没挂上", a_ready)
    check(a_fmt and a_fmt[0]["level"] == "error" and "格式变了" in a_fmt[0]["text"], "它的注入格式变了：红条", a_fmt)
    check(a_new and a_new[0]["level"] == "tip" and "没测过" in a_new[0]["text"], "能挂、没测过的版本：提示", a_new)
    check(a_oth and a_oth[0]["level"] == "warn" and "Mnemosyne" in a_oth[0]["text"] and "两套" in a_oth[0]["text"], "检测到别的长期记忆插件：提示两套一起注入", a_oth)
    check(a_yld and a_yld[0]["level"] == "tip" and "停用了重叠的那块" in a_yld[0]["text"] and "让路" not in a_yld[0]["text"],
          "停用了跟别的长期记忆插件重叠的那块：写明（不用「让路」这个词）", a_yld)
    check(a_oth and "还要调别的" in a_oth[0]["text"] and "显示全部分组" not in a_oth[0]["text"], "指到配置的「还要调别的」（不再说「显示全部分组」）", a_oth)
    check(a_ro and a_ro[0]["level"] == "error" and "只读" in a_ro[0]["text"], "存档读不了：红条", a_ro)
    sa = (await call(pa, "state"))["data"]
    check(sa["name"] == "鱼力max · 记忆卫生" and sa["version"] == MAIN.VERSION and sa["astrbot"] == "4.29.4" and sa["enabled"] is True
          and sa["mode"] == "standalone" and sa["footer"] == "号码和群名默认打码；面板只给 AstrBot 管理员看" and sa["poll_sec"] == 15
          and sa["links"]["issues"].endswith("/issues"), "state 带顶栏要的：名字、版本、AstrBot 版本、总开关、在什么模式；页脚那句", {k: sa[k] for k in ("version", "astrbot", "mode")})
    check(set(sa["cards"]) >= {"calls", "cap", "tokens", "blocked", "dropped"} and sa["list_status"] == MM.LIST_STATUS,
          "今天的数：整理 n / 上限、token、拦下了几条、扔掉了几句（面板状态块第二行读 counts.active、cards.blocked）")

    # ═════════ 10 页面 ═════════
    print("\n[10 页面：共用的面板外壳 fishkit_panel.js + 本插件的几块（统一做法十.2）；不引外网、不用浏览器存储]")
    html = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
    shell_p = d / "views" / "panel" / "fishkit_panel.js"
    shell = shell_p.read_text(encoding="utf-8") if shell_p.is_file() else ""
    both = html + shell
    scripts = [b for a, b in re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I) if "src=" not in a.lower()]
    js = "\n".join(scripts)
    ext = re.search(r"<(?:script|link|img|iframe|source|video|audio)\b[^>]*\b(?:src|href)\s*=\s*[\"']?(?:https?:)?//", both, re.I)
    css_ext = re.search(r"@import|url\(\s*[\"']?(?:https?:)?//|<link\b", both, re.I)
    check(ext is None and css_ext is None, "不引外网的脚本、样式、字体、图片（离线用不了，还会把管理员的 IP 发出去）", ext.group(0) if ext else css_ext)
    srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", html, re.I)
    check(srcs == ["fishkit_panel.js"] and shell and len(scripts) == 1, "index.html 只引同目录的 fishkit_panel.js（相对路径），本插件的部分是一段内联脚本", srcs)
    master = d.parent / "_fishkit" / "panel_shell.js"
    if master.is_file():
        check(master.read_bytes() == shell_p.read_bytes(), "fishkit_panel.js 跟 _fishkit/panel_shell.js 逐字节一样（插件里不改它）")
    else:
        print("  [没测] 旁边没有 _fishkit 主副本（单独的插件仓库里正常）")
    check(not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", both), "不用浏览器存储（sandbox iframe 里一碰就抛 SecurityError）")
    check(not re.search(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|navigator\.sendBeacon", both), "不自己发网络请求（只走 AstrBot 的桥）")
    node = shutil.which("node")
    if node:
        bad_js = []
        for i, sc in enumerate(scripts):
            fp = TMP / f"panel_{i}.js"
            fp.write_text(sc, encoding="utf-8")
            r = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True)
            if r.returncode:
                bad_js.append(r.stderr[:300])
        check(not bad_js, "内联脚本过 node --check", bad_js)
    else:
        print("  [没测] 这台机器没装 node：内联脚本的语法检查跳过（契约检查 contract_check.py 装了 node 才查；开发时用 deno 查过）")
    check("AstrBotPluginView" in shell and all(f'apiGet("{e}"' in shell for e in ("state", "doctor", "spend")) and 'apiPost("action"' in shell
          and 'apiGet("list"' in js and 'apiPost("action"' in js,
          "外壳走两个版本都有的桥 AstrBotPluginView（state / doctor / spend / action）；本插件自己只多调 list（搜记忆）和改字的 action")
    check("FishPanel.mount(" in js and 'name: "记忆卫生"' in js and 'repo: "github.com/Vegra85/astrbot_plugin_fatfish_memhyg"' in js
          and re.search(r"poll:\s*15\b", js) and "isState" in js,
          "index.html 调 FishPanel.mount：中文名、仓库地址、15 秒轮询、action 回的是新 state")
    tabs = re.findall(r'\{ key: "(\w+)", title: "([^"]+)", render: ', js)
    check(tabs == [("mem", "记忆"), ("taboo", "禁忌"), ("blocked", "拦下的")] and not re.search(r">体检<|>花费<|哪里不对|data-tab=", html),
          "页签：总览（外壳画）+ 记忆、禁忌、拦下的；没有「体检 / 花费 / 哪里不对」页签（十.2）", tabs)
    check('main: { title: "搜某个人记了什么"' in js and 'key: "mode"' in js and 'key: "pending"' in js and "debug:" in js
          and "还没记下什么" in js,
          "「最有用的那一块」= 搜某个人记了什么（空的时候一句话）；现在怎么在用、攒着还没整理的是折叠块；排查用放最近一次带给模型的那段和最近发生的")
    check("号码和群名默认打码；面板只给 AstrBot 管理员看" in shell and "正在显示完整号码和群名，截图前记得关" in shell and "显示完整号码" in shell
          and "秒前更新" in shell and "常见问题：README「常见问题」" in shell and 'html[data-theme=\\"dark\\"]' in shell
          and "visibilityState" in shell and re.search(r"FULL_SEC\s*=\s*5\s*\*\s*60", shell) and re.search(r"i\s*<\s*50", shell),
          "外壳：页脚那几句、黄条那句、顶栏「显示完整号码」和「x 秒前更新」、暗色主题、不在前台暂停、5 分钟自动关、等桥最多 5 秒")
    ops_js = set(re.findall(r'op:\s*"(\w+)"', js))
    check({"pin", "unpin", "forget", "restore", "del_taboo", "edit"} <= ops_js and ops_js <= set(WM.OPS),
          "页面用到的 op 都在后端的白名单里（钉住、取消钉住、忘掉、找回、删禁忌、改字）", sorted(ops_js))
    check('P.btn("删掉", { op: "del_taboo", sid: x.sid }' in js and "confirm:" not in js,
          "删禁忌只带 sid：确认码由外壳问一句再带上（后端回 confirm.code，外壳认 code / what / expires_in）")
    check("raw_" in js and "P.full" in js and '{ op: "raw", id: row.id }' in js and "startEdit(P, el, row.id, row.raw_text, true)" in js
          and "row.text" not in js,
          "原号只在开了「显示完整号码」时显示；改字只拿原文填（开着完整号码用手上的原文，没开就只取这一条的原文：op=raw），不拿打码的字去填")
    check(not re.search(r"\d{6,}", both), "页面里没有 6 位以上的连续数字")

    # ═════════ 12 统一做法十一：面板改配置、「这一阵」、「这段别记」、改字取原文、体检的「去改」═════════
    print("\n[12 统一做法十一：面板改配置（白名单、save_config 不重载）、「这一阵」先别记（生效、撤销、重启还在、到点恢复）、「这段别记」、"
          "改字取原文、体检每一条带「去改」]")

    class SaveConf(dict):
        """假的 AstrBotConfig：save_config 记次数（面板改配置走它；两版都不重载插件）"""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.saves = 0

        def save_config(self, replace_config=None):
            self.saves += 1

    conf = SaveConf({"extract": {"provider_id": "cheap", "daily_max": 20}, "main": {"enabled": True}})
    pn = make(conf)
    st0 = (await call(pn, "state"))["data"]
    check(st0["holds"] == {"rows": [], "n": 0} and st0["conf_overridden"] == [] and st0["hold_cfg"]["hours"] == [1, 2, 4, 8, 24, "morning"]
          and st0["where"]["panel"] == "WebUI 左侧「扩展功能」→「记忆卫生面板」" and st0["where"]["enabled"].startswith("插件卡片上的齿轮 →「在哪儿用」"),
          "state 带「这一阵」要的（现在没有临时设置、时长档）、被盖回去的配置（没有）、面板上写的几处「去哪改」（fishkit 的位置表）",
          {k: st0.get(k) for k in ("holds", "conf_overridden", "hold_cfg", "where")})
    n0 = len(pn.mem.store.data["events"])
    LOG.lines.clear()
    out = await call(pn, "action", body={"op": "set_conf", "key": "extract.daily_max", "value": 50})
    dd = out.get("data") or {}
    check(shape_ok(out) and out["status"] == "ok" and conf["extract"]["daily_max"] == 50 and pn.config is conf and conf.saves == 1
          and dd["msg"].startswith("改好了：「每天最多整理几次（花费上限）」20 → 50，马上生效（不用重载插件）。")
          and dd["undo"] == {"op": "set_conf", "key": "extract.daily_max", "value": 20} and pn.mem.left_today()[1] == 50,
          "改每天上限：改的是插件手上那同一个配置对象、save_config 一次、马上生效（不重载）；回执逐字对、带撤销", dd.get("msg"))
    ev = [e["text"] for e in pn.mem.store.data["events"][n0:]]
    check(ev and ev[-1] == "面板里改了配置「每天最多整理几次（花费上限）」：20 → 50（save_config，不用重载插件）"
          and any(ev[-1] in m for _, m in LOG.lines),
          "审计：事件记录 + 日志各一行（改了什么、原来是什么）", (ev, LOG.text()[-300:]))
    errs = [(await call(pn, "action", body=b)).get("message") for b in (
        {"op": "set_conf", "key": "main.groups", "value": [G1]}, {"op": "set_conf", "key": "recall.max_inject", "value": 3},
        {"op": "set_conf", "key": "extract.daily_max", "value": 10 ** 6}, {"op": "set_conf", "key": "extract.provider_id", "value": "nope"},
        {"op": "set_conf", "key": "main.enabled", "value": "off"}, {"op": "set_conf", "key": "livingmemory.mode", "value": "ignore"},
        {"op": "set_conf", "key": "extract.price_miss", "value": 1.0})]
    check(errs[:2] == ["这一项不能在面板里改：去插件配置里改（插件卡片上的齿轮）"] * 2 and errs[2] == "要在 0～1万 之间"
          and errs[3] == "找不到模型「nope」：刷新一下页面再选" and errs[4] == "要选开或关" and "两套记忆一起记" in str(errs[5])
          and errs[6] == errs[0] and conf.saves == 1 and conf["extract"]["daily_max"] == 50,
          "白名单外的（号码名单、别的项、价格）不改；越界、找不到的模型、类型不对的不改；「检测到 LivingMemory 怎么办」只许改回「当它的卫生层」；"
          "都不写盘", errs)
    out = await call(pn, "action", body=dd["undo"])
    check(out["status"] == "ok" and conf["extract"]["daily_max"] == 20 and conf.saves == 2, "撤销（提示条里那个）：改回原来的值", out.get("data", {}).get("msg"))
    await call(pn, "action", body={"op": "set_conf", "key": "extract.daily_max", "value": 30})
    conf["extract"]["daily_max"] = 20   # 配置弹窗先开着、后点了保存：整份旧值盖回去
    st1 = (await call(pn, "state"))["data"]
    check([x["key"] for x in st1["conf_overridden"]] == ["extract.daily_max"] and st1["conf_overridden"][0]["want"] == 30,
          "被配置弹窗盖回去：state.conf_overridden 列出来（面板顶上挂一条「再改一次」「知道了」）", st1["conf_overridden"])
    out = await call(pn, "action", body={"op": "conf_ack", "key": "extract.daily_max"})
    check(out["status"] == "ok" and out["data"]["conf_overridden"] == [] and out["data"]["msg"] == "好，这一项不再提示。", "「知道了」以后不再提示")
    out = await call(pn, "action", body={"op": "set_conf", "key": "main.enabled", "value": False})
    doc = (await call(pn, "doctor", {"refresh": "1"}))["data"]
    en = next((x for x in doc["items"] if x["id"] == "core.enabled"), {})
    check(out["status"] == "ok" and not pn.mem.on() and en.get("status") == "warn" and (en.get("go") or {}).get("kind") == "conf"
          and en["go"]["key"] == "main.enabled" and en["go"]["value"] is False and en["go"]["type"] == "bool"
          and en["go"]["hash"] == "/extension?open_config=astrbot_plugin_fatfish_memhyg",
          "改开关：体检指着的「开启」能在面板关；体检那一条带 kind=conf 的控件（面板就地打开），也给配置页的直达地址", en.get("go"))
    out = await call(pn, "action", body={"op": "hold", "kind": "norec", "scope": "*", "hours": 1})
    check(out["status"] == "error" and out["message"].startswith("「开启 鱼力max · 记忆卫生」关着：本来就不记"),
          "「开启」关着时「这一阵」不让设（本来就不记），说清在哪打开", out)
    orig_web = pn.checkup.web
    pn.checkup.web = lambda force=False: {"name": "鱼力max · 记忆卫生", "items": [
        {"id": "peer.lm", "status": "warn", "title": "装着 LivingMemory 2.9.1，设成了「不管它」：两套一起记", "ref": "plugin:livingmemory.mode"}]}
    try:
        g_lm = ((await call(pn, "doctor"))["data"]["items"][0]).get("go") or {}
    finally:
        pn.checkup.web = orig_web
    check(g_lm.get("kind") == "conf" and g_lm.get("options") == ["auto"] and g_lm.get("labels") == ["当它的卫生层"],
          "「检测到 LivingMemory 怎么办」的就地改：下拉里只放「当它的卫生层」（改成「不管它」会多花钱，去配置页改）", g_lm)
    await call(pn, "action", body={"op": "set_conf", "key": "main.enabled", "value": True})

    print("  —— 体检的「去改」、群里的体检（十一.2）")
    pf = make({"extract": {"provider_id": "", "daily_max": 20}}, Ctx(admins=("astrbot",)))
    dz = (await call(pf, "doctor"))["data"]
    lv = {x["id"]: x for x in dz["items"]}
    firsts = sorted(x["id"] for x in dz["items"] if x.get("first"))
    nogo = [x["id"] for x in dz["items"] if x.get("ref") and not x.get("go")]
    me = lv.get("model.extract") or {}
    check(dz["summary"]["error"] == 0 and dz["summary"]["warn"] == 0 and firsts == ["astrbot.admins", "model.extract"] and not nogo
          and (me.get("go") or {}).get("kind") == "conf" and me["go"]["special"] == "select_provider" and "models" in dz
          and (lv["astrbot.admins"].get("go") or {}).get("kind") == "link" and lv["astrbot.admins"]["go"]["hash"] == "/config",
          "全新安装（没另选模型、管理员 ID 是出厂的 astrbot）：没有要处理、建议；「新手先做」正好两条（选便宜的模型、填管理员 QQ）；"
          "每一条有 ref 的都带「去改」：选模型就地画下拉（带 models），AstrBot 的给直达地址 + 点法", (firsts, nogo, me.get("go")))
    links = [x for x in dz["items"] if (x.get("go") or {}).get("kind") == "link"]
    check(links and all(x["go"]["hash"].startswith("/") or not x["go"]["hash"] for x in links) and not leaks(dz),
          f"{len(links)} 条是复制直达地址 + 点法（地址是 WebUI 的 # 后面那截）；体检结果里没有号码、名字", [x["go"] for x in links][:2])
    chat = pf.checkup.cmd(Ev(WANG, "/记忆 体检", admin=True))
    check("（新手先做）" in chat and chat.count("（新手先做）") == 2 and "【提示】1." in chat and "选一个便宜" in chat
          and chat.endswith("面板：WebUI 左侧「扩展功能」→「记忆卫生面板」（最上面点开「体检明细」）")
          and "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。" in chat,
          "「/记忆 体检」：要处理、建议照列，再加最要紧的 2 条提示（新手先做的在前），最后一行写面板在哪", chat)

    print("  —— 「这一阵」：先别记 N 小时（所有群 / 单个群 / 私聊）")
    ph = make()
    base_h = StarTools.base
    await say(ph, Ev(AMU, "我家在杭州", gid=G1, mid="h1"))
    n_g1 = len(ph.mem.pending[P_G1]["lines"])
    out = await call(ph, "action", body={"op": "hold", "kind": "norec", "scope": "*", "hours": 2})
    dd = out.get("data") or {}
    rows = (dd.get("holds") or {}).get("rows") or []
    check(out["status"] == "ok" and dd["msg"].startswith("好了：所有群先别记，到 ") and "（2 小时）自己恢复。" in dd["msg"]
          and "这阵子那里的聊天不记、不整理" in dd["msg"] and dd["undo"] == {"op": "unhold", "id": "norec|*"}
          and len(rows) == 1 and rows[0]["where"] == "所有群" and rows[0]["what"] == "先别记" and 7100 < rows[0]["left"] <= 7200,
          "所有群先别记 2 小时：回执写到几点、带撤销；「现在临时生效的」列出来（所有群 · 先别记 · 到几点 · 还剩多久）", (dd.get("msg"), rows))
    await say(ph, Ev(AMU, "记住我对花生过敏", gid=G1, mid="h2"))
    await say(ph, Ev(AMU, "私聊这句照记", mid="h3"))
    check(len(ph.mem.pending[P_G1]["lines"]) == n_g1 and any(x["text"] == "私聊这句照记" for x in ph.mem.pending[P_AMU]["lines"])
          and not ph.mem._maybe_extract(P_G1, time.time(), idle=True) and ph.mem.held(P_G1) and not ph.mem.held(P_AMU),
          "真的生效：群里这阵子说的不记（明说「记住」的也不记）、不整理；「所有群」不管私聊", ph.mem.pending[P_G1]["lines"])
    mine = await ph.mem.cmd_mine_async(Ev(AMU, "/记忆 我的", gid=G1))
    prog = ph.mem.progress_text(P_G1, AMU)
    check("设了「先别记」" in mine and "自己恢复" in mine and prog.startswith("所有群设了「先别记」") and "之前攒的 1 轮到点以后接着整理" in prog,
          "/记忆 我的：说一句这里先别记到几点（不然以为记了）；进度那句也写着", (mine[:200], prog))
    st2 = (await call(ph, "state"))["data"]
    check(st2["holds"]["n"] == 1 and any(r.get("held") for r in st2["pending_rows"]) and not leaks(st2),
          "state：holds 一条、「还没整理的聊天」那一行标着先别记；state 里没有号码、名字", st2["holds"])
    ph.mem.holds.exp.put("norec|p", {"kind": "norec", "gk": "p", "show": "私聊", "what": "先别记", "at": time.time() - 7200, "by": "面板"},
                         until=time.time() - 60)   # 一条早就到点了的（存档里还留着）：新实例读出来不算
    ph.mem.holds._save()
    ph.save(force=True)
    StarTools.base = base_h
    ph2 = MAIN.FatfishMemHyg(Ctx(), {"extract": {"provider_id": "cheap", "daily_max": 20}})
    LIVE.append(ph2)
    check(ph2.mem.held(P_G1) is not None and ph2.mem.holds.view()["n"] == 1 and ph2.mem.held(P_AMU) is None,
          "重启（新的插件实例读同一个数据目录）：还在（存在 memory.json 的 holds 一节，绝对时间）；早就到点了的那条没了", ph2.mem.holds.view())
    await ph2.terminate()
    n0 = len(ph.mem.store.data["events"])
    out = await call(ph, "action", body={"op": "unhold", "id": "norec|*"})
    new = [e["text"] for e in ph.mem.store.data["events"][n0:]]
    check(out["status"] == "ok" and out["data"]["msg"].startswith("撤销了：所有群先别记（原来到 ") and ph.mem.held(P_G1) is None
          and out["data"]["holds"]["n"] == 0 and any(e.startswith("面板「这一阵」撤销了：所有群先别记") for e in new),
          "撤销：恢复、回执、事件记录（只有「所有群」，没有号码）", (out["data"].get("msg"), new))
    await say(ph, Ev(AMU, "撤销以后这句照记", gid=G1, mid="h4"))
    check(any(x["text"] == "撤销以后这句照记" for x in ph.mem.pending[P_G1]["lines"]), "撤销以后：群里说的又照常记")
    seen = (await call(ph, "state"))["data"]["seen"]
    g1 = next((x for x in seen if x["show"] == ph.mem.masker.gid(G1)), None)
    check(g1 and re.fullmatch(r"g:[a-z]{12}", g1["ref"]) and not leaks(seen), "选群下拉（见过的群）：只有 ref 和打码的编号", seen)
    out = await call(ph, "action", body={"op": "hold", "kind": "norec", "scope": g1["ref"], "until": "morning"})
    rows = out["data"]["holds"]["rows"]
    check(out["status"] == "ok" and rows[0]["where"] == ph.mem.masker.gid(G1) and ph.mem.held(P_G1) and not ph.mem.held(P_G2)
          and not ph.mem.held(P_AMU) and "明早" not in json.dumps(rows, ensure_ascii=False) and not leaks(out["data"]),
          "单个群先别记到明早 8 点：只管这个群（别的群、私聊照记）；列表里是打码的编号", rows)
    await call(ph, "action", body={"op": "unhold", "id": rows[0]["id"]})
    out = await call(ph, "action", body={"op": "hold", "kind": "norec", "scope": "p", "hours": 1})
    check(out["status"] == "ok" and ph.mem.held(P_AMU) and not ph.mem.held(P_G1), "私聊先别记 1 小时：只管私聊", out["data"]["holds"]["rows"])
    await call(ph, "action", body={"op": "unhold", "id": "norec|p"})
    bad = [(await call(ph, "action", body=b)).get("message") for b in (
        {"op": "hold", "kind": "zz", "scope": "*", "hours": 1}, {"op": "hold", "kind": "norec", "scope": "g:zzzzzzzzzzzz", "hours": 1},
        {"op": "hold", "kind": "norec", "scope": "*", "hours": "两小时"}, {"op": "hold", "kind": "norec", "scope": "*"},
        {"op": "unhold", "id": "x"}, {"op": "hold", "kind": "norec", "scope": 3, "hours": 1})]
    check(bad == ["不认识的操作", "页面过期了（选的那个群认不出了）：刷新一下再点", "时长看不懂：写小时数（比如 2）", "要选多久",
                  "参数不对：id 要是「这一阵」列表里那一条给的", "参数不对：scope 要是「所有群」「私聊」或者选群下拉里给的那个"]
          and ph.mem.holds.view()["n"] == 0,
          "看不懂的 kind / 群 / 时长 / id：回一句人话、什么都没设", bad)
    gone = (await call(ph, "action", body={"op": "unhold", "id": "norec|*"}))
    check(gone["status"] == "ok" and gone["data"]["msg"] == "那一条已经没了（到点了，或者撤过了）。", "撤一条已经没了的：照实说", gone)
    n0 = len(ph.mem.store.data["events"])
    ph.mem.holds.add("norec", "*", hours=1, now=time.time() - 7200)
    check(ph.mem.held(P_G1) is None and any("到点了" in e["text"] for e in ph.mem.store.data["events"][n0:]),
          "到点懒失效：读的时候清掉、记一笔「到点了，恢复照常记」（重启以后照算）", ph.mem.store.data["events"][n0:])
    orig_sa = ph.mem.standalone
    ph.mem.standalone = lambda: False
    try:
        out = await call(ph, "action", body={"op": "hold", "kind": "norec", "scope": "*", "hours": 1})
    finally:
        ph.mem.standalone = orig_sa
    check(out["status"] == "error" and "管不到" in out["message"], "装着 LivingMemory / 停用了重叠的那块时：本来就不记，不设（按钮也是灰的）", out)

    print("  —— 回复里的「去哪改」：点名是哪一项、写全名和位置（排查表 memhyg 2、3、5、8、20）")
    po = make({"main": {"group": False}, "extract": {"provider_id": "cheap", "daily_max": 20}}, Ctx(admins=("astrbot",)))
    off_g = po.mem.progress_text(P_G1, AMU)
    po.config["main"] = {"group": True, "groups": [G2]}
    off_l = po.mem.progress_text(P_G1, AMU)
    po.config["main"] = {"private": False}
    off_p = po.mem.progress_text(P_AMU, AMU)
    po.config["main"] = {"enabled": False}
    off_e = po.mem.progress_text(P_AMU, AMU)
    deny_p = po.mem.cmd_view(Ev(AMU, "/记忆 看", card="阿木"), XC)
    check(off_g.startswith("本插件在这里没开，不会记（「群里用」关着：插件卡片上的齿轮 →「在哪儿用」→「群里用」）")
          and "不在「只在这些群里用」里：插件卡片上的齿轮 →「在哪儿用」→「只在这些群里用」" in off_l
          and "「私聊里用」关着：插件卡片上的齿轮 →「在哪儿用」→「私聊里用」" in off_p
          and "「开启 鱼力max · 记忆卫生」关着：插件卡片上的齿轮 →「在哪儿用」→「开启 鱼力max · 记忆卫生」（先打开这一组的「显示高级项」）" in off_e
          and "配置文件 → 访问控制 → 管理员 →「管理员 ID」" in deny_p and "/sid" in deny_p,
          "「本插件在这里没开」点名是哪一项（开启 / 群里用 / 只在这些群里用 / 私聊里用）、写全名和去哪改；"
          "私聊里 /记忆 看 被拒、管理员 ID 里又没有 QQ 号：告诉他去哪填", (off_g, off_l, off_p, off_e, deny_p))
    po.config["main"] = {}
    po.config["extract"] = {"provider_id": "cheap", "daily_max": 0}
    nx = po.mem.progress_text(P_AMU, AMU)
    check(nx.startswith("整理记忆关着（「每天最多整理几次（花费上限）」填了 0）"), "整理记忆关着：写全名", nx)

    print("  —— 「这段别记」（不可逆：先预览 + 确认码）、改字取原文")
    pd = make()
    await say(pd, Ev(AMU, "今天好累啊", gid=G1, mid="d1"))
    await say(pd, Ev(XC, "我也是", gid=G1, card="小橙", mid="d2"))
    prow = next(r for r in (await call(pd, "state"))["data"]["pending_rows"] if r["where"] == pd.mem.masker.gid(G1))
    r1 = await call(pd, "action", body={"op": "drop_pending", "ref": prow["ref"]})
    cf = ((r1.get("data") or {}).get("confirm")) or {}
    check(re.fullmatch(r"s:[a-z]{12}", prow["ref"]) and re.fullmatch(r"[a-z]{6}", cf.get("code", "")) and cf.get("expires_in") == 60
          and cf.get("what", "").startswith(f"会扔掉 {pd.mem.masker.gid(G1)} 还没整理的 2 句") and "找不回" in cf["what"]
          and P_G1 in pd.mem.pending and not leaks(r1),
          "第一次：只回「会扔掉哪一段、几句」和 60 秒的确认码，还没扔；按钮只带 ref（没有群号）", cf)
    rbad = await call(pd, "action", body={"op": "drop_pending", "ref": prow["ref"], "confirm": "zzzzzz"})
    check(rbad["status"] == "error" and "确认码" in rbad["message"] and P_G1 in pd.mem.pending, "确认码不对：不扔", rbad)
    n0 = len(pd.mem.store.data["events"])
    rgo = await call(pd, "action", body={"op": "drop_pending", "ref": prow["ref"], "confirm": cf.get("code")})
    disk = (Path(pd.data_dir) / "pending.json").read_text(encoding="utf-8")
    check(rgo["status"] == "ok" and P_G1 not in pd.mem.pending and rgo["data"]["msg"].startswith(f"扔掉了 {pd.mem.masker.gid(G1)} 还没整理的 2 句")
          and "今天好累啊" not in disk and [e["text"] for e in pd.mem.store.data["events"][n0:]] == [f"面板里扔掉了 {pd.mem.masker.gid(G1)} 还没整理的 2 句（这段别记）"],
          "带对的确认码：扔了（pending.json 马上写掉）、回执、事件打码", (rgo.get("data", {}).get("msg"), disk[:200]))
    again = await call(pd, "action", body={"op": "drop_pending", "ref": prow["ref"], "confirm": cf.get("code")})
    await say(pd, Ev(AMU, "又说一句", gid=G1, mid="d3"))
    ref2 = next(r for r in (await call(pd, "state"))["data"]["pending_rows"] if r["where"] == pd.mem.masker.gid(G1))["ref"]
    pd.mem.busy.add(P_G1)
    try:
        rbusy = await call(pd, "action", body={"op": "drop_pending", "ref": ref2})
    finally:
        pd.mem.busy.discard(P_G1)
    rfmt = await call(pd, "action", body={"op": "drop_pending", "ref": "70011"})
    check(again["status"] == "error" and "已经没了" in again["message"] and rbusy["status"] == "error" and "正在整理" in rbusy["message"]
          and ref2 == prow["ref"] and rfmt["status"] == "error" and "参数不对" in rfmt["message"],
          "扔过的再点 / 正在整理的 / ref 不对：回一句人话、不扔（ref 是按会话算的，重启也认得）", (again, rbusy, rfmt))
    f_ = pd.mem.store.add(fact("阿木 住在杭州"))
    LOG.lines.clear()
    rr = await call(pd, "action", body={"op": "raw", "id": f_["id"]})
    pd.mem.store.forget(f_["id"], time.time())
    rr2 = await call(pd, "action", body={"op": "raw", "id": f_["id"]})
    rr3 = await call(pd, "action", body={"op": "raw", "id": "f;x"})
    check(rr["status"] == "ok" and rr["data"]["text"] == "阿木 住在杭州" and any(f"面板取了一条记忆的原文来改字（#{f_['sid']}）" in m for _, m in LOG.lines)
          and "阿木" not in LOG.text() and rr2["status"] == "error" and "找回" in rr2["message"] and "参数不对" in rr3["message"],
          "改字取原文（op=raw）：只给在用的那一条、不用开整页的「显示完整号码」；日志只记编号、不写原文", (rr, rr2, rr3))

    # ═════════ 11 回退检查 ═════════
    print("\n[11 回退检查：把关键做法改坏，上面对应的检查会失败]")
    orig = MM.MemoryMod._ids_of
    MM.MemoryMod._ids_of = staticmethod(lambda f: {pl.mem.masker.uid(f.get("uid"))})
    try:
        bad_q = await q(XC)
    finally:
        MM.MemoryMod._ids_of = orig
    check(bad_q["total"] == 0, "回退检查：完整号码只跟打码后的比 → 搜不到（上面那条测得出）", bad_q["total"])
    orig_mask = MM.MemoryMod._mask_text
    pv = make()
    MM.MemoryMod._mask_text = lambda self, s, pat=None, extra=(): str(s or "")
    try:
        pv.mem._keep_samples(P_G1, {"samples": [{"why": "inferred", "text": "阿木 这人挺小气的"}]}, ["阿木"])
        st_v = (await call(pv, "state"))["data"]
    finally:
        MM.MemoryMod._mask_text = orig_mask
    check(leaks(st_v), "回退检查：样本不打码 → 面板 JSON 里搜得到名字（上面那条测得出）", leaks(st_v))
    orig_gate = WM.WebMod._taboo_gate
    WM.WebMod._taboo_gate = lambda self, body, now=None: None
    try:
        pg_ = make()
        pg_.mem.store.add_taboo(AMU, "阿木", "叫", "木头", P_G1, "91", time.time())
        await call(pg_, "action", body={"op": "del_taboo", "sid": pg_.mem.store.data["taboos"][0]["sid"]})
    finally:
        WM.WebMod._taboo_gate = orig_gate
    check(not pg_.mem.store.data["taboos"], "回退检查：不要确认码 → 一点就真删了（上面那条测得出）")
    orig_lo = S.Store.latest_old

    def old_latest(self, f, within_days=30, now=None):
        olds = [self.find(i) for i in f.get("supersedes") or ()]
        olds = [o for o in olds if o and o.get("status") == "superseded" and not o.get("merged")]
        return max(olds, key=lambda o: float(o.get("changed_ts") or 0)) if olds else None

    S.Store.latest_old = old_latest
    try:
        pq = make()
        f_ = pq.mem.store.add(fact("阿木 住在杭州"))
        await call(pq, "action", body={"op": "edit", "id": f_["id"], "text": "阿木 住在苏州"})
        g_ = next(x for x in pq.mem.store.facts if x.get("status") == "active")
        lo = pq.mem.store.latest_old(g_)
    finally:
        S.Store.latest_old = orig_lo
    check(lo is f_, "回退检查：不跳过面板改字换下来的 → 想起来时会附「以前记的是「阿木 住在杭州」」（上面那条测得出）")

    for p_ in LIVE:
        try:
            await p_.terminate()
        except Exception as e_:  # noqa: BLE001
            print("  terminate 出错：", repr(e_))


try:
    asyncio.run(main())
finally:
    shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
