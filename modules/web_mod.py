# -*- coding: utf-8 -*-
"""面板后端（第 9 批，统一做法四）：五个接口的数据和规矩。main.py 只注册路由、读请求参数、挡停了的旧实例、兜异常。

接口（路由一律 /{插件名}/xxx；页面 apiGet("xxx") 到 /api/v1/plugins/extensions/{插件名}/xxx，两个版本一样）：
  state  GET   总览 + 记忆第一页（便宜，面板 15 秒轮询一次）：data.facts 是第一页（e2e H 靠它）
  doctor GET   体检（三.2 的结构 + 「哪里不对」表；结果缓存 60 秒，force=1 重查）
  spend  GET   花费页（四.5）：今天 / 7 天 / 30 天、模型、次数 / 上限、token、按价格折算的钱、失败、熔断；只有数字没有原话
  list   GET   记忆（服务端分页搜索，memhyg-13①）：status / q / page，每页 50 条；q 填完整号码也搜得到，返回里只有打码的
  action POST  {op, …}：op 白名单 OPS（pin、unpin、forget、restore、del_taboo、edit、reveal、recheck），参数不对 → 报错、不改
返回只有两种（两个版本的桥都把 data 拆出来交给页面、把 message 抛给页面）：
  {"status": "ok", "data": …} / {"status": "error", "message": 一句人话}
停用 / 重载过的旧实例一律回「停了」（main.py 先挡）；terminate 时 main.py 把本实例的接口从 registered_web_apis 里拿掉。
打码（统一做法一.2、四.4）：默认只回编码（人#xxxx / 群#xxxx）、名字首字、打码的正文；full=1 才在同一条里带 raw_*
（MemoryMod 记一条不带号码的日志）；reveal 只认发出去过的 ref。
写操作（四.6、一.4）：不改 AstrBot 和插件的配置（改配置会热重载插件，还可能跟配置页互相覆盖），只写「去哪改」；
「忘掉」「改字」都能在面板里找回；不可逆的「删禁忌」先回预览和一个 60 秒有效的确认码，带着确认码再来一次才删。
顶上的提示条（alerts）：LivingMemory 装了却没挂上 / 它的注入格式变了 → 红条（memhyg-01）；别的长期记忆插件 → 提示（memhyg-16）；
存档读不了 → 红条；熔断、对话模型 → 黄条。"""

import importlib
import secrets
import time

from .. import fishkit as fk
from ..core import checkup as CK
from ..core import lmhook
from ..core.conf import truthy
from .lm_mod import FMT_CHANGED
from .memory_mod import CLOSED, FAIL_NAME

OPS = ("pin", "unpin", "forget", "restore", "del_taboo", "edit", "reveal", "recheck")
DISPLAY = "鱼力max · 记忆卫生"
REPO = "https://github.com/Vegra85/astrbot_plugin_fatfish_memhyg"
FOOT = "号码和群名默认打码；面板只给 AstrBot 管理员看"
POLL_SEC = 15
CONFIRM_SEC = 60          # 删禁忌的确认码多久有效
_LETTERS = "abcdefghjkmnpqrstuvwxyz"   # 确认码只用字母（不会凑出长数字）
MODE_NAME = {"standalone": "单独用", "lm": "当 LivingMemory 的卫生层", "yield": "给别的长期记忆插件让路", "off": "总开关关着",
             "no_extract": "提炼关着（每天 0 次）"}
TIER_NAME = {"tested": "测过的版本", "untested": "能挂、没测过的版本", "out": "不在能挂的范围"}
SPEND_COLS = ["用途", "用哪个模型", "今天次数 / 上限", "今天 token（输入 / 命中缓存 / 输出）", "估算花费", "7 天", "30 天", "失败 / 熔断"]
AFTER_CAP = "到上限以后：提炼不做了，想起、禁忌、防冒充照常；攒着的话留到明天"
NO_EXTRA = {"lm": "装着 LivingMemory：提炼交给它（它自己的花费在它那边看），本插件只当卫生层",
            "yield": "给别的长期记忆插件让路：本插件不提炼、不注入事实",
            "off": "本插件总开关关着",
            "no_extract": "提炼关着（配置里每天最多 0 次）：只想起以前记的"}


class WebError(ValueError):
    """参数不对：message 原样回给页面（一句人话）"""


def ok(data):
    return {"status": "ok", "data": data if data is not None else {}}


def err(message):
    return {"status": "error", "message": str(message or "出错了，没做成")}


