# -*- coding: utf-8 -*-
"""面板后端（第 9 批，统一做法四；v0.3.0 起照十一加了「这一阵」、面板改配置、体检的「去改」）：五个接口的数据和规矩。
main.py 只注册路由、读请求参数、挡停了的旧实例、兜异常。

接口（路由一律 /{插件名}/xxx；页面 apiGet("xxx") 到 /api/v1/plugins/extensions/{插件名}/xxx，两个版本一样）：
  state  GET   总览 + 记忆第一页（便宜，面板 15 秒轮询一次）：data.facts 是第一页（e2e H 靠它）；
               holds（「这一阵」：fishkit Holds.view()）、seen（选群下拉：fishkit SeenGroups）、hold_cfg（时长档）、
               conf_overridden（面板改过、又被开着的配置弹窗盖回去的：外壳顶上挂一条「再改一次 / 知道了」）
  doctor GET   状态块和「体检明细」（三.2 的结构 + headline + peers，十.2；结果缓存 60 秒，refresh=1 / force=1 重查）；
               出去之前每一项补上「去改」（fk.check_attach，十一.2：白名单里的项面板就地改，别的给复制直达地址 + 点法；不进缓存）
  spend  GET   「花了多少（细账）」（四.5，十.2）：今天 / 7 天 / 30 天、模型、次数 / 上限、token、按价格折算的钱、失败、连续失败先停；
               面板外壳读 brief / rows（use、today_text、paused、tokens_text、d7_text、after_cap、where）/ money / notes；只有数字没有原话
  list   GET   记忆（服务端分页搜索，memhyg-13①）：status / q / page，每页 50 条；q 填完整号码也搜得到，返回里只有打码的
  action POST  {op, …}：op 白名单 OPS，参数不对 → 报错、不改：
               pin、unpin、forget、restore、del_taboo、edit、reveal、recheck（v0.2.x 起就有）；
               set_conf {key, value} / conf_ack {key}（十一.3：只改白名单 CONF_PANEL 里的本插件配置，fishkit ConfEdit 按 schema 校验，
               save_config 不重载插件）；hold {kind, scope, hours | until} / unhold {id}（十一.4「这一阵」：先别记 N 小时）；
               drop_pending {ref, confirm?}（「这段别记」：扔掉还没整理的那一段，不可逆 → 先预览 + 60 秒确认码）；
               raw {id}（改字要的那一条原文：不用开整页的「显示完整号码」，记一行打码的日志）
返回只有两种（两个版本的桥都把 data 拆出来交给页面、把 message 抛给页面）：
  {"status": "ok", "data": …} / {"status": "error", "message": 一句人话}
停用 / 重载过的旧实例一律回「停了」（main.py 先挡）；terminate 时 main.py 把本实例的接口从 registered_web_apis 里拿掉。
打码（统一做法一.2、四.4）：默认只回编码（人#xxxx / 群#xxxx）、名字首字、打码的正文；full=1 才在同一条里带 raw_*
（MemoryMod 记一条不带号码的日志）；reveal 只认发出去过的 ref；选群、「这段别记」的按钮只带 ref（存档里、面板上都没有原号）。
写操作（十一.3，盖过四.6）：本插件的配置只改白名单里的（选模型、体检指着的开关、每天上限），走 AstrBot 自己的 save_config
（两版都不重载插件；配置弹窗开着时在那边点保存会把这里改的盖回去 —— 面板会提示）；AstrBot 自己的设置、号码 / 群号名单、
默认关的花钱开关一律不在面板改，只给「去哪改」。「忘掉」「改字」都能在面板里找回；不可逆的「删禁忌」「这段别记」先回预览和
一个 60 秒有效的确认码，带着确认码再来一次才做。
state 里的 alerts（v0.2.x 面板顶上的提示条；v0.3.0 起面板不画了，同样的事在体检明细里）：LivingMemory 装了却没挂上 / 它带给模型的那段
格式变了 → error（memhyg-01）；别的长期记忆插件 → 提示（memhyg-16）；存档读不了 → error；连续失败先停 → warn。"""

import importlib
import secrets
import time

