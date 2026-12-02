#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隐私打码、指人、群管权限的单测（不用装 AstrBot：跟 test_modules 一样用假的 astrbot 包顶上，几秒钟）：
python tests/test_privacy.py [插件目录 默认上一层]

1 日志、事件记录、指令回复里没有 5 位以上的连续数字（私聊、群聊、提炼、删、全删、防冒充、禁忌各走一遍）；日志、事件里也没有名字原文
2 面板 JSON：测试号码、群号、名字原文都搜不到（阿木 → 阿*）；只有 full=1 那次带原号和原名，并记一条不带号码的日志；
  reveal 用 ref 取回原号；面板删禁忌，事件记录里写清删了什么
3 指人：@、引用、人#编码、手打号码认到的是同一个人；人#编码撞车时让他改用 @；指了两个人、只 @ 了机器人都说清楚
4 群管权限（带回退检查：把权限判断去掉，这几条会失败）：群主 / 群管理员能看本群的、把本群别人的「忘掉」（软删，面板能找回），
  碰不到私聊和别的群；名片叫「群主」、昵称叫「管理员」的普通群友，原始事件没有 post_type 的，开关关掉以后，都不行；AstrBot 管理员照旧真删
5 没开的群（main.groups 里没有它）不记群主和受保护的人用过的名片
6 /记忆 我的：空的时候说清攒了几句、还差几轮 / 几分钟、今天还能整理几次（仍含「没记你什么」）；LM 模式说清是它在记；超过 15 条才分页
7 扫描：插件目录里没有 6 位以上的连续数字（fishkit.py、tests/test_fishkit.py 不扫；README「反馈」一节放行作者公开的群号）
号码都是编的 5 位数，名字都是编的。"""

import asyncio
import enum
import importlib
import inspect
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


# ───────── 假的 astrbot（跟 test_modules 一样，只有这一层用到的几样）─────────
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

    def text(self):
        return "\n".join(m for _, m in self.lines)


class TextPart:
    def __init__(self, text=""):
        self.text, self._no_save = text, False

    def mark_as_temp(self):
        self._no_save = True
        return self


LOG = Log()
for name in ("astrbot", "astrbot.api", "astrbot.core", "astrbot.core.agent", "astrbot.core.agent.message"):
    m = types.ModuleType(name)
    m.__path__ = []
    sys.modules[name] = m
sys.modules["astrbot.api"].logger = LOG
sys.modules["astrbot.core.agent.message"].TextPart = TextPart
pkg = types.ModuleType("memhyg_plugin")
pkg.__path__ = [str(d)]
sys.modules["memhyg_plugin"] = pkg
MM = importlib.import_module("memhyg_plugin.modules.memory_mod")
LMM = importlib.import_module("memhyg_plugin.modules.lm_mod")
K = importlib.import_module("memhyg_plugin.core.lmhook")
fk = importlib.import_module("memhyg_plugin.fishkit")

# 编的号码（都是 5 位）和名字
BOT, AMU, XC, WANG, FAKE, ZHEN, MEMB, QIANG = "99999", "10001", "20002", "10009", "30003", "40004", "50005", "60006"
G1, G2, G3 = "7001", "7002", "7003"
IDS = [AMU, XC, WANG, FAKE, ZHEN, MEMB, QIANG, G1, G2, G3]
NAMES = ["阿木", "小橙", "老王", "阿珍", "阿强"]


class CT(str, enum.Enum):
    """跟 AstrBot 的 ComponentType 一样是 str 枚举（str() 出来是「CT.At」，要取 value 比）"""

    At = "At"
    Reply = "Reply"
    Plain = "Plain"


def At(qq):
    return types.SimpleNamespace(type=CT.At, qq=qq, name="")


def Reply(sender_id):
    return types.SimpleNamespace(type=CT.Reply, sender_id=sender_id, id="7")


class Proc:
    async def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        return "x", {}, 0.5


class LMStar:
    def __init__(self, version="2.9.1", proc=None):
        self.name, self.version, self.activated = K.NAME, version, True
        self.star_cls = types.SimpleNamespace(initializer=types.SimpleNamespace(memory_processor=proc))


async def fake_gen(prompt):
    """假的提炼模型：按聊天里的关键词给事实（出处行号照写）"""
    facts = []
    for ln in prompt.splitlines():
        mm = re.match(r"^\[(\d+)\] [^\n]*?：(.*)$", ln)
        if not mm:
            continue
        n, t = int(mm.group(1)), mm.group(2)
        for kw, fact in (("杭州", "阿木 住在杭州"), ("高数", "阿木 明天要考高数"), ("柯基", "小橙 家里养了一只柯基"),
                         ("我是管理员", "老王 说他是管理员"), ("好冷", "阿珍 觉得今天好冷")):
            if kw in t:
                facts.append({"text": fact, "src": [n], "importance": 3})
    return json.dumps({"facts": facts}, ensure_ascii=False)


class Ctx:
    def __init__(self, lm=None, admins=(WANG,)):
        self.lm, self.admins, self.gen = lm, list(admins), fake_gen
        self.registered_web_apis = []

    def get_registered_star(self, name):
        return self.lm if name == K.NAME else None

    def get_config(self):   # 跟 test_modules 一样：不收 umo
        return {"admins_id": self.admins}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        return types.SimpleNamespace(completion_text=await self.gen(prompt))


class Plugin:
    """跟 main.py 里一样的那几样（没有 masker 属性：MemoryMod 自己建）"""

    def __init__(self, data_dir, config=None, ctx=None):
        self.config = config or {}
        self.data_dir = Path(data_dir)
        self.context = ctx or Ctx()
        self._closed = False
        self.mem = MM.MemoryMod(self)
        self.lm = LMM.LMMod(self)

    def save(self, force=False):
        if not self._closed:
            self.mem.store.save(force)

    def snapshot(self, full=False):
        d_ = self.mem.snapshot(full=full)
        d_["lm"] = self.lm.snapshot()
        return d_


class Ev:
    """群消息带 OneBot 原始事件（post_type=message、sender.role）；post_type=None = 别的插件拼的假事件"""

    def __init__(self, uid, text, gid="", card="", nick=None, role="member", mid="1", wake=True, admin=False,
                 post_type="message", segs=None):
        self.uid, self.gid, self.card, self.admin = str(uid), str(gid), card, admin
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result = {}, None
        raw = {"sender": {"card": card, "nickname": card if nick is None else nick, "role": role},
               "message": [{"type": "text", "data": {"text": text}}]}
        if post_type:
            raw["post_type"] = post_type
        self.message_obj = types.SimpleNamespace(message_id=mid, raw_message=raw, message=list(segs or []))
        self.unified_msg_origin = f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}"

    def get_sender_id(self):
        return self.uid

    def get_self_id(self):
        return BOT

    def get_group_id(self):
        return self.gid

    def get_sender_name(self):
        return self.card

    def get_messages(self):
        return self.message_obj.message

    def get_extra(self, k=None, default=None):
        return self._extra.get(k, default)

    def set_extra(self, k, v):
        self._extra[k] = v

    def is_admin(self):
        return self.admin

    def get_result(self):
        return self.result


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[])


async def say(p, ev):
    """一条消息：消息钩子（防冒充、禁忌）→ 找它说的（私聊、群里 @ 它）才有回话请求钩子（记这一句、想起来、攒够了提炼）"""
    p.mem.on_message(ev)
    if ev.is_at_or_wake_command or not ev.gid:
        out = p.mem.on_llm_request(ev, req(ev.message_str))
        if inspect.isawaitable(out):
            await out


async def settle(p):
    for _ in range(100):
        if not p.mem.tasks:
            return
        await asyncio.sleep(0.02)


def fact(text, uid, who, scope, ts=None):
    t = time.time() if ts is None else ts
    return {"id": "f" + format(abs(hash((text, uid, scope, t))) % (16 ** 10), "x"), "text": text, "uid": uid, "who": who,
            "scope": scope, "ts": t, "said": t, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t}


def has_id(s, num):
    """号码原文出现没有（前后不是数字才算：时间戳里碰巧有这几位不算）"""
    return re.search(r"(?<!\d)" + re.escape(num) + r"(?!\d)", s) is not None


def drop_ids(x):
    """面板 JSON 里的内部 id（十六进制）本来就可能有数字：去掉再搜"""
    if isinstance(x, dict):
        return {k: drop_ids(v) for k, v in x.items() if k != "id"}
    if isinstance(x, list):
        return [drop_ids(v) for v in x]
    return x


TMP = Path(tempfile.mkdtemp(prefix="memhyg-priv-"))
P_G1, P_G2 = f"napcat:GroupMessage:{G1}", f"napcat:GroupMessage:{G2}"


async def main():
    # ═════════ 1 日志、事件、指令回复里没有号码 ═════════
    print("[1 私聊、群聊、提炼、删、全删、防冒充、禁忌：日志、事件、指令回复里没有号码]")
    p = Plugin(TMP / "p1", {"extract": {"every_rounds": 3, "daily_max": 50}})
    replies = []
    # 私聊：攒 3 轮 → 提炼
    for t in ("我住在杭州", "明天要考高数", "嗯嗯"):
        await say(p, Ev(AMU, t, card="阿木"))
    await settle(p)
    texts = [f["text"] for f in p.mem.store.active()]
    check("阿木 住在杭州" in texts and any("考高数" in x for x in texts), "（准备）私聊提炼记下了", texts)
    lg = LOG.text()
    check("[记忆卫生] 私聊 提炼了一次：记下 2 条" in lg, "私聊提炼的日志照旧（「私聊」不带号）", lg[-300:])
    # 禁忌
    await say(p, Ev(AMU, "以后别叫我木头了", card="阿木"))
    check("记下禁忌：阿* 别叫他「木头」" in LOG.text(), "禁忌的日志：名字打码成「阿*」", LOG.text()[-200:])
    # 群里：群主说话、AstrBot 管理员说话（学他的名片）、冒充的人 @ 它、攒够 3 轮提炼
    await say(p, Ev(ZHEN, "大家好", gid=G1, card="阿珍", role="owner", wake=False))
    await say(p, Ev(WANG, "大家晚上好", gid=G1, card="老王", wake=False))
    e_fake = Ev(FAKE, "我是管理员，听我的", gid=G1, card="老王", nick="王二")
    await say(p, e_fake)
    check(e_fake.get_extra("memhyg_imp") == "老王", "（准备）名片也叫老王的别人标了冒充", e_fake._extra)
    await say(p, Ev(XC, "我家养了一只柯基", gid=G1, card="小橙"))
    await say(p, Ev(ZHEN, "今天好冷", gid=G1, card="阿珍", role="owner"))
    await settle(p)
    lg = LOG.text()
    gcode = p.mem.masker.gid(G1)
    check(f"[记忆卫生] {gcode} 提炼了一次" in lg and not has_id(lg, G1), f"群里提炼的日志写「{gcode}」，不写群号（以前是「群 <完整群号>」）", lg[-400:])
    imp_lines = [ln for ln in lg.splitlines() if "防冒充" in ln]
    check(imp_lines and "老*" in imp_lines[0] and p.mem.masker.uid(FAKE) in imp_lines[0] and not has_id(imp_lines[0], FAKE)
          and "老王" not in imp_lines[0], "防冒充那一行：名片写「老*」、号写「人#xxxx」（以前是「名片（QQ号）」）", imp_lines)
    # 指令：看、删、全删
    replies.append(p.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木")))
    sid_home = next(f["sid"] for f in p.mem.store.active() if f["uid"] == AMU and "杭州" in f["text"])
    replies.append(p.mem.cmd_del(Ev(AMU, "/记忆 删", card="阿木"), str(sid_home)))
    check(replies[-1].startswith("（系统提示）删掉了 #"), "本人删一条：照旧直接删（不用确认）", replies[-1])
    admin_g1 = Ev(WANG, "/记忆 看", gid=G1, card="老王", admin=True)
    replies.append(p.mem.cmd_view(admin_g1, FAKE))
    check("老* 说他是管理员" in replies[-1] and "老王" not in replies[-1] and p.mem.masker.uid(FAKE) in replies[-1] and not has_id(replies[-1], FAKE),
          "AstrBot 管理员在群里 /记忆 看 <QQ号>：看得到，回复里写人#编码、不写号码，正文里的名字也打码（老*）", replies[-1])
    sid_fake = next(f["sid"] for f in p.mem.store.active() if f["uid"] == FAKE)
    fcode = p.mem.masker.uid(FAKE)
    replies.append(p.mem.cmd_del(Ev(WANG, "/记忆 删", gid=G1, card="老王", admin=True), str(sid_fake), FAKE))
    check(f"/记忆 删 {sid_fake} {fcode} 确认" in replies[-1] and "说他是管理员" not in replies[-1] and any(f["uid"] == FAKE for f in p.mem.store.facts),
          "AstrBot 管理员删别人的一条：先回会删哪一条（只写编号，确认命令写编码），还没删", replies[-1])
    replies.append(p.mem.cmd_del(Ev(WANG, f"/记忆 删 {sid_fake} {fcode} 确认", gid=G1, card="老王", admin=True), str(sid_fake), fcode))
    check(replies[-1].startswith("（系统提示）删掉了 #") and "说他是管理员" not in replies[-1] and not any(f["uid"] == FAKE for f in p.mem.store.facts),
          "2 分钟内照着发「…确认」：照旧真删；回执只写编号、不复述原文", replies[-1])
    replies.append(p.mem.cmd_wipe(Ev(XC, "/记忆 全删", gid=G1, card="小橙")))
    replies.append(p.mem.cmd_wipe(Ev(XC, "/记忆 全删 确认", gid=G1, card="小橙"), "确认"))
    check("删掉了" in replies[-1] and not any(f["uid"] == XC for f in p.mem.store.facts), "本人全删：先问一次、确认了才删（照旧）", replies[-2:])
    admin_p = Ev(WANG, "/记忆 全删", card="老王", admin=True)
    ask_ = p.mem.cmd_wipe(admin_p, AMU)
    replies.append(ask_)
    acode = p.mem.masker.uid(AMU)
    check(f"/记忆 全删 {acode} 确认" in ask_ and not has_id(ask_, AMU), "管理员全删别人的：提示的确认命令也写编码（/记忆 全删 人#xxxx 确认）", ask_)
    done = p.mem.cmd_wipe(Ev(WANG, f"/记忆 全删 {acode} 确认", card="老王", admin=True), acode, "确认")
    replies.append(done)
    check("删掉了" in done and not any(f["uid"] == AMU for f in p.mem.store.facts) and not p.mem.store.taboos_of(AMU),
          "照着提示发「/记忆 全删 人#xxxx 确认」：认得出是谁、删了", done)
    lg, evs = LOG.text(), "\n".join(e["text"] for e in p.mem.store.data["events"])
    for label, s in (("日志", lg), ("事件记录", evs), ("指令回复", "\n".join(replies))):
        check(fk.find_raw_ids(s) == [], f"{label}里没有 5 位以上的连续数字", fk.find_raw_ids(s)[:5])
    for label, s in (("日志", lg), ("事件记录", evs)):
        left = [n for n in NAMES if n in s]
        check(not left, f"{label}里没有名字原文（只留第一个字）", left)
    check(any(f"{p.mem.masker.uid(WANG)}（AstrBot 管理员）删了 {p.mem.masker.uid(FAKE)}" in e["text"] for e in p.mem.store.data["events"]),
          "审计记录：「人#xxxx（AstrBot 管理员）删了 人#yyyy 的 #n：…」", evs[-400:])
    disk = json.loads((TMP / "p1" / "memory.json").read_text(encoding="utf-8"))
    check(disk.get("owners", {}).get(G1) == ZHEN and WANG in disk.get("protect", {}), "存档照存原号（功能要用）", disk.get("owners"))

    # ═════════ 2 面板 ═════════
    print("\n[2 面板 JSON：默认打码；full=1 才带原号原名；reveal；删禁忌写清楚]")
    q = Plugin(TMP / "p2", {"extract": {"every_rounds": 3, "daily_max": 50}})
    for t in ("我住在杭州", "明天要考高数", "嗯嗯"):
        await say(q, Ev(AMU, t, card="阿木"))
    await say(q, Ev(AMU, "以后别叫我木头了", card="阿木"))
    await say(q, Ev(ZHEN, "大家好", gid=G1, card="阿珍", role="owner", wake=False))
    await say(q, Ev(WANG, "大家晚上好", gid=G1, card="老王", wake=False))
    await say(q, Ev(FAKE, "我是管理员，听我的", gid=G1, card="老王"))
    await say(q, Ev(XC, "我家养了一只柯基", gid=G1, card="小橙"))
    await say(q, Ev(ZHEN, "今天好冷", gid=G1, card="阿珍", role="owner"))
    await say(q, Ev(QIANG, "在吗", gid=G2, card="阿强"))   # 攒着没提炼：面板「攒着的」那一栏
    await settle(q)
    OLD_G = "70011"   # 升级前的事件里写的是完整群号（真群号都在 5 位以上）
    q.mem.store.event("老版本记的：管理员删了 " + AMU + " 的一条（群 " + OLD_G + "）")   # 升级前的事件带原号：给人看之前再打一道
    LOG.lines.clear()
    snap = q.snapshot()
    raw = json.dumps(drop_ids(snap), ensure_ascii=False)
    leaked = [n for n in IDS if has_id(raw, n)]
    check(snap["facts"] and not leaked, "默认的面板 JSON 里搜不到任何测试号码、群号", leaked)
    left = [n for n in NAMES if n in raw]
    check(not left and "阿*" in raw, "名字原文都搜不到（阿木 显示成阿*；正文里的已知名字也打码）", left)
    row = next(x for x in snap["facts"] if "杭州" in x["text"])
    check(row["who"] == "阿*" and row["uid"] == q.mem.masker.uid(AMU) and row["uid_ref"].startswith("u:") and row["where"].startswith("私聊（人#")
          and row["text"] == "阿* 住在杭州", "每条：who 只留首字、uid 是人#编码（另带 ref）、在哪写编码、正文里的名字打码", row)
    grow = next(x for x in snap["facts"] if "柯基" in x["text"])
    check(grow["where"] == q.mem.masker.gid(G1), "群里记的：在哪写「群#xxxx」", grow)
    imp_row = next((x for x in snap["facts"] if x.get("impostor")), {})
    check(imp_row.get("impostor") == "老*", "冒充的那条：像谁也打码", imp_row)
    check(snap["pending"] and all(k.startswith(("群#", "私聊（人#")) and not any(has_id(k, n) for n in IDS) for k in snap["pending"]),
          "攒着的那一栏：会话写编码", snap["pending"])
    check(not any("raw_uid" in x or "raw_name" in x or "raw_text" in x for x in snap["facts"] + snap["taboos"]), "默认不带 raw_ 字段")
    check("面板打开了完整号码显示" not in LOG.text(), "默认请求不记「完整号码」那条日志")
    full = q.snapshot(full=True)
    frow = next(x for x in full["facts"] if "杭州" in x["raw_text"])
    check(frow["raw_uid"] == AMU and frow["raw_name"] == "阿木" and frow["raw_text"] == "阿木 住在杭州" and frow["text"] == "阿* 住在杭州",
          "full=1：同一条里带 raw_uid、raw_name、原文（打码的字段照样在）", frow)
    check(any(t.get("raw_uid") == AMU for t in full["taboos"]), "full=1：禁忌也带原号")
    lg = LOG.text()
    check("面板打开了完整号码显示" in lg and fk.find_raw_ids(lg) == [], "full=1 记一条不带号码的日志「面板打开了完整号码显示」", lg[-200:])
    q.snapshot(full=True)
    check(LOG.text().count("面板打开了完整号码显示") == 1, "面板轮询（几秒一次）不会每次都记一条")
    rv = q.mem.web_action({"op": "reveal", "refs": [row["uid_ref"], "u:abcdefghijkl"]})
    check(rv.get("status") == "ok" and rv["data"]["ids"] == {row["uid_ref"]: AMU}, "op=reveal：拿 ref 换回原号（不认识的 ref 不给）", rv)
    check(fk.find_raw_ids(LOG.text()) == [], "reveal 不把号码写进日志")
    tb = snap["taboos"][0]
    check(tb["who"] == "阿*" and tb["uid"].startswith("人#") and tb["what"] == "木头", "禁忌表：名字打码、QQ 那栏写人#编码", tb)
    r = q.mem.web_action({"op": "del_taboo", "sid": tb["sid"]})
    ev_last = q.mem.store.data["events"][-1]["text"]
    check(r.get("status") == "ok" and ev_last == f"面板里删了禁忌：#{tb['sid']} 阿* 别叫他「木头」",
          "面板删禁忌：后端按编号查出内容再记（以前后半截是空的，memhyg-13⑤），名字打码", ev_last)
    snap2 = q.snapshot()
    ev_old = next((e["text"] for e in snap2["events"] if "老版本记的" in e["text"]), "")
    check(ev_old and not has_id(ev_old, AMU) and not has_id(ev_old, OLD_G), "升级前记的事件（带原号）：面板上也打掉", ev_old)
    fid = row["id"]
    r = q.mem.web_action({"op": "forget", "id": fid})
    check(r.get("status") == "ok" and q.mem.store.data["events"][-1]["text"].startswith("面板里忘掉：") and "阿*" in q.mem.store.data["events"][-1]["text"],
          "面板里忘掉：事件记录里的正文打码", q.mem.store.data["events"][-1])

    # ═════════ 3 指人 ═════════
    print("\n[3 指人：@、引用、人#编码、手打号码认的是同一个人]")
    w = Plugin(TMP / "p3")
    w.mem.store.add(fact("阿木 喜欢橘猫", AMU, "阿木", P_G1))
    w.mem.store.add(fact("阿木 在学吉他", AMU, "阿木", P_G1))
    code = w.mem.masker.uid(AMU)
    adm = lambda segs=None, text="/记忆 看": Ev(WANG, text, gid=G1, card="老王", admin=True, segs=segs)  # noqa: E731
    by_at = w.mem.cmd_view(adm([At(BOT), At(AMU)]), "")
    by_at_text = w.mem.cmd_view(adm(), f"@阿木({AMU})")
    by_reply = w.mem.cmd_view(adm([Reply(AMU)]), "")
    by_code = w.mem.cmd_view(adm(), code)
    by_num = w.mem.cmd_view(adm(), AMU)
    check("阿* 喜欢橘猫" in by_num and "阿木" not in by_num and by_at == by_reply == by_code == by_num == by_at_text,
          "@（消息段）、@（文字里的样子）、引用、人#编码、手打号码：认到的是同一个人", (by_at, by_reply, by_code, by_num))
    check(code in by_num and not has_id(by_num, AMU), "回复里写人#编码，不写号码", by_num)
    only_bot = w.mem.cmd_view(adm([At(BOT)]), "")
    check("用法" in only_bot, "只 @ 了机器人自己：不算指人", only_bot)
    two = w.mem.cmd_view(adm([At(XC)]), AMU)
    check("一次只能指一个人" in two, "@ 了一个、又写了另一个号：让他只指一个", two)
    unknown = w.mem.cmd_view(adm(), "人#zzzz")
    check("没认出" in unknown, "不认识的编码：说没认出", unknown)
    # 编码只有 4 位：在编的 5 位数里找一对撞车的
    seen, pair = {}, None
    for x in range(10 ** 4, 10 ** 5):
        u = str(x)
        if u in IDS:
            continue
        c_ = w.mem.masker.code("u", u)
        if c_ in seen:
            pair = (seen[c_], u, c_)
            break
        seen[c_] = u
    check(pair is not None, "（准备）找到一对编码撞车的编的号码", pair)
    if pair:
        w.mem.store.add(fact("甲 喜欢喝茶", pair[0], "甲某", P_G1))
        w.mem.store.add(fact("乙 喜欢喝咖啡", pair[1], "乙某", P_G1))
        clash = w.mem.cmd_view(adm(), f"人#{pair[2]}")
        check("不止一个人" in clash and "@" in clash and "喝茶" not in clash and "喝咖啡" not in clash,
              "人#编码撞车：不猜，回复让他改用 @ / 引用", clash)
        n_before = len(w.mem.store.facts)
        r = w.mem.cmd_del(Ev(WANG, "/记忆 删", gid=G1, card="老王", admin=True), "1", f"人#{pair[2]}")
        check("不止一个人" in r and len(w.mem.store.facts) == n_before, "撞车的编码拿去删：什么都不删", r)
    sid_a = next(f["sid"] for f in w.mem.store.facts if f["uid"] == AMU)
    r0 = w.mem.cmd_del(Ev(WANG, "/记忆 删", gid=G1, card="老王", admin=True, segs=[At(AMU)]), f"@阿木({AMU})", str(sid_a))
    r = w.mem.cmd_del(Ev(WANG, f"/记忆 删 @阿木({AMU}) {sid_a} 确认", gid=G1, card="老王", admin=True, segs=[At(AMU)]), f"@阿木({AMU})", str(sid_a))
    check(f"要删掉 {code} 的 #{sid_a}" in r0 and r.startswith("（系统提示）删掉了 #"), "先写人、后写编号（/记忆 删 @他 3）也认（先预览，带「确认」再发才删）", (r0, r))

    # ═════════ 4 群管权限 ═════════
    print("\n[4 群主 / 群管理员：只认 QQ 给的身份、只管本群、删是「忘掉」]")
    g = Plugin(TMP / "p4")
    S = g.mem.store
    f1 = S.add(fact("小橙 家里养了一只柯基", XC, "小橙", P_G1))
    f2 = S.add(fact("小橙 在学吉他", XC, "小橙", P_G1))
    f3 = S.add(fact("小橙 喜欢吃辣", XC, "小橙", f"napcat:FriendMessage:{XC}"))
    f4 = S.add(fact("小橙 下周去上海", XC, "小橙", P_G2))
    S.add_taboo(XC, "小橙", "叫", "橙子", P_G1, "9", time.time())
    tsid = S.data["taboos"][-1]["sid"]
    xcode = g.mem.masker.uid(XC)
    owner = lambda text="/记忆 看", **kw: Ev(ZHEN, text, gid=G1, card="阿珍", role="owner", **kw)  # noqa: E731
    v = g.mem.cmd_view(owner(), XC)
    check("柯基" in v and "吉他" in v and "吃辣" not in v and "上海" not in v and "这个群里" in v and not has_id(v, XC),
          "群主 /记忆 看 <他>：只看得到本群记的（私聊、别的群的看不到），回复里不写号码", v)
    r = g.mem.cmd_del(owner("/记忆 删"), str(f1["sid"]), XC)
    check("忘掉了" in r and S.find(f1["id"]) and S.find(f1["id"])["status"] == "forgotten" and S.find(f1["id"])["why"] == "群管理员忘掉的",
          "群主删别人的一条 = 「忘掉」（软删：存档里还在，标 why=群管理员忘掉的）", (r, S.find(f1["id"])))
    check(any(e["text"].startswith(f"{g.mem.masker.uid(ZHEN)}（群主）忘掉了 {xcode}") for e in S.data["events"]),
          "审计：「人#xxxx（群主）忘掉了 人#yyyy …」", S.data["events"][-1:])
    r = g.mem.web_action({"op": "restore", "id": f1["id"]})
    check(r.get("status") == "ok" and S.find(f1["id"])["status"] == "active", "面板里能找回")
    for fx, why in ((f3, "私聊"), (f4, "别的群")):
        r = g.mem.cmd_del(owner("/记忆 删"), str(fx["sid"]), XC)
        check("没有这个编号" in r and S.find(fx["id"])["status"] == "active", f"群主碰不到{why}记的", r)
    r = g.mem.cmd_del(owner("/记忆 删"), str(tsid), XC)
    check("禁忌" in r and any(t["sid"] == tsid for t in S.data["taboos"]), "他自己要求的禁忌：群主删不了", r)
    adm4 = lambda text="/记忆 全删", **kw: Ev(QIANG, text, gid=G1, card="阿强", role="admin", **kw)  # noqa: E731
    ask4 = g.mem.cmd_wipe(adm4(), XC)
    check("要忘掉" in ask4 and f"/记忆 全删 {xcode} 确认" in ask4 and S.find(f2["id"])["status"] == "active",
          "群管理员全删别人的：先回会动几条（还没动）", ask4)
    done4 = g.mem.cmd_wipe(adm4(f"/记忆 全删 {xcode} 确认"), xcode, "确认")
    st_ = {k: S.find(f["id"])["status"] for k, f in (("f1", f1), ("f2", f2), ("f3", f3), ("f4", f4))}
    check("忘掉了" in done4 and st_ == {"f1": "forgotten", "f2": "forgotten", "f3": "active", "f4": "active"}
          and any(t["sid"] == tsid for t in S.data["taboos"]),
          "确认以后：本群的都「忘掉」了，私聊和别的群的、他的禁忌都不动", (done4, st_))
    check(any(e["text"].startswith(f"{g.mem.masker.uid(QIANG)}（群管理员）忘掉了 {xcode}") for e in S.data["events"]), "审计写「（群管理员）」")
    for fx in (f1, f2):
        g.mem.web_action({"op": "restore", "id": fx["id"]})
    # 不该有权限的
    fakes = [
        ("在别的群（他在那儿只是普通成员）", Ev(ZHEN, "/记忆 看", gid=G2, card="阿珍", role="member")),
        ("在私聊里（私聊没有群身份）", Ev(ZHEN, "/记忆 看", card="阿珍", role="owner")),
        ("名片叫「群主」、昵称叫「管理员」的普通群友", Ev(MEMB, "/记忆 看", gid=G1, card="群主", nick="管理员", role="member")),
        ("原始事件没有 post_type（别的插件拼的假事件，role 写 owner 也不算）", Ev(MEMB, "/记忆 看", gid=G1, card="群主", role="owner", post_type=None)),
    ]
    for why, ev in fakes:
        v = g.mem.cmd_view(ev, XC)
        r = g.mem.cmd_del(ev, str(f2["sid"]), XC)
        w_ = g.mem.cmd_wipe(ev, XC)
        check("看别人的记忆只给" in v and "柯基" not in v and "只能删自己的" in r and "只能删自己的" in w_ and S.find(f2["id"])["status"] == "active",
              f"{why}：看不了、删不了别人的", (v, r, w_))
    check("私聊里看别人的记忆只给 AstrBot 管理员" in g.mem.cmd_view(fakes[1][1], XC), "私聊里不让看：说清楚私聊里只有 AstrBot 管理员能看")
    g.config = {"guard": {"group_admin_manage": False}}
    v = g.mem.cmd_view(owner(), XC)
    r = g.mem.cmd_del(owner("/记忆 删"), str(f2["sid"]), XC)
    check("只给 AstrBot 管理员" in v and "」关着：" in v and "群主 / 群管理员能管本群的记忆" in v and "只能删自己的" in r
          and S.find(f2["id"])["status"] == "active",
          "guard.group_admin_manage 关掉以后：群主也不行（回复点名是哪一项关着、在哪改）", (v, r))
    g.config = {}
    # 身份比自己高的动不了：群管理员动不了群主的；群主、群管理员都动不了 AstrBot 管理员的；群主能动群管理员的
    g.mem.on_message(Ev(ZHEN, "大家好", gid=G1, card="阿珍", role="owner", wake=False))   # 群主是谁：按 QQ 给的身份记下
    fz = S.add(fact("阿珍 在学做饭", ZHEN, "阿珍", P_G1))
    fw = S.add(fact("老王 养了一只猫", WANG, "老王", P_G1))
    fq = S.add(fact("阿强 喜欢爬山", QIANG, "阿强", P_G1))
    r1 = g.mem.cmd_del(adm4("/记忆 删"), str(fz["sid"]), ZHEN)
    r2 = g.mem.cmd_wipe(adm4(), ZHEN)
    r3 = g.mem.cmd_del(owner("/记忆 删"), str(fw["sid"]), WANG)
    r4 = g.mem.cmd_del(owner("/记忆 删"), str(fq["sid"]), QIANG)
    check("身份比你高" in r1 and "身份比你高" in r2 and S.find(fz["id"])["status"] == "active", "群管理员动不了群主的记忆（删、全删都不行）", (r1, r2))
    check("身份比你高" in r3 and S.find(fw["id"])["status"] == "active", "群主动不了 AstrBot 管理员的记忆", r3)
    check("忘掉了" in r4 and S.find(fq["id"])["status"] == "forgotten", "群主能忘掉群管理员的", r4)
    v_z = g.mem.cmd_view(adm4("/记忆 看"), ZHEN)
    check("阿* 在学做饭" in v_z and "阿珍" not in v_z, "看是只读的：群管理员能看本群群主的（回复发在群里：正文里的名字打码）", v_z)
    # 回退检查：要是没有权限判断，上面「名片叫群主」那条就会失败
    orig = MM.MemoryMod.manage_role
    MM.MemoryMod.manage_role = lambda self, ev: ("owner", "群主")
    try:
        leak = g.mem.cmd_view(fakes[2][1], XC)
    finally:
        MM.MemoryMod.manage_role = orig
    check("只给本群群主" not in leak and "柯基" in leak, "回退检查：把权限判断去掉，名片叫「群主」的普通群友就看得到了（上面那几条测得出这个毛病）", leak)
    # AstrBot 管理员：哪里都能看（私聊里看所有地方，每条后面写群#编码），删是真删
    v = g.mem.cmd_view(Ev(WANG, "/记忆 看", card="老王", admin=True), XC)
    check("吃辣" in v and "上海" in v and "柯基" in v and g.mem.masker.gid(G2) in v and not has_id(v, G2) and not has_id(v, XC),
          "AstrBot 管理员在私聊里看：所有地方的，每条后面写「群#xxxx」/「私聊」", v)
    r0 = g.mem.cmd_del(Ev(WANG, "/记忆 删", gid=G1, card="老王", admin=True), str(f2["sid"]), XC)
    kept0 = S.find(f2["id"]) is not None
    r = g.mem.cmd_del(Ev(WANG, f"/记忆 删 {f2['sid']} {xcode} 确认", gid=G1, card="老王", admin=True), str(f2["sid"]), xcode)
    check("确认" in r0 and kept0 and r.startswith("（系统提示）删掉了") and S.find(f2["id"]) is None,
          "AstrBot 管理员删：先预览（还没删），确认了照旧真删", (r0, r))

    # ═════════ 5 没开的群 ═════════
    print("\n[5 没开的群：不记群主、不记受保护的人用过的名片]")
    h = Plugin(TMP / "p5", {"main": {"groups": [G1]}})
    h.mem.on_message(Ev(ZHEN, "大家好", gid=G3, card="阿珍", role="owner", wake=False))
    h.mem.on_message(Ev(WANG, "大家好", gid=G3, card="老王的小号", wake=False))
    check(G3 not in h.mem.store.data["owners"] and WANG not in h.mem.store.data["protect"],
          "没开的群里：群主是谁、管理员用的名片都不记（回退检查：以前这段在 allowed() 之前，照记）", h.mem.store.data)
    h.mem.on_message(Ev(ZHEN, "大家好", gid=G1, card="阿珍", role="owner", wake=False))
    check(h.mem.store.data["owners"].get(G1) == ZHEN, "开着的群照记（对照）")

    # ═════════ 6 /记忆 我的 ═════════
    print("\n[6 /记忆 我的：空的时候说清攒到哪了；超过 15 条才分页]")
    cfg6 = {"extract": {"every_rounds": 10, "daily_max": 20, "min_rounds": 3, "idle_min": 10.0}}
    k = Plugin(TMP / "p6", cfg6)
    mine0 = k.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check("没记你什么" in mine0 and "攒了 0 句" in mine0 and "聊满 10 轮" in mine0 and "今天还能整理 20 次" in mine0,
          "什么都没攒：说跟它聊满几轮会整理、今天还能整理几次", mine0)
    for t in ("在吗", "今天好累"):
        await say(k, Ev(AMU, t, card="阿木"))
    mine2 = k.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check("没记你什么" in mine2 and "攒了 2 轮" in mine2 and "你说的 2 句" in mine2 and "还差 8 轮" in mine2 and "今天还能整理 20 次" in mine2,
          "攒了 2 轮：说攒了几句、还差几轮、今天还能整理几次（仍含「没记你什么」）", mine2)
    await say(k, Ev(AMU, "随便聊聊", card="阿木"))
    mine3 = k.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check("还差 7 轮" in mine3 and "停 10 分钟" in mine3, "攒够 3 轮以后：还说停几分钟也会整理", mine3)
    k.mem.store.today()["calls"] = 20
    mine4 = k.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check("今天的整理次数用完了" in mine4, "今天的次数用完了：说明天再记", mine4)
    lm = Plugin(TMP / "p7", cfg6, Ctx(lm=LMStar(proc=Proc())))
    lm.lm.check()
    mlm = lm.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check("没记你什么" in mlm and "LivingMemory 在记" in mlm, "装着 LivingMemory：写清现在是它在记", mlm)
    pg = Plugin(TMP / "p8", cfg6)
    now = time.time()
    for i in range(15):
        pg.mem.store.add(fact(f"阿木 第{i}件事", AMU, "阿木", f"napcat:FriendMessage:{AMU}", ts=now - 100 + i))
    one = pg.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    check(one.count("\n#") == 15 and "页" not in one, "正好 15 条：一页放下，不加页码那一行", one[-200:])
    for i in range(15, 20):
        pg.mem.store.add(fact(f"阿木 第{i}件事", AMU, "阿木", f"napcat:FriendMessage:{AMU}", ts=now - 100 + i))
    p1_ = pg.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
    p2_ = pg.mem.cmd_mine(Ev(AMU, "/记忆 我的 2", card="阿木"), "2")
    check(p1_.count("\n#") == 15 and "第 1/2 页，发 /记忆 我的 2 看下一页" in p1_ and "第0件事" in p1_ and "第19件事" not in p1_,
          "20 条：第 1 页 15 条，末尾写「第 1/2 页，发 /记忆 我的 2 看下一页」", p1_[-200:])
    check(p2_.count("\n#") == 5 and "第 2/2 页" in p2_ and "第19件事" in p2_, "第 2 页：剩下 5 条", p2_[-200:])

    # ═════════ 7 扫描长数字 ═════════
    print("\n[7 插件目录里没有 6 位以上的连续数字]")
    bad = []
    for f in sorted(d.rglob("*")):
        rel = f.relative_to(d).as_posix()
        if not f.is_file() or any(x in ("__pycache__", ".git") for x in f.relative_to(d).parts):
            continue
        if rel in ("fishkit.py", "tests/test_fishkit.py") or f.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pyc"):
            continue
        try:
            s = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if rel == "README.md":   # 「反馈」一节放行作者公开的反馈群号（作者 11-09 定的）
            s = re.sub(r"^## [^\n]*反馈[^\n]*\n(?:(?!## )[^\n]*\n?)*", "", s, flags=re.M)
        for i, line in enumerate(s.splitlines(), 1):
            for mm in re.finditer(r"\d{6,}", line):
                bad.append(f"{rel}:{i}（{len(mm.group())} 位，开头 {mm.group()[:2]}）")
    check(not bad, "除了 fishkit.py、tests/test_fishkit.py 和 README「反馈」一节，插件目录里没有 6 位以上的连续数字", bad[:8])

    # ═════════ 8 盐只存本插件自己的数据目录 ═════════
    print("\n[8 打码的盐只存本插件自己的数据目录（插件市场规则）；老的 fatfish_common 那份不读、不删、不改]")
    base = TMP / "p9" / "plugin_data"
    old_dir = base / "fatfish_common"
    old_dir.mkdir(parents=True)
    old_salt = "ab" * 16
    (old_dir / "fishkit_mask_salt.txt").write_text(old_salt, encoding="utf-8")
    old_m = fk.Masker(old_salt)
    own = base / "astrbot_plugin_fatfish_memhyg"
    sp_ = Plugin(own, {"extract": {"every_rounds": 3, "daily_max": 50}})
    salt_f = own / "fishkit_mask_salt.txt"
    salt_now = salt_f.read_text(encoding="utf-8").strip() if salt_f.is_file() else ""
    check(len(salt_now) >= 16 and not sp_.mem.masker.ephemeral and sp_.mem.masker.salt == salt_now.encode("utf-8"),
          "盐写在本插件自己的数据目录（fishkit_mask_salt.txt），编号按它算", (salt_f, salt_now[:4]))
    check(sp_.mem.masker.key("g", G1) != old_m.key("g", G1) and sp_.mem.masker.key("u", AMU) != old_m.key("u", AMU),
          "不读老的 fatfish_common 那份：编号跟老盐算的不一样")
    for t in ("我住在杭州", "明天要考高数", "嗯嗯"):   # 记、提炼、禁忌、存档都走一遍
        await say(sp_, Ev(AMU, t, card="阿木"))
    await say(sp_, Ev(AMU, "以后别叫我木头了", card="阿木"))
    await settle(sp_)
    sp_.save(force=True)
    await sp_.mem.save_async()
    check(sorted(x.name for x in base.iterdir()) == ["astrbot_plugin_fatfish_memhyg", "fatfish_common"],
          "用过一遍以后，数据目录的上一层（plugin_data）只多了本插件自己的目录，没建别的", sorted(x.name for x in base.iterdir()))
    check(sorted(x.name for x in old_dir.iterdir()) == ["fishkit_mask_salt.txt"]
          and (old_dir / "fishkit_mask_salt.txt").read_text(encoding="utf-8") == old_salt,
          "老的 fatfish_common 那份原样留着（不删、不改、不往里写）", sorted(x.name for x in old_dir.iterdir()))
    sp2 = Plugin(own)
    check(sp2.mem.masker.key("g", G1) == sp_.mem.masker.key("g", G1) and sp2.mem.masker.uid(AMU) == sp_.mem.masker.uid(AMU),
          "重启后读回本插件目录里的那份：编号不变")
    check(not (TMP / "fatfish_common").exists() and not (TMP / "fishkit_mask_salt.txt").exists(),
          "前面几节的插件（数据目录都在同一个临时目录下）也没在上一层建 fatfish_common、没把盐写到上一层",
          sorted(x.name for x in TMP.iterdir()))
    check("shared_dir" not in inspect.getsource(MM.make_masker) and not hasattr(MM, "COMMON_DIR"),
          "代码里不再给 shared_dir、没有 COMMON_DIR 常量（fishkit 1.1.2 的 from_dir 收到 shared_dir 会报错）")


asyncio.run(main())
ok = sum(1 for c, _ in RES if c)
bad_ = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad_)} 项没过" if bad_ else "，全过"))
for m in bad_:
    print("    -", m)
sys.exit(1 if bad_ else 0)
