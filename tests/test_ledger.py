#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提炼的花费账本、失败不扣、退避、熔断的单测（memhyg-14、memhyg-C6①②，统一做法一.3）：
不用装 AstrBot（跟 test_modules 一样用假的 astrbot 包顶上），几秒钟。python tests/test_ledger.py [插件目录 默认上一层]

1 先占名额再调：50 个会话一起攒够了也不超每天的上限；到上限的日志仍以「今天的提炼次数到上限了（N 次」开头；
  每小时上限（每天的四分之一、至少 5 次）；被挡下的行留在 pending 里不丢
2 调成了按 usage 记 token 和模型；拿不到 usage 按字数估、标「估」；daily_token_max 生效（并发时按估算先占上）
3 失败（超时、抛错、role=err、没有模型）：退回名额、失败数 +1
4 退避：同一个会话 10 → 20 → 40 分钟（失败次数存在 pending.json 里，重启不丢）；全局连续失败 5 次熔断 10 分钟、到点自动恢复（先放一个试试）；
  熔断状态落盘；熔断日志每天只说一次
5 选模型：extract.provider_id 填了、模型在 → 用它；留空 → 对话模型，记 chat_model=True；填的那个找不到了 → 先用对话模型、标出来
6 扔掉的行计入 dropped_lines；store 里的 today.calls 跟账本对得上；升级上来（没有账本）时今天已经调过的补进账本；
  「今天还能整理 K 次」读账本（正在调的也算）；面板的花费数据（token、估算花费、模型、7 天 / 30 天）