from .. import fishkit as fk
from ..core import checkup as CK
from ..core import lmhook
from ..core.conf import truthy
from .lm_mod import FMT_CHANGED
from .memory_mod import CLOSED, FAIL_NAME, PENDING_REF

OPS = ("pin", "unpin", "forget", "restore", "del_taboo", "edit", "reveal", "recheck",
       "set_conf", "conf_ack", "hold", "unhold", "drop_pending", "raw")
DISPLAY = "鱼力max · 记忆卫生"
PLUGIN = "astrbot_plugin_fatfish_memhyg"
# 面板能就地改的本插件配置（Mario 12-01，统一做法十一.3）：所有选模型的项、体检 error / warn 指着的单个开关、每天上限（带范围）。
# 号码 / 群号名单（只在这些群里用、另外要防冒充的 QQ 号…）、AstrBot 自己的设置、不可逆的、默认关的花钱开关一律不在面板改。
# 「检测到 LivingMemory 怎么办」：体检「设成了「不管它」：两套一起记」指着它 —— 面板只许改回「当它的卫生层」（CONF_PANEL_ONLY），
# 改成「不管它」会两套一起记、多花钱，去配置页改
CONF_PANEL = {
    "extract.provider_id": {},
    "extract.daily_max": {"min": 0, "max": 10000},
    "extract.daily_token_max": {"min": 0, "max": 10 ** 8},
    "main.enabled": {}, "main.private": {}, "main.group": {},
    "livingmemory.write_filter": {}, "livingmemory.recall_fade": {}, "livingmemory.other_memory": {}, "livingmemory.mode": {},
}
CONF_PANEL_ONLY = {"livingmemory.mode": (("auto",), "改成「不管它」会两套记忆一起记、一起带给模型、一起花钱：要改去插件配置里改（插件卡片上的齿轮）")}
STALE = "页面过期了（插件重载过，或者那一条已经没了）：刷新一下再点"
HOLD_CFG = {"hours": [1, 2, 4, 8, 24, "morning"], "default": 2}   # 「这一阵」的时长档（小时；morning = 到明早 8 点）、默认选哪档
REPO = "https://github.com/Vegra85/astrbot_plugin_fatfish_memhyg"
FOOT = "号码和群名默认打码；面板只给 AstrBot 管理员看"
POLL_SEC = 15
CONFIRM_SEC = 60          # 删禁忌的确认码多久有效
_LETTERS = "abcdefghjkmnpqrstuvwxyz"   # 确认码只用字母（不会凑出长数字）
MODE_NAME = {"standalone": "自己记（没装别的记忆插件）", "lm": "当 LivingMemory 的卫生层", "yield": "装着别的长期记忆插件：停用了重叠的那块",
             "off": "「开启」关着", "no_extract": "整理记忆关着（每天 0 次）"}
TIER_NAME = {"tested": "测过的版本", "untested": "能挂、没测过的版本", "out": "不在能挂的范围"}
SPEND_COLS = ["用途", "用哪个模型", "今天次数 / 上限", "今天 token（输入 / 命中缓存 / 输出）", "估算花费", "7 天", "30 天", "失败 / 连续失败先停"]
USE = "整理记忆"
AFTER_CAP = "到上限以后：今天不再整理记忆，想起、禁忌、防冒充照常；攒着的聊天留到明天"
NO_EXTRA = {"lm": "装着 LivingMemory：整理记忆交给它（它自己的花费在它那边看），本插件只当卫生层",
            "yield": "装着别的长期记忆插件、「装了别的长期记忆插件时」设成了「只留禁忌、防冒充、自助」：本插件不整理记忆、不把记得的事带给模型",
            "off": "「开启 鱼力max · 记忆卫生」关着",
            "no_extract": "整理记忆关着（「每天最多整理几次（花费上限）」填了 0）：只想起以前记的"}
PRICE_NOTE = "钱按配置里的价格折（默认按 DeepSeek，1 美元按 7.2 元算）；价格那三项不在配置页显示了，改过的照样生效。"
FAIL_NOTE = ("失败（超时、接口报错）不扣次数，可超时的那次服务商多半照样收钱：连续失败 5 次先停 10 分钟，又失败就停得更久（最长 6 小时），"
             "一天失败满「每天最多整理几次」就停到明天。")