def wrap(r):
    """MemoryMod.web_action 回的（成功时可能多一个顶层的 note）→ 只有 {status, data} / {status, message}；note 放进 data"""
    if not isinstance(r, dict):
        return err("出错了，没做成")
    if r.get("status") != "ok":
        return err(r.get("message"))
    data = r.get("data")
    if isinstance(data, dict) and r.get("note") and "note" not in data:
        data = dict(data, note=r["note"])
    return ok(data)


def _usd(x, priced=True):
    if not priced:
        return "—（没填价格）"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "—"
    return f"${v:.4f}" if v < 1 else f"${v:.2f}"


class WebMod:
    def __init__(self, plugin, *, plugin_name="", version=""):
        self.p = plugin
        self.plugin_name = plugin_name
        self.version = version
        self._astr = None
        self._codes = {}   # (op, sid) → (确认码, 到期时刻)：删禁忌的确认码（只在内存）

    # ───────── 小工具 ─────────
    def astrbot(self):
        """AstrBot 的版本（统一做法四.7）：先读 astrbot/__init__.py 的 __version__，没有再读 core/config/default.py 的 VERSION；开机读一次"""
        if self._astr is None:
            v = ""
            try:
                v = fk.astrbot_version()
            except Exception:  # noqa: BLE001
                v = ""
            if not v:
                try:
                    v = str(getattr(importlib.import_module("astrbot.core.config.default"), "VERSION", "") or "")
                except Exception:  # noqa: BLE001
                    v = ""
            self._astr = CK.norm_version(v) if v else ""
        return self._astr

    def mode(self):
        """standalone 单独用 / lm 当 LivingMemory 的卫生层 / yield 让路 / off 总开关关着 / no_extract 单独用但每天 0 次"""
        mem, lm = self.p.mem, getattr(self.p, "lm", None)
        if not mem.on():
            return "off"
        try:
            if lm is not None and lm.layer_active():
                return "lm"
            if lm is not None and lm.yielding():
                return "yield"
        except Exception:  # noqa: BLE001
            pass
        cap, _h, _t = mem._caps()
        return "no_extract" if cap <= 0 else "standalone"

    def schema(self):
        ck = getattr(self.p, "checkup", None)
        try:
            return ck.schema() if ck is not None else {}
        except Exception:  # noqa: BLE001
            return {}

    # ───────── state ─────────
    def state(self, full=False):
        """总览（state 接口）：MemoryMod.snapshot（记忆第一页、今天、禁忌、拦下的、最近一次注入…）+ 顶栏要的（版本、AstrBot 版本、
        总开关、在什么模式）+ LivingMemory / 别的记忆插件 + 体检条 + 顶上的提示条"""
        p = self.p
        d = p.mem.snapshot(full=full)
        if d.get("closed"):
            raise WebError(CLOSED["message"])
        lm = p.lm.snapshot() if getattr(p, "lm", None) is not None else {}
        ck = getattr(p, "checkup", None)
        doc = ck.brief() if ck is not None else None
        mode = self.mode()
        d.update({
            "name": DISPLAY, "version": self.version, "astrbot": self.astrbot(), "enabled": p.mem.on(), "standalone": p.mem.standalone(),
            "mode": mode, "mode_name": MODE_NAME.get(mode, mode), "lm": lm, "lm_tier_name": TIER_NAME.get(str(lm.get("tier") or ""), ""),
            "doctor": doc, "alerts": self.alerts(d, lm, mode), "links": {"readme": REPO + "#readme", "issues": REPO + "/issues"},
            "footer": FOOT, "poll_sec": POLL_SEC,
        })
        return d

    def alerts(self, d, lm, mode):
        """顶上的提示条 → [{level: error / warn / tip, text}]（错误在前）。只有插件名、版本、状态和固定的话，没有号码"""
        out = []
        so = d.get("store") or {}
        if so.get("readonly"):
            out.append(("error", "存档读不了（多半被杀毒 / 同步盘占着）：这次运行只读 —— 不写盘、不提炼、不删；占用解除后会自动再读"))
        elif so.get("health"):
            out.append(("warn", "存档：" + str(so["health"])))
        if mode == "off":
            out.append(("warn", "总开关关着：不记、不想起来（/记忆 指令照样能用）"))
        if lm.get("installed"):
            ver = str(lm.get("version") or "?")
            tier = str(lm.get("tier") or "")
            tname = TIER_NAME.get(tier, "")
            if str(lm.get("mode") or "auto") == "ignore":
                out.append(("warn", f"装着 LivingMemory {ver}，设成了「不管它」：两套一起记、一起注入、一起花钱"))
            elif lm.get("found"):
                if not lm.get("write_on"):
                    out.append(("warn", f"LivingMemory {ver}：写入前过滤关着 —— 它写进库的总结不洗；本插件自己的提炼也暂停着"))
                elif not lm.get("write") and str(lm.get("write_why") or "") != lmhook.NOT_READY:
                    out.append(("error", f"LivingMemory {ver}（{tname or '版本没认出'}）装着，写入前过滤没挂上（{lm.get('write_why') or '原因不明'}）："
                                         "它写进库的总结不洗；本插件自己的提炼也暂停着（不两套一起记）"))
                if lm.get("recall_on") and not lm.get("recall"):
                    why = str(lm.get("recall_why") or "")
                    if why == FMT_CHANGED:
                        out.append(("error", f"LivingMemory {ver} 的注入格式变了：召回后按遗忘曲线没在做（它注入的那段原样不动）"))
                    else:
                        out.append(("warn", f"LivingMemory {ver}：召回后按遗忘曲线没在做（{why or '原因不明'}）"))
                if tier == "untested" and lm.get("write"):
                    out.append(("tip", f"LivingMemory {ver} 是{tname}：照样挂着；遇到问题先看日志"))
        others = [e for e in lm.get("others") or () if isinstance(e, dict)]
        if others:
            names = "、".join(fk.clip(e.get("name") or e.get("key"), 16) for e in others[:4]) + (f" 等 {len(others)} 个" if len(others) > 4 else "")
            if lm.get("yielding"):
                out.append(("tip", f"给别的长期记忆插件让路（{names}）：本插件不提炼、不注入记得的事实；禁忌、防冒充、/记忆 照常；它停用 / 卸载以后自动恢复"))
            else:
                offs = "；".join(f"{fk.clip(e.get('name'), 16)}：{fk.clip(e.get('off'), 40)}" for e in others[:2])
                out.append(("warn", f"检测到别的长期记忆插件：{names}（两套会一起注入、一起花钱）。想只留一套：去它那边关（{offs}），"
                                    "或者本插件配置 →「和别的记忆插件一起装」→「装了别的长期记忆插件时」选「只留禁忌、防冒充、自助」"
                                    "（先打开「显示全部分组」）"))
        sp = d.get("spend") or {}
        if mode == "standalone" and sp.get("breaker_open"):
            out.append(("warn", f"提炼模型连续失败 {int(sp.get('streak') or 0)} 次，先停一会儿（到点自动再试，失败不扣次数；攒着的聊天留着）"))
        if mode == "standalone" and sp.get("failed_out"):
            out.append(("warn", f"今天提炼已经失败了 {int(sp.get('fail_cap') or 0)} 次：今天不再试，攒着的聊天留到明天"
                                "（失败不扣次数，可超时的那几次服务商多半照样收了钱；常超时就换个快的模型）"))
        if mode == "standalone" and sp.get("chat_model"):
            out.append(("warn", "提炼在用对话模型" + (f"「{fk.clip(sp.get('model'), 40)}」" if sp.get("model") else "")
                                + "（往往最贵）：建议在本插件配置 → 提炼 → 选一个便宜、快、不开思考的"))
        rank = {"error": 0, "warn": 1, "tip": 2}
        out.sort(key=lambda x: rank.get(x[0], 3))
        return [{"level": lv, "text": CK.scrub(t)} for lv, t in out]

    # ───────── doctor ─────────
    def doctor(self, force=False):
        ck = getattr(self.p, "checkup", None)
        if ck is None:
            raise WebError("体检用不了")
        return ck.web(force=force)

    # ───────── spend（统一做法四.5）─────────
    def spend(self, now=None):
        """花费页 → {mode, head, priced, cols, rows: [每个用途一行], note, where, days}。只有数字（次数、token、钱），没有原话"""
        mem = self.p.mem
        now = time.time() if now is None else float(now)
        sp = mem.spend_info(now)
        mode = self.mode()
        price = sp.get("prices") or {}
        priced = any(float(v or 0) > 0 for v in price.values())
        tk = sp.get("tokens") or {}
        tok = int(tk.get("in", 0)) + int(tk.get("hit", 0)) + int(tk.get("out", 0))
        c = fk.fmt_count
        calls, cap = int(sp.get("calls") or 0), int(sp.get("daily_max") or 0)
        if mode in NO_EXTRA:
            head = "默认不额外调模型：" + NO_EXTRA[mode] + (f"（今天切换之前调过 {c(calls)} 次）" if calls else "")
        elif priced:
            head = f"今天额外花了约 {_usd(sp.get('cost_usd'))}（只算本插件自己调的模型，不含正常回话）"
        else:
            head = f"今天额外用了约 {c(tok)} token（没填价格，只算 token；只算本插件自己调的模型，不含正常回话）"

        def span(s):
            t = int(s.get("in", 0)) + int(s.get("hit", 0)) + int(s.get("out", 0))
            return f"{c(s.get('calls', 0))} 次 · 约 {c(t)} token" + (f" · {_usd(s.get('cost_usd'))}" if priced else "")

        lf = sp.get("last_fail") or {}
        fail = [f"失败 {c(sp.get('fail', 0))} 次（不扣次数）"]
        if sp.get("breaker_open"):
            left = max(0, int((float(sp.get("breaker_until") or 0) - now) // 60) + 1)
            fail.append(f"熔断中：约 {left} 分钟后自动再试")
        else:
            fail.append("没熔断")
        if sp.get("failed_out"):
            fail.append(f"今天失败满 {c(sp.get('fail_cap', 0))} 次：今天不再试（超时的多半照样收了钱）")
        if sp.get("parse_fail"):
            fail.append(f"今天 {c(sp['parse_fail'])} 次没按格式回（真花了 token，照样算一次）")
        if lf.get("kind"):
            fail.append(f"最近一次失败：{lf.get('name') or FAIL_NAME.get(lf.get('kind'), lf.get('kind'))}（{CK.ago_text(now - float(lf.get('t') or now))}）")
        model = fk.clip(sp.get("model"), 40) if sp.get("model") else "（还没调过）"
        row = {
            "use": "提炼", "feature": "extract", "model": model, "chat_model": bool(sp.get("chat_model")),
            "today": f"{c(calls)} / {c(cap)}" + (f"（这一小时 {c(sp.get('hour_used', 0))} / {c(sp.get('hourly_max', 0))}）" if cap else ""),
            "tokens": f"{c(tk.get('in', 0))} / {c(tk.get('hit', 0))} / {c(tk.get('out', 0))}" + ("（含按字数估的）" if sp.get("est") else ""),
            "usd": _usd(sp.get("cost_usd"), priced),
            "d7": span(sp.get("week") or {}), "d30": span(sp.get("month") or {}),
            "fail": "；".join(fail),
            "after": AFTER_CAP,
            "free": mode in NO_EXTRA,
            "token_max": int(sp.get("token_max") or 0),
            # 给单测、以后的页面用的原始数（只有数）
            "n": {"calls": calls, "cap": cap, "left": int(sp.get("left") or 0), "hour_used": int(sp.get("hour_used") or 0),
                  "hourly_max": int(sp.get("hourly_max") or 0), "tokens": {k: int(tk.get(k, 0)) for k in ("in", "hit", "out")},
                  "cost_usd": float(sp.get("cost_usd") or 0), "week": dict(sp.get("week") or {}), "month": dict(sp.get("month") or {}),
                  "fail": int(sp.get("fail") or 0), "breaker_open": bool(sp.get("breaker_open")),
                  "breaker_until": float(sp.get("breaker_until") or 0), "parse_fail": int(sp.get("parse_fail") or 0),
                  "last_fail": {"kind": str(lf.get("kind") or ""), "name": str(lf.get("name") or "")}},
        }
        sch = self.schema()
        where = [
            {"what": "提炼用哪个模型（留空 = 对话模型，往往最贵）", "where": CK.where_of("plugin:extract.provider_id", sch)},
            {"what": "每天最多提炼几次", "where": CK.where_of("plugin:extract.daily_max", sch)},
            {"what": "每天最多用多少 token（0 = 不限）", "where": CK.where_of("plugin:extract.daily_token_max", sch)},
            {"what": "价格（美元 / 百万 token，只用来在这里折算钱）",
             "where": CK.where_many(["extract.price_miss", "extract.price_hit", "extract.price_out"], sch)},
        ]
        days = []
        try:
            for i in range(30):
                day = mem.ledger.day(now - i * 86400)
                b = (mem.ledger.stats(day=day).get("by") or {}).get("extract") or {}
                n = int(b.get("calls") or 0)
                if n:
                    days.append({"day": day[5:] if len(day) >= 10 else day, "calls": n,
                                 "tokens": int(b.get("in", 0)) + int(b.get("hit", 0)) + int(b.get("out", 0)), "fail": int(b.get("fail", 0))})
        except Exception:  # noqa: BLE001
            days = []
        note = ("每天一条汇总、留 30 天，只有数字没有原话。估算花费 = token × 配置里的价格（不一定跟服务商账单一样）；"
                "拿不到 token 数的按字数估（标「估」）。失败（超时、接口报错）不扣次数 —— 可超时的那次请求已经发出去了，服务商多半照样收钱："
                "连续失败 5 次先停 10 分钟，试的又失败就停得更久（20、40 分钟…，最长 6 小时），一天失败满「每天最多提炼几次」就停到明天。")
        if mode in NO_EXTRA:
            note = "设成单独用（不装 LivingMemory 或者设成「不管它」）以后才会调模型提炼。" + note
        return {"mode": mode, "mode_name": MODE_NAME.get(mode, mode), "head": head, "priced": priced, "cols": list(SPEND_COLS),
                "rows": [row], "note": note, "where": where, "days": days, "prices": dict(price)}

    # ───────── list ─────────
    def list_page(self, status=None, q=None, page=None, full=False):
        try:
            d = self.p.mem.list_page(str(status or "active"), str(q or ""), page if page not in (None, "") else 1, full=full)
        except ValueError as e:
            raise WebError(str(e)) from None
        if d.get("closed"):
            raise WebError(CLOSED["message"])
        return d

    # ───────── action ─────────
    def action(self, body):
        """POST action → {status, data} / {status, message}。op 白名单 OPS；recheck（体检「重新检查」）在这里做，
        删禁忌先要确认码（_taboo_gate）；别的交给 MemoryMod.web_action（参数校验也在那边）"""
        p = self.p
        if getattr(p, "_closed", False):
            return dict(CLOSED)
        if not isinstance(body, dict):
            return err("参数不对：要是一个 JSON 对象（{op, …}）")
        op = body.get("op")
        if not isinstance(op, str) or op not in OPS:
            return err("不认识的操作" + (f"「{fk.clip(op, 12)}」" if isinstance(op, str) and op else "") + f"（能用：{'、'.join(OPS)}）")
        full = truthy(body.get("full"), False)
        if op == "recheck":   # 体检「重新检查」：只读（不调模型、不改设置），不用缓存
            try:
                rep = self.doctor(force=True)
            except WebError as e:
                return err(str(e))
            data = p.snapshot(full=True) if full else p.snapshot()
            if isinstance(data, dict):
                data["report"] = rep
            return ok(data)
        if op == "del_taboo":
            gate = self._taboo_gate(body)
            if gate is not None:
                return gate
        return wrap(p.mem.web_action(body))

    def _taboo_gate(self, body, now=None):
        """删禁忌是真删（每日备份里也删，找不回）：第一次只回「会删哪一条」和一个 60 秒有效的确认码；带着确认码（confirm）再来才放行 → None。
        确认码不对 / 过期 → 报错；参数不对 → 报错"""
        mem = self.p.mem
        now = time.time() if now is None else float(now)
        self._codes = {k: v for k, v in self._codes.items() if v[1] > now}
        bad = mem._bad_params("del_taboo", body)
        if bad:
            return err(bad)
        kind, t = mem.store.find_sid(body.get("sid"))
        if kind != "taboo" or t is None:
            return err("没找到这条禁忌（可能已经删了）")
        key = ("del_taboo", str(t.get("sid")))
        code = body.get("confirm")
        if code in (None, ""):
            c = "".join(secrets.choice(_LETTERS) for _ in range(6))
            self._codes[key] = (c, now + CONFIRM_SEC)
            what = (f"会删掉禁忌 #{t.get('sid')}：{mem._mask_who(t.get('who')) or '他'} {mem._taboo_words(t)}"
                    f"（{mem._where_panel(t.get('scope'))}）。删了找不回：每日备份里也删")
            return ok({"confirm": {"op": "del_taboo", "sid": t.get("sid"), "code": c, "expires_in": CONFIRM_SEC, "what": what}})
        got = self._codes.get(key)
        if not isinstance(code, str) or got is None or got[0] != code:
            return err(f"确认码不对或者过期了（{CONFIRM_SEC} 秒内有效）：再点一次「删掉」")
        self._codes.pop(key, None)
        return None