都带回退检查。号码都是编的 5 位数，名字都是编的。"""

import asyncio
import importlib
import json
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
fk = importlib.import_module("memhyg_plugin.fishkit")

TAG = "[记忆卫生]"
AMU, XC, WANG = "10001", "20002", "10009"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-ledger-"))


class Ctx:
    """假的 AstrBot context：llm_generate 能设成 ok / timeout / boom / err；能等一个闸门（看并发）；usage 可给可不给"""

    def __init__(self, mode="ok", usage=None, providers=()):
        self.mode, self.usage, self.providers = mode, usage, set(providers)
        self.calls, self.gate = [], None
        self.registered_web_apis = []

    def get_registered_star(self, name):
        return None

    def get_config(self):
        return {"admins_id": [WANG]}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    def get_provider_by_id(self, pid):
        return types.SimpleNamespace(text_chat=lambda *a, **k: None) if pid in self.providers else None

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.calls.append(chat_provider_id)
        if self.gate is not None:
            await self.gate.wait()
        if self.mode == "timeout":
            raise asyncio.TimeoutError()
        if self.mode == "boom":
            raise RuntimeError("模型挂了")
        if self.mode == "err":
            return types.SimpleNamespace(role="err", completion_text="LLM 响应错误: 连不上")
        r = types.SimpleNamespace(role="assistant", completion_text=json.dumps({"facts": []}))
        if self.usage is not None:
            r.usage = types.SimpleNamespace(**self.usage)
        return r


class Plugin:
    def __init__(self, data_dir, config=None, ctx=None):
        self.config = config or {}
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.context = ctx or Ctx()
        self._closed = False
        self.mem = MM.MemoryMod(self)
        self.lm = LMM.LMMod(self)

    def save(self, force=False):
        if not self._closed:
            self.mem.store.save(force)

    def snapshot(self, full=False):
        return self.mem.snapshot(full=full)


class Ev:
    def __init__(self, uid, text, gid="", card="阿木", mid="1"):
        self.uid, self.gid, self.card = str(uid), str(gid), card
        self.message_str, self.is_at_or_wake_command = text, True
        self._extra, self.result = {}, None
        self.message_obj = types.SimpleNamespace(
            message_id=mid, raw_message={"post_type": "message", "sender": {"card": card, "nickname": card, "role": "member"},
                                         "message": [{"type": "text", "data": {"text": text}}]}, message=[])
        self.unified_msg_origin = f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}"

    def get_sender_id(self):
        return self.uid

    def get_self_id(self):
        return "99999"

    def get_group_id(self):
        return self.gid

    def get_sender_name(self):
        return self.card

    def get_extra(self, k=None, default=None):
        return self._extra.get(k, default)

    def set_extra(self, k, v):
        self._extra[k] = v

    def is_admin(self):
        return False

    def get_result(self):
        return self.result


_n = [0]


def plugin(cfg=None, ctx=None, path=None):
    _n[0] += 1
    return Plugin(path or (TMP / f"p{_n[0]}"), cfg if cfg is not None else {"extract": {"every_rounds": 1, "daily_max": 20}}, ctx or Ctx())


def scopes(p, n, lines=1, base=8000):
    """n 个群会话，每个攒 lines 句（直接记，不触发提炼）→ [会话]"""
    out = []
    for i in range(n):
        g = str(base + i)
        for j in range(lines):
            p.mem._record(Ev(AMU, f"第{i}个群的第{j}句话", gid=g, mid=f"{i}-{j}"), f"第{i}个群的第{j}句话")
        out.append(f"napcat:GroupMessage:{g}")
    return out


async def settle(p):
    for _ in range(300):
        if not p.mem.tasks and not p.mem.bg:
            return
        await asyncio.sleep(0.01)


def used(p, what="calls"):
    return p.mem.ledger.used("extract", what=what)


def by(p):
    return (p.mem.ledger.stats()["by"].get("extract") or {})


def lines_of(p, sc):
    return len((p.mem.pending.get(sc) or {}).get("lines") or [])


async def main():
    # ═════════ 1 先占名额 ═════════
    print("[1 先占名额再调：并发也不超上限；每小时上限；被挡下的留着]")
    ctx = Ctx()
    ctx.gate = asyncio.Event()
    p = plugin({"extract": {"every_rounds": 1, "daily_max": 4}}, ctx)
    scs = scopes(p, 50)
    now = time.time()
    LOG.lines.clear()
    started = [p.mem._maybe_extract(sc, now) for sc in scs]
    check(sum(started) == 4 and used(p) == 4 and p.mem.store.today()["calls"] == 0,
          "50 个会话一起攒够了：只占了 4 个名额（每天上限 4），名额先占上、还没调成的不算进 today.calls", (sum(started), used(p)))
    cap_lines = [m for _, m in LOG.lines if "到上限" in m]
    check(len(cap_lines) == 1 and cap_lines[0].startswith(f"{TAG} 今天的提炼次数到上限了（4 次") and "攒着" in cap_lines[0] and "明天" in cap_lines[0],
          "到上限的日志仍以「今天的提炼次数到上限了（4 次」开头，说实话（攒着的留着、每个会话最多留 80 行、明天接着提炼），只说一次", cap_lines)
    check("扔掉" in cap_lines[0] and "明天再记，聊天照常" not in cap_lines[0], "回退检查：不再是以前那句「明天再记，聊天照常」（之后的话其实会被扔掉）", cap_lines)
    ctx.gate.set()
    await settle(p)
    check(len(ctx.calls) == 4 and used(p) == 4 and p.mem.store.today()["calls"] == 4,
          "真调了 4 次；store 里的 today.calls 跟账本对得上（都是 4）", (len(ctx.calls), used(p), p.mem.store.today()["calls"]))
    held = [sc for sc in scs if lines_of(p, sc) == 1]
    check(len(held) == 46, "被挡下的 46 个会话：攒着的那一句留在 pending 里，不丢", len(held))
    ok_direct, _why = p.mem.ledger.reserve("extract", daily_max=4)
    check(not ok_direct, "账本自己也挡（不只靠插件这一层先看一眼）：今天已经 4 次了，reserve 不让")
    # 直接调 _extract（不经过 _maybe_extract）：也在里面占名额，并发同样不超
    ctx2 = Ctx()
    ctx2.gate = asyncio.Event()
    p2 = plugin({"extract": {"every_rounds": 1, "daily_max": 3}}, ctx2)
    scs2 = scopes(p2, 20)
    jobs = [asyncio.ensure_future(p2.mem._extract(sc)) for sc in scs2]
    await asyncio.sleep(0.2)
    ctx2.gate.set()
    await asyncio.gather(*jobs)
    check(len(ctx2.calls) == 3 and used(p2) == 3 and p2.mem.store.today()["calls"] == 3,
          "20 个提炼同时直接跑（没走 _maybe_extract）：照样只调 3 次（占名额是同步的「查 + 记」）", (len(ctx2.calls), used(p2)))
    # 每小时上限：每天的四分之一、至少 5 次
    ph = plugin({"extract": {"every_rounds": 1, "daily_max": 40}})
    scsh = scopes(ph, 30)
    LOG.lines.clear()
    t0 = time.time()
    n1 = sum(ph.mem._maybe_extract(sc, t0) for sc in scsh)
    await settle(ph)
    hour_lines = [m for _, m in LOG.lines if "这一小时的提炼次数到上限了" in m]
    check(n1 == 10 and used(ph) == 10 and len(hour_lines) == 1 and "10 次" in hour_lines[0],
          "每天上限 40 → 每小时最多 10 次（四分之一）：第 11 个起挡下，日志说一声（一小时只说一次）", (n1, hour_lines))
    check(ph.mem.progress(scsh[-1])["held"] == "hourly" and "这一小时整理的次数到上限了" in ph.mem.progress_text(scsh[-1]),
          "/记忆 我的 的进度说清楚：这一小时到上限了、过一会儿再整理", ph.mem.progress_text(scsh[-1]))
    n2 = sum(ph.mem._maybe_extract(sc, t0 + 3601) for sc in scsh)
    await settle(ph)
    check(n2 == 10, "过了一小时：又能提炼了（被挡下的那几段接着提炼）", n2)
    pl = plugin({"extract": {"every_rounds": 1, "daily_max": 8}})
    scsl = scopes(pl, 12)
    check(sum(pl.mem._maybe_extract(sc, time.time()) for sc in scsl) == 5, "每天上限 8：每小时至少也给 5 次（不是 8 // 4 = 2）")
    await settle(pl)

    # ═════════ 2 token ═════════
    print("\n[2 记 token 和模型；拿不到按字数估；每天 token 上限]")
    cu = Ctx(usage={"input_other": 100, "input_cached": 50, "output": 30})
    pu = plugin(None, cu)
    sc = scopes(pu, 1)[0]
    pu.mem._maybe_extract(sc, time.time())
    await settle(pu)
    b = by(pu)
    st = pu.mem.ledger.stats()
    check(b.get("in") == 100 and b.get("hit") == 50 and b.get("out") == 30 and b.get("est") == 0 and st["models"].get("fake", {}).get("calls") == 1,
          "调成了：按 usage 记 token（没命中 100 / 命中缓存 50 / 输出 30）和模型（fake）", (b, st["models"]))
    xs = pu.mem._xstate()
    check(xs.get("model") == "fake" and xs.get("chat_model") is True, "记下最近一次用的模型 id；留空走的是对话模型 → chat_model=True", xs)
    lg = LOG.text()
    check("今天第 1 次，上限 20；这次约 180 token）" in lg and "提炼用的是对话模型「fake」" in lg,
          "日志：「今天第 N 次，上限 M」照旧，后面带这次用了多少 token；用对话模型的说一声（每天一次）", lg[-400:])
    pe = plugin(None, Ctx())
    sc = scopes(pe, 1)[0]
    pe.mem._maybe_extract(sc, time.time())
    await settle(pe)
    b = by(pe)
    check(b.get("est") == 1 and b.get("in", 0) > 100 and b.get("out", 0) > 0 and "按字数估的" in LOG.text(),
          "拿不到 usage：按字数估（输入是提示词 + 聊天，输出是回的字），标「估」", b)
    ct = Ctx(usage={"input_other": 800, "input_cached": 0, "output": 200})
    pt = plugin({"extract": {"every_rounds": 1, "daily_max": 50, "daily_token_max": 2500}}, ct)
    sct = scopes(pt, 6)
    est_t = pt.mem._est_tokens(pt.mem.pending[sct[0]]["lines"])
    want_t = 0
    while want_t * 1000 + est_t <= 2500:   # 第 k+1 次：已经用了 k × 1000，再按估算占上这一次，不超才放
        want_t += 1
    LOG.lines.clear()
    for s_ in sct:
        pt.mem._maybe_extract(s_, time.time())
        await settle(pt)
    tok_lines = [m for _, m in LOG.lines if "token 到上限了" in m]
    check(0 < want_t < 6 and len(ct.calls) == want_t and used(pt, "tokens") == want_t * 1000 <= 2500 and tok_lines
          and pt.mem.progress(sct[-1])["held"] == "tokens",
          f"每天 token 上限 2500（每次用 1000，先按估算约 {est_t} 占上）：调了 {want_t} 次就不再调，没超；日志说一声；进度里写清是 token 到上限",
          (len(ct.calls), want_t, used(pt, "tokens"), tok_lines))
    check(lines_of(pt, sct[-1]) == 1 and "token 到上限" in pt.mem.progress_text(sct[-1]), "被 token 上限挡下的那段：留在 pending 里", pt.mem.progress_text(sct[-1]))
    cc = Ctx(usage={"input_other": 10, "input_cached": 0, "output": 10})
    cc.gate = asyncio.Event()
    pc = plugin({"extract": {"every_rounds": 1, "daily_max": 50, "daily_token_max": 3000}}, cc)
    scc = scopes(pc, 10)
    est = pc.mem._est_tokens(pc.mem.pending[scc[0]]["lines"])
    n_conc = sum(pc.mem._maybe_extract(s_, time.time()) for s_ in scc)
    cc.gate.set()
    await settle(pc)
    check(n_conc == 3000 // est and n_conc < 10, f"并发时 token 上限也不超：每次先按估算（约 {est}）占上，3000 只放 {3000 // est} 个", (n_conc, est))

    # ═════════ 3 失败不扣 ═════════
    print("\n[3 失败（超时、抛错、role=err、没有模型）：退回名额，失败数 +1]")
    for mode, why in (("timeout", "超时"), ("boom", "抛错"), ("err", "role=err")):
        cf = Ctx(mode=mode)
        pf = plugin(None, cf)
        sc = scopes(pf, 1)[0]
        LOG.lines.clear()
        pf.mem._maybe_extract(sc, time.time())
        await settle(pf)
        pp = pf.mem.pending[sc]
        warn = [m for lv, m in LOG.lines if lv == "warning"]
        check(len(cf.calls) == 1 and used(pf) == 0 and pf.mem.store.today()["calls"] == 0 and pf.mem.store.today()["fail"] == 1
              and pp["fails"] == 1 and pp["fail_at"] > 0 and lines_of(pf, sc) == 1,
              f"{why}：名额退回（账本 0、today.calls 0）、失败数 +1、这段留着", (used(pf), pf.mem.store.today(), pp.get("fails")))
        check(warn and "10 分钟后再试，失败不扣次数" in warn[0] and pf.mem.left_today()[0] == 20, f"{why}：日志写「10 分钟后再试，失败不扣次数」，今天还能整理 20 次", warn)
    pn = plugin(None, Ctx())
    sc = scopes(pn, 1)[0]

    async def no_chat(umo):
        return ""

    pn.context.get_current_chat_provider_id = no_chat
    pn.mem._maybe_extract(sc, time.time())
    await settle(pn)
    check(not pn.context.calls and used(pn) == 0 and pn.mem.pending[sc]["fails"] == 1, "没有能用的模型（没配、对话模型也拿不到）：不调、名额退回、算一次失败（退避）")
    # 失败也不占这一小时的名额（fishkit 账本自带的小时窗口退名额时不退：自己记一份，失败时一起退）
    cq = Ctx(mode="boom")
    pq = plugin({"extract": {"every_rounds": 1, "daily_max": 20}}, cq)
    scq = scopes(pq, 8)
    for s_ in scq[:4]:
        pq.mem._maybe_extract(s_, time.time())
        await settle(pq)
    check(len(cq.calls) == 4 and pq.mem.spend_info()["hour_used"] == 0 and used(pq) == 0,
          "失败的 4 次：这一小时的名额也退回（小时上限 5 次一次都没占）", pq.mem.spend_info()["hour_used"])
    cq.mode = "ok"
    for s_ in scq[4:]:
        pq.mem._maybe_extract(s_, time.time())
        await settle(pq)
    check(len(cq.calls) == 8 and used(pq) == 4 and pq.mem.spend_info()["hour_used"] == 4,
          "模型好了：接下来 4 次照常调（失败的不算进每小时 5 次的上限）", (len(cq.calls), pq.mem.spend_info()["hour_used"]))
    # 回退检查：以前是先记次数再调（失败也扣）
    pr = plugin(None, Ctx(mode="boom"))
    sc = scopes(pr, 1)[0]
    orig_refund = pr.mem.ledger.refund
    pr.mem.ledger.refund = lambda *a, **k: None
    pr.mem._maybe_extract(sc, time.time())
    await settle(pr)
    check(used(pr) == 1, "回退检查：不退名额的话，失败一次就扣一次（上面那几条测得出这个毛病）", used(pr))
    pr.mem.ledger.refund = orig_refund

    # ═════════ 4 退避、熔断 ═════════
    print("\n[4 同一个会话退避 10 → 20 → 40 分钟；全局连续失败 5 次熔断 10 分钟]")
    cb = Ctx(mode="boom")
    pb = plugin(None, cb, TMP / "back")
    sc = scopes(pb, 1)[0]
    pb.mem._maybe_extract(sc, time.time())
    await settle(pb)
    waits = []
    for k in range(3):
        pp = pb.mem.pending[sc]
        fa = pp["fail_at"]
        waits.append(round((pb.mem._retry_at(pp) - fa) / 60))
        early = pb.mem._maybe_extract(sc, fa + waits[-1] * 60 - 5)
        if k < 2:
            on_time = pb.mem._maybe_extract(sc, fa + waits[-1] * 60 + 1)
            await settle(pb)
            check(not early and on_time, f"第 {k + 1} 次失败以后：{waits[-1]} 分钟内不再试，到点再试")
    check(waits == [10, 20, 40] and pb.mem.pending[sc]["fails"] == 3, "同一个会话连着失败：退避 10 → 20 → 40 分钟", waits)
    pb.mem._flush_pending_now()
    pb.mem.store.save(force=True)
    pb._closed = True
    pb.mem.store.closed = True
    pb2 = Plugin(TMP / "back", {"extract": {"every_rounds": 1, "daily_max": 20}}, Ctx())
    pb2.mem.progress(sc)
    pp2 = pb2.mem.pending.get(sc) or {}
    check(pp2.get("fails") == 3 and abs(pb2.mem._retry_at(pp2) - (pp2.get("fail_at", 0) + 2400)) < 1e-6 and not pb2.mem._maybe_extract(sc, time.time()),
          "失败次数存在 pending.json 里：重启以后接着退避（不会一重启就马上重试）", pp2)
    check(pb2.mem.progress(sc)["retry_min"] > 30 and "上次整理没成" in pb2.mem.progress_text(sc), "/记忆 我的 的进度：上次整理没成、多少分钟后再试", pb2.mem.progress_text(sc))
    # 熔断
    cz = Ctx(mode="boom")
    pz = plugin(None, cz, TMP / "trip")
    scz = scopes(pz, 7)
    LOG.lines.clear()
    for s_ in scz[:5]:
        pz.mem._maybe_extract(s_, time.time())
        await settle(pz)
    xs = pz.mem._xstate()
    now = time.time()
    check(xs.get("streak") == 5 and xs.get("open_until", 0) > now + 500 and not pz.mem._maybe_extract(scz[5], now) and len(cz.calls) == 5,
          "5 个会话各失败一次（全局连续失败 5 次）：熔断 10 分钟，别的会话攒够了也先不调", xs)
    trip = [m for _, m in LOG.lines if "连续失败" in m]
    check(len(trip) == 1 and "先停 10 分钟" in trip[0] and "不扣次数" in trip[0], "熔断的日志说一声", trip)
    pz.mem._flush_pending_now()
    pz.mem.store.save(force=True)
    pz._closed = True
    pz.mem.store.closed = True
    cz2 = Ctx(mode="ok")
    pz2 = Plugin(TMP / "trip", {"extract": {"every_rounds": 1, "daily_max": 20}}, cz2)
    pz2.mem.progress(scz[5])
    ou = pz2.mem._xstate().get("open_until", 0)
    check(ou > time.time() and not pz2.mem._maybe_extract(scz[5], time.time()) and pz2.mem.progress(scz[5])["breaker_min"] > 5,
          "熔断状态落盘：重启以后还在熔断（不会一重启就接着撞）", pz2.mem._xstate())
    check("连着出错，先停一会儿" in pz2.mem.progress_text(scz[5]), "/记忆 我的 的进度：模型连着出错、先停一会儿", pz2.mem.progress_text(scz[5]))
    later = ou + 1
    first = pz2.mem._maybe_extract(scz[5], later)
    second = pz2.mem._maybe_extract(scz[6], later)
    check(first and not second, "到点自动恢复：先放一个试试（半开），别的会话等它的结果", (first, second))
    LOG.lines.clear()
    await settle(pz2)
    check(pz2.mem._xstate().get("streak") == 0 and pz2.mem._xstate().get("open_until") == 0 and pz2.mem._maybe_extract(scz[6], time.time())
          and "提炼恢复了" in LOG.text(), "试的那一次成了：熔断解除、清零，别的会话接着提炼；日志说一声", pz2.mem._xstate())
    await settle(pz2)
    cz2.mode = "boom"
    more = scopes(pz2, 6, base=8100)
    LOG.lines.clear()
    for s_ in more[:5]:
        pz2.mem._maybe_extract(s_, time.time())
        await settle(pz2)
    check(pz2.mem._xstate().get("streak") == 5 and not [m for _, m in LOG.lines if "连续失败" in m],
          "同一天又熔断一次：照样停，日志不再重复说（每天只说一次，记在存档里）", [m for _, m in LOG.lines if "连续失败" in m])

    # ═════════ 5 选模型 ═════════
    print("\n[5 选模型：填了且在 → 用它；留空 → 对话模型（标黄）；填的找不到了 → 先用对话模型、标出来]")
    cm = Ctx(providers=("cheap",))
    pm = plugin({"extract": {"every_rounds": 1, "daily_max": 20, "provider_id": "cheap"}}, cm)
    pm.mem._maybe_extract(scopes(pm, 1)[0], time.time())
    await settle(pm)
    xs = pm.mem._xstate()
    check(cm.calls == ["cheap"] and xs.get("model") == "cheap" and xs.get("chat_model") is False, "extract.provider_id 填了、模型在：用它，不算对话模型", xs)
    cg = Ctx()
    pg = plugin({"extract": {"every_rounds": 1, "daily_max": 20, "provider_id": "gone"}}, cg)
    pg.mem._maybe_extract(scopes(pg, 1)[0], time.time())
    await settle(pg)
    xs = pg.mem._xstate()
    sp = pg.mem.spend_info()
    check(cg.calls == ["fake"] and xs.get("chat_model") is True and "找不到了" in xs.get("how", "") and sp["chat_model"] and sp["model"] == "fake",
          "填的那个找不到了（删了 / 改名了）：先用对话模型，标出来（体检标黄、面板写黄字）", xs)
    check(pg.mem._caps()[0] == 20, "用对话模型时不自动调低每日上限（老用户多数留空，悄悄减半等于少记一半）")

    # ═════════ 6 扔掉的行、对账、升级、面板 ═════════
    print("\n[6 扔掉的行计数；today.calls 跟账本对得上；升级时补账；面板的花费数据]")
    pd = plugin({"extract": {"every_rounds": 500, "daily_max": 0}})
    LOG.lines.clear()
    for i in range(85):
        pd.mem._record(Ev(AMU, f"第{i}句"), f"第{i}句")
    P = f"napcat:FriendMessage:{AMU}"
    drop_log = [m for _, m in LOG.lines if "最早的开始扔掉了" in m]
    check(lines_of(pd, P) == 80 and pd.mem.store.today()["dropped_lines"] == 5 and len(drop_log) == 1,
          "攒满 80 行以后又来 5 句：最早的 5 句扔掉，计入今天的 dropped_lines（以前悄悄扔），日志说一次", (lines_of(pd, P), pd.mem.store.today().get("dropped_lines")))
    check(pd.mem.snapshot()["today"].get("dropped_lines") == 5 and pd.mem.spend_info()["dropped_lines"] == 5, "面板「今天」里看得到扔掉了几行")
    cs = Ctx(usage={"input_other": 1000, "input_cached": 0, "output": 1000})
    ps = plugin(None, cs)
    for s_ in scopes(ps, 3):
        ps.mem._maybe_extract(s_, time.time())
        await settle(ps)
    sp = ps.mem.spend_info()
    check(sp["calls"] == 3 == sp["booked"] and ps.mem.store.today()["calls"] == used(ps) == 3, "today.calls 跟账本对得上（只算真调成的）", sp)
    check(sp["cost_usd"] == round((3000 * 0.15 + 3000 * 0.6) / 1e6, 4) and sp["week"]["calls"] == 3 and sp["month"]["out"] == 3000
          and sp["tokens"] == {"in": 3000, "hit": 0, "out": 3000} and sp["models"] == {"fake": 3},
          "面板的花费数据：今天的 token、按价格（默认 DeepSeek）折算的钱、按模型分、7 天 / 30 天合计", sp)
    snap = ps.mem.snapshot()
    check(snap.get("spend", {}).get("calls") == 3 and "整理记忆" in snap["spend"]["summary"] and snap.get("store", {}).get("health") == "",
          "面板 state 里带着 spend（花费）和 store（存档状况）", {k: snap.get(k) for k in ("spend", "store")})
    # 升级上来：存档里没有账本、今天已经调过 3 次 → 补进账本，额度不从 0 重新算
    up = TMP / "upgrade"
    up.mkdir()
    old = Plugin(up, {"extract": {"every_rounds": 1, "daily_max": 5}}, Ctx())
    old.mem.store.data.pop("ledger", None)
    old.mem.store.today()["calls"] = 3
    old.mem.store.save(force=True)
    old._closed = True
    old.mem.store.closed = True
    new = Plugin(up, {"extract": {"every_rounds": 1, "daily_max": 5}}, Ctx())
    check(used(new) == 3 and new.mem.left_today()[0] == 2, "升级上来（存档里还没有账本）：今天已经调过的 3 次补进账本，今天还能 2 次", (used(new), new.mem.left_today()))
    # 「今天还能整理 K 次」读账本：正在调的（名额已经占上）也算
    cw = Ctx()
    cw.gate = asyncio.Event()
    pw = plugin({"extract": {"every_rounds": 3, "daily_max": 10}}, cw)
    s1 = scopes(pw, 1, lines=3)[0]
    s2 = scopes(pw, 1, lines=1, base=8500)[0]
    pw.mem._maybe_extract(s1, time.time())
    await asyncio.sleep(0.05)
    check(pw.mem.left_today()[0] == 9 and "今天还能整理 9 次" in pw.mem.progress_text(s2) and pw.mem.store.today()["calls"] == 0,
          "「今天还能整理 K 次」读账本：正在调的那次名额已经占上，算进去（存档里的 today.calls 等调成了才加）", pw.mem.progress_text(s2))
    orig_used = MM.MemoryMod._ledger_used
    MM.MemoryMod._ledger_used = lambda self, now=None: 0
    try:
        stale = pw.mem.left_today()[0]
    finally:
        MM.MemoryMod._ledger_used = orig_used
    check(stale == 10, "回退检查：只看存档里的 today.calls 的话，正在调的那次没算进去（上面那条测得出这个毛病）", stale)
    cw.gate.set()
    await settle(pw)
    lg = LOG.text()
    check(not fk.find_raw_ids(lg), "整份日志里没有 5 位以上的连续数字（token 数用 fmt_count 写）", fk.find_raw_ids(lg)[:5])


asyncio.run(main())
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