class WebError(ValueError):
    """参数不对：message 原样回给页面（一句人话）"""


def ok(data):
    return {"status": "ok", "data": data if data is not None else {}}


def err(message):
    return {"status": "error", "message": str(message or "出错了，没做成")}


def wrap(r):
    """MemoryMod.web_action 回的（成功时可能多一个顶层的 note）→ 只有 {status, data} / {status, message}；note 放进 data，
    另抄一份成 msg（面板外壳做完了提示 d.msg）"""
    if not isinstance(r, dict):
        return err("出错了，没做成")
    if r.get("status") != "ok":
        return err(r.get("message"))
    data = r.get("data")
    if isinstance(data, dict) and r.get("note") and "note" not in data:
        data = dict(data, note=r["note"])
    if isinstance(data, dict) and data.get("note") and "msg" not in data:
        data = dict(data, msg=data["note"])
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
        self._codes = {}   # (op, sid / 会话) → (确认码, 到期时刻)：删禁忌、「这段别记」的确认码（只在内存）
        self._conf = None  # fk.ConfEdit（面板改配置）：要 schema，用的时候再建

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
        """standalone 单独用 / lm 当 LivingMemory 的卫生层 / yield 停用了跟别的长期记忆插件重叠的那块 / off 总开关关着 /
        no_extract 单独用但每天 0 次"""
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

    def where(self, ref):
        """ref → 去哪改那一句（fishkit 1.3.0 的位置表；这一版 AstrBot 的点法）"""
        return CK.where_of(ref, self.schema(), self.astrbot())

    # ───────── 面板改本插件配置（统一做法十一.3）─────────
    def confedit(self):
        """fk.ConfEdit：只认 CONF_PANEL 里的键，按 schema 校验，save_config（两版都不重载插件），记下面板改过的（被配置弹窗盖回去时提示）。
        记录存在 memory.json 的 panel_conf 一节"""
        if self._conf is None:
            self._conf = fk.ConfEdit(self.p.config, self.schema(), CONF_PANEL, store=self.p.mem.store,
                                     context=getattr(self.p, "context", None), on_change=self._conf_log)
        return self._conf

    def _conf_log(self, r):
        """面板改了配置：记一笔打码的审计（事件记录 + 日志），体检缓存作废，LivingMemory 那一块马上重新看（挂 / 卸）"""
        p = self.p
        text = f"面板里改了配置「{r.get('label')}」：{r.get('old_text')} → {r.get('new_text')}（save_config，不用重载插件）"
        try:
            p.mem.store.event(CK.scrub(text))
            p.mem.say("info", text)
        except Exception:  # noqa: BLE001
            pass
        ck = getattr(p, "checkup", None)
        if ck is not None:
            ck._cache = None
        lm = getattr(p, "lm", None)
        if lm is not None:
            try:
                lm.check()
            except Exception:  # noqa: BLE001
                pass

    def _set_conf(self, body, full):
        key = str(body.get("key") or "")
        only = CONF_PANEL_ONLY.get(key)
        if only and body.get("value") not in only[0]:
            return err(only[1])
        r = self.confedit().set(key, body.get("value"))
        if not r.get("ok"):
            return err(r.get("msg") or "没改成")
        self.p.save(force=True)   # 「面板改过的」那条记录（panel_conf）跟着落盘：配置弹窗保存、插件重载以后照样比得出来
        data = self.p.snapshot(full=True) if full else self.p.snapshot()
        data["msg"] = r["msg"]
        if r.get("undo"):
            data["undo"] = r["undo"]
        return ok(data)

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
            # 「这一阵」（十一.4）：现在临时生效的（fishkit Holds.view()）、选群下拉（见过的群，重启不空）、时长档；
            # 面板改过、又被开着的配置弹窗盖回去的（顶上挂一条）；面板上写的那几处「去哪改」（fishkit 的位置表）
            "holds": p.mem.holds.view(), "seen": p.mem.seen.view(full=full), "hold_cfg": dict(HOLD_CFG),
            "conf_overridden": self.confedit().overridden(),
            "where": {"enabled": self.where("plugin:main.enabled"), "model": self.where("plugin:extract.provider_id"),
                      "daily_max": self.where("plugin:extract.daily_max"), "panel": fk.panel_where(DISPLAY, plugin=PLUGIN)["text"]},
        })
        return d

    def alerts(self, d, lm, mode):
        """提示条 → [{level: error / warn / tip, text}]（错误在前）。只有插件名、版本、状态和固定的话，没有号码。
        v0.3.0 起面板不画它（同样的事在体检明细里，分级照十.1）；state 里照旧给，老页面、排障时看"""
        out = []
        so = d.get("store") or {}
        if so.get("readonly"):
            out.append(("error", "存档读不了（多半被杀毒 / 同步盘占着）：这次运行只读 —— 不写盘、不整理、不删；占用解除后会自动再读"))
        elif so.get("health"):
            out.append(("warn", "存档：" + str(so["health"])))
        if mode == "off":
            out.append(("warn", "「开启 鱼力max · 记忆卫生」关着：不记、不想起来（/记忆 指令照样能用）"))
        if lm.get("installed"):
            ver = str(lm.get("version") or "?")
            tier = str(lm.get("tier") or "")
            tname = TIER_NAME.get(tier, "")
            if str(lm.get("mode") or "auto") == "ignore":
                out.append(("warn", f"装着 LivingMemory {ver}，设成了「不管它」：两套一起记、一起带给模型、一起花钱"))
            elif lm.get("found"):
                if not lm.get("write_on"):
                    out.append(("warn", f"LivingMemory {ver}：写入前过滤关着 —— 它写进库的总结不洗；本插件自己整理记忆也先停着"))
                elif not lm.get("write") and str(lm.get("write_why") or "") != lmhook.NOT_READY:
                    out.append(("error", f"LivingMemory {ver}（{tname or '版本没认出'}）装着，写入前过滤没挂上（{lm.get('write_why') or '原因不明'}）："
                                         "它写进库的总结不洗；本插件自己整理记忆也先停着（不两套一起记）"))
                if lm.get("recall_on") and not lm.get("recall"):
                    why = str(lm.get("recall_why") or "")
                    if why == FMT_CHANGED:
                        out.append(("error", f"LivingMemory {ver} 带给模型的那段格式变了：召回后按遗忘曲线没在做（那段原样不动）"))
                    else:
                        out.append(("warn", f"LivingMemory {ver}：召回后按遗忘曲线没在做（{why or '原因不明'}）"))
                if tier == "untested" and lm.get("write"):
                    out.append(("tip", f"LivingMemory {ver} 是{tname}：照样挂着；遇到问题先看日志（WebUI 左侧「数据与日志」→「日志」）"))
        others = [e for e in lm.get("others") or () if isinstance(e, dict)]
        if others:
            names = "、".join(fk.clip(e.get("name") or e.get("key"), 16) for e in others[:4]) + (f" 等 {len(others)} 个" if len(others) > 4 else "")
            if lm.get("yielding"):
                out.append(("tip", f"装着别的长期记忆插件（{names}），停用了重叠的那块：本插件不整理记忆、不把记得的事带给模型；"
                                   "禁忌、防冒充、/记忆 照常；它停用 / 卸载以后自动恢复"))
            else:
                offs = "；".join(f"{fk.clip(e.get('name'), 16)}：{fk.clip(e.get('off'), 40)}" for e in others[:2])
                out.append(("warn", f"检测到别的长期记忆插件：{names}（两套会一起带给模型、一起花钱）。想只留一套：去它那边关（{offs}），"
                                    "或者" + self.where("plugin:livingmemory.other_memory") + "选「只留禁忌、防冒充、自助」"))
        sp = d.get("spend") or {}
        if mode == "standalone" and sp.get("breaker_open"):
            out.append(("warn", f"整理记忆用的模型连续失败 {int(sp.get('streak') or 0)} 次，先停一会儿（到点自动再试，失败不扣次数；攒着的聊天留着）"))
        if mode == "standalone" and sp.get("failed_out"):
            out.append(("warn", f"今天整理记忆已经失败了 {int(sp.get('fail_cap') or 0)} 次：今天不再试，攒着的聊天留到明天"
                                "（失败不扣次数，可超时的那几次服务商多半照样收了钱；常超时就换个快的模型）"))
        if mode == "standalone" and sp.get("chat_model"):   # 十.1：没另选便宜模型是「提示」，不亮
            out.append(("tip", "整理记忆用的是对话模型" + (f"「{fk.clip(sp.get('model'), 40)}」" if sp.get("model") else "")
                               + "（往往最贵）：可以在" + self.where("plugin:extract.provider_id") + "选一个便宜、快、不开思考的"))
        rank = {"error": 0, "warn": 1, "tip": 2}
        out.sort(key=lambda x: rank.get(x[0], 3))
        return [{"level": lv, "text": CK.scrub(t)} for lv, t in out]

    # ───────── doctor ─────────
    def doctor(self, force=False):
        """体检明细（doctor 接口、op=recheck）：CheckupMod.web 那一份（缓存 60 秒）+ 每一项的「去改」（十一.2，fk.check_attach：
        白名单里的项面板就地画控件，别的给复制直达地址 + 点法；go 里有现在的值，不进缓存，每次现算）；有选模型的控件时带 models"""
        ck = getattr(self.p, "checkup", None)
        if ck is None:
            raise WebError("体检用不了")
        out = ck.web(force=force)
        pid = str(self.p.mem.sub("extract").get("provider_id") or "")
        out = fk.check_attach(out, schema=self.schema(), plugin=PLUGIN, name=DISPLAY, astrbot=self.astrbot(), conf=self.confedit(),
                              models=fk.model_choices(getattr(self.p, "context", None), value=pid))
        for x in out.get("items") or []:   # 面板只许改成那几档的（CONF_PANEL_ONLY）：下拉里只放那几档
            g = x.get("go") if isinstance(x, dict) else None
            only = CONF_PANEL_ONLY.get(str((g or {}).get("key") or "")) if (g or {}).get("kind") == "conf" else None
            if only and isinstance(g.get("options"), list):
                labels = list(g.get("labels") or g["options"])
                keep = [i for i, o in enumerate(g["options"]) if o in only[0]]
                g["options"] = [g["options"][i] for i in keep]
                g["labels"] = [labels[i] if i < len(labels) else g["options"][n] for n, i in enumerate(keep)]
        return out

    # ───────── spend（统一做法四.5）─────────
    def spend(self, now=None):
        """「花了多少（细账）」→ {mode, head, priced, cols, rows: [每个用途一行], note, notes, where, days, brief, money}。
        只有数字（次数、token、钱），没有原话。面板外壳（十.2）读 brief（状态块第二行最后那一项）、rows 里的 use / today_text / paused /
        tokens_text / d7_text / after_cap / model、money（合计「约 ¥x」）、note（表上面）、notes（表下面的小字）；别的字段老页面、单测用"""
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
        paused = ""
        if sp.get("breaker_open"):
            left = max(0, int((float(sp.get("breaker_until") or 0) - now) // 60) + 1)
            fail.append(f"连续失败先停一会儿：约 {left} 分钟后自动再试")
            try:
                paused = mem.clock().hm(float(sp.get("breaker_until") or 0))
            except Exception:  # noqa: BLE001
                paused = f"约 {left} 分钟后"
        else:
            fail.append("没停")
        if sp.get("failed_out"):
            paused = paused or "明天"
        if sp.get("failed_out"):
            fail.append(f"今天失败满 {c(sp.get('fail_cap', 0))} 次：今天不再试（超时的多半照样收了钱）")
        if sp.get("parse_fail"):
            fail.append(f"今天 {c(sp['parse_fail'])} 次没按格式回（真花了 token，照样算一次）")
        if lf.get("kind"):
            fail.append(f"最近一次失败：{lf.get('name') or FAIL_NAME.get(lf.get('kind'), lf.get('kind'))}（{CK.ago_text(now - float(lf.get('t') or now))}）")
        model = fk.clip(sp.get("model"), 40) if sp.get("model") else "（还没调过）"
        wk = sp.get("week") or {}
        row = {
            "use": USE, "feature": "extract", "model": model, "chat_model": bool(sp.get("chat_model")),
            "today": f"{c(calls)} / {c(cap)}" + (f"（这一小时 {c(sp.get('hour_used', 0))} / {c(sp.get('hourly_max', 0))}）" if cap else ""),
            "tokens": f"{c(tk.get('in', 0))} / {c(tk.get('hit', 0))} / {c(tk.get('out', 0))}" + ("（含按字数估的）" if sp.get("est") else ""),
            "usd": _usd(sp.get("cost_usd"), priced),
            "d7": span(sp.get("week") or {}), "d30": span(sp.get("month") or {}),
            "fail": "；".join(fail),
            "after": AFTER_CAP,
            # 面板外壳（十.2）的四列：今天 次数 / 上限（连续失败先停的写在后面）| 今天 token | 近 7 天次数；下一行小字「到上限以后：……」
            "today_text": f"{c(calls)} / {c(cap)}" if cap else c(calls),
            "paused": paused,
            "tokens_text": f"约 {c(tok)}" + ("（含按字数估的）" if sp.get("est") else ""),
            "d7_text": f"{c(wk.get('calls', 0))} 次",
            "after_cap": AFTER_CAP,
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
        where = [   # 价格那三项不在配置页显示了（十.3）：不再指过去，见 PRICE_NOTE
            {"what": "整理记忆用哪个模型（留空 = 对话模型，往往最贵）", "where": self.where("plugin:extract.provider_id")},
            {"what": "每天最多整理几次", "where": self.where("plugin:extract.daily_max")},
            {"what": "每天最多用多少 token（0 = 不限）", "where": self.where("plugin:extract.daily_token_max")},
        ]
        # 外壳在「花了多少（细账）」每一路下面画 where（十一.5）：模型、每天上限，面板「体检明细」里也能直接改
        row["where"] = (self.where("plugin:extract.provider_id") + "、「" + CK.name_of("extract.daily_max", self.schema())
                        + "」（面板「体检明细」里也能直接改）")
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
        note = NO_EXTRA[mode] + "。" if mode in NO_EXTRA else ""
        notes = [FAIL_NOTE, PRICE_NOTE if priced else "价格都填了 0：只算 token、不折算钱。"]
        usd = float(sp.get("cost_usd") or 0)
        money = fk.money_cny(usd) if priced and usd > 0 else ""
        return {"mode": mode, "mode_name": MODE_NAME.get(mode, mode), "head": head, "priced": priced, "cols": list(SPEND_COLS),
                "rows": [row], "note": note, "notes": notes, "where": where, "days": days, "prices": dict(price),
                # 面板外壳（十.2）：状态块第二行最后那一项「额外调模型 n / 上限 次（约 ¥x）」；本插件默认就会调（整理记忆），所以 off 一直是 False
                "brief": {"calls": calls, "cap": cap, "money": money, "off": False},
                "money": f"约 {money}" if money else ""}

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
        """POST action → {status, data} / {status, message}。op 白名单 OPS。这里做的：recheck（体检「重新检查」）、
        set_conf / conf_ack（面板改配置）、hold / unhold（「这一阵」，存取在 MemoryMod）、drop_pending（「这段别记」，先要确认码）、
        raw（改字要的原文）；删禁忌先要确认码（_taboo_gate）；别的交给 MemoryMod.web_action（参数校验也在那边）"""
        p = self.p
        if getattr(p, "_closed", False):
            return dict(CLOSED)
        if not isinstance(body, dict):
            return err("参数不对：要是一个 JSON 对象（{op, …}）")
        op = body.get("op")
        if not isinstance(op, str) or op not in OPS:
            return err("不认识的操作" + (f"「{fk.clip(op, 12)}」" if isinstance(op, str) and op else "") + f"（能用：{'、'.join(OPS)}）")
        if body.get("full") is not None and not isinstance(body.get("full"), (bool, int, str)):
            return err("参数不对：full 只能是 0 / 1")
        full = truthy(body.get("full"), False)
        if op == "set_conf":   # 面板就地改配置（十一.3：白名单 CONF_PANEL；fk.ConfEdit 按 schema 校验、save_config，不重载插件）
            return self._set_conf(body, full)
        if op == "conf_ack":   # 「被配置弹窗盖回去了」那条：知道了
            self.confedit().ack(body.get("key"))
            p.save(force=True)
            data = p.snapshot(full=True) if full else p.snapshot()
            data["msg"] = "好，这一项不再提示。"
            return ok(data)
        if op in ("hold", "unhold"):   # 「这一阵」（十一.4）：先别记 N 小时 / 撤销
            r = p.mem.web_hold(body) if op == "hold" else p.mem.web_unhold(body)
            if not r.get("ok"):
                return err(r.get("msg"))
            data = p.snapshot(full=True) if full else p.snapshot()
            data["msg"] = r["msg"]
            if r.get("undo"):
                data["undo"] = r["undo"]
            return ok(data)
        if op == "drop_pending":   # 「这段别记」：不可逆 → 先预览 + 确认码
            return self._drop_pending(body, full)
        if op == "raw":   # 改字要的那一条原文（不用开整页的「显示完整号码」）
            r = p.mem.raw_of(body.get("id"))
            return ok(r) if r.get("ok") else err(r.get("msg"))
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

    def _gate(self, key, body, now, what, payload):
        """不可逆的操作先要确认码（统一做法一.4）：第一次（没带 confirm）→ 回预览和一个 CONFIRM_SEC 秒有效的确认码（只有字母）；
        带着对的确认码再来 → None（放行，码作废）；不对 / 过期 → 报错"""
        self._codes = {k: v for k, v in self._codes.items() if v[1] > now}
        code = body.get("confirm")
        if code in (None, ""):
            c = "".join(secrets.choice(_LETTERS) for _ in range(6))
            self._codes[key] = (c, now + CONFIRM_SEC)
            return ok({"confirm": dict(payload, code=c, expires_in=CONFIRM_SEC, what=what)})
        got = self._codes.get(key)
        if not isinstance(code, str) or got is None or got[0] != code:
            return err(f"确认码不对或者过期了（{CONFIRM_SEC} 秒内有效）：再点一次")
        self._codes.pop(key, None)
        return None

    def _drop_pending(self, body, full, now=None):
        """「这段别记」：还没整理的那一段（面板「还没整理的聊天」里的一行，按钮只带 ref）扔掉、不拿去整理。不可逆：
        第一次只回「会扔掉 群#xxxx 还没整理的 N 句」和确认码；带着确认码再来才扔（pending.json 马上写掉）"""
        mem = self.p.mem
        now = time.time() if now is None else float(now)
        ref = body.get("ref")
        if not isinstance(ref, str) or not PENDING_REF.match(ref):
            return err("参数不对：ref 要是面板「还没整理的聊天」里那一行给的")
        scope = mem.pending_scope(ref)
        if scope is None:
            return err("这一段已经没了（整理过了、被清掉了，或者插件重载过）：刷新一下")
        if scope in mem.busy:
            return err("这一段正在整理（调着模型），扔不了：等它整理完再看")
        n, rounds = mem.pending_size(scope)
        where = mem._where_panel(scope)
        what = (f"会扔掉 {where} 还没整理的 {n} 句（{rounds} 轮）：不拿去整理、不会记下来。扔了找不回；已经记下的不动"
                "（要让它这阵子都别记，用最上面「这一阵」的「先别记」）")
        gate = self._gate(("drop_pending", scope), body, now, what, {"op": "drop_pending", "ref": ref})
        if gate is not None:
            return gate
        r = mem.drop_pending(scope)
        if not r.get("ok"):
            return err(r.get("msg"))
        data = self.p.snapshot(full=True) if full else self.p.snapshot()
        data["msg"] = r["msg"]
        return ok(data)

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
