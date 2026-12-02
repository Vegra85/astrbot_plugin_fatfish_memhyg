# -*- coding: utf-8 -*-
"""体检（第 8 批，统一做法三）：/记忆 体检、开机日志、面板 doctor 接口用同一份（AstrBot 这一层：只收集事实；怎么判在 core/checkup.py）。

只读：不调模型、不连外网、不改任何设置（QQ 连没连上只看 aiocqhttp 的连接表，不发请求去问）。
谁能看（统一做法三.1、一.8）：AstrBot 管理员哪里都能用（私聊里看全部）；本群群主 / 群管理员（QQ 给的群身份：原始事件的 sender.role）
在本群能用，只给全局项和本群的；改名片叫「群主」的、别家机器人、私聊里的普通人回一句「体检只给群主、群管理员和 AstrBot 管理员看」。
同一个群（私聊：同一个人）30 秒内只回一次（这次不回 = None）；结果缓存 60 秒（面板「重新检查」带 refresh=1 / force=1 不用缓存）。
什么时候跑：插件加载（initialize，冷启动时平台、模型还没加载：查不到的那几样变「查不了」）和 on_platform_loaded 之后各一次，
只把要处理和建议写进日志（一条一行 + 一行汇总；提示不写成警告；同一项 30 分钟内不重复记）。
v0.3.0（统一做法十.1）：聊天里的那段、一句话状态、开机日志都交给 fishkit 1.2.0 的 check_chat / check_headline / check_log
（9 个插件同一套写法）；规则、汇总、public 还在 core/checkup.py。
十一.2：群里的 /记忆 体检多列 2 条提示（first 的「新手先做」在前）、最后一行写面板在哪；面板 doctor 接口出去之前
modules/web_mod.py 补上每一项的「去改」（fk.check_attach：白名单里的项面板就地改，别的给直达地址 + 点法）。"""

import asyncio
import json
import os
import time
from pathlib import Path

from astrbot.api import logger

from .. import fishkit as fk
from ..core import checkup as CK
from ..core.conf import truthy
from .memory_mod import NOT_APPLICABLE

TAG = "[记忆卫生]"
DISPLAY = "鱼力max · 记忆卫生"
CACHE_SEC = 60.0        # 结果缓存多久
GAP_SEC = 30.0          # 同一个群 30 秒内只回一次
RELOG_SEC = 1800.0      # 开机日志：同一项 30 分钟内不重复记（initialize 和 on_platform_loaded 各跑一次，问题多半一样）
BOOT_DELAY = 2.0        # initialize 之后等几秒再体检（让开机的日志先打完）
PLATFORM_DELAY = 5.0    # 平台加载完（on_platform_loaded，每个平台来一次）之后等几秒（几个平台一起来时只跑一次）
SCOPES_MAX = 30         # 会话覆盖：最多查这次知道的几个会话
PROGRESS_MAX = 20       # 攒着的群：最多列几个
DENY = "体检只给群主、群管理员和 AstrBot 管理员看。"
# 私聊里被拒、AstrBot 管理员里又一个 QQ 号都没有（默认 ["astrbot"]）：多半是装插件的人自己，告诉他下一步（去哪改用 fishkit 的位置表）
DENY_PRIVATE_HINT = ("要在私聊里用：在 WebUI 的" + fk.where_text("astrbot:admins_id") + "里填上你的 QQ 号（私聊发 /sid 能看到号）；"
                     "或者在你当群主的群里发 /记忆 体检、打开" + fk.panel_where(DISPLAY)["text"] + "看最上面那句话。")
SCHEMA_FILE = Path(__file__).resolve().parent.parent / "_conf_schema.json"


def _say(level, msg):
    try:
        getattr(logger, level)(fk.scrub_digits(msg))
    except Exception:  # noqa: BLE001
        pass


class CheckupMod:
    def __init__(self, plugin, *, plugin_name="", version="", plugin_hooks=True):
        self.p = plugin
        self.plugin_name = plugin_name
        self.version = version
        self.plugin_hooks = bool(plugin_hooks)
        self._schema = None
        self._cache = None       # (时刻, 结果)
        self._said = {}          # 30 秒只回一次：键 → 上次回的时刻
        self._logged = {}        # 开机日志：行 → 上次记的时刻
        self.tasks = set()       # 开机 / 平台加载完那两次的任务（terminate 一起取消）
        self._pending_boot = {}  # why → 还没跑的那个任务（几个平台一起加载完：只跑一次）

    # ───────── 收集事实（core/checkup.py 文件头写着每一样的格式）─────────
    def schema(self):
        if self._schema is None:
            try:
                self._schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8-sig"))
            except Exception:  # noqa: BLE001
                self._schema = {}
        return self._schema if isinstance(self._schema, dict) else {}

    @property
    def ctx(self):
        return getattr(self.p, "context", None)

    def _mode(self):
        """standalone / lm / yield / off（不调 lm.check：体检不顺手挂钩子、不多打日志）"""
        mem, lm = self.p.mem, getattr(self.p, "lm", None)
        if not mem.on():
            return "off"
        if lm is not None:
            try:
                if lm.mode() != "ignore" and lm.state.get("found"):
                    return "lm"
                if lm.other_mode() == "guard_only" and lm.others:
                    return "yield"
            except Exception:  # noqa: BLE001
                pass
        return "standalone"

    def _platforms(self):
        qq = []
        insts = list(getattr(getattr(self.ctx, "platform_manager", None), "platform_insts", None) or [])
        for plat in insts:
            try:
                if plat.meta().name != "aiocqhttp":
                    continue
            except Exception:  # noqa: BLE001
                continue
            bot = getattr(plat, "bot", None)
            if bot is None:
                try:
                    bot = plat.get_client()
                except Exception:  # noqa: BLE001
                    bot = None
            d = getattr(bot, "_wsr_api_clients", None)   # aiocqhttp 反向 WebSocket 的连接表（AstrBot 自己也这么读）；拿不到 → 看不出
            qq.append({"connected": bool(d) if hasattr(d, "keys") else None, "n": len(d) if hasattr(d, "keys") else 0})
        try:
            conf = self.ctx.get_config().get("platform")
        except Exception:  # noqa: BLE001
            conf = None
        configured = None
        if isinstance(conf, list):
            configured = [{"type": str(c.get("type") or ""), "enable": c.get("enable", True)} for c in conf if callable(getattr(c, "get", None))]
        return {"qq": qq, "configured": configured}

    def _known_scopes(self):
        mem = self.p.mem
        out = []
        for sc in [f.get("scope") for f in mem.store.facts] + [t.get("scope") for t in mem.store.data["taboos"]] + list(mem.pending):
            sc = str(sc or "")
            if sc and ":" in sc and sc not in out:
                out.append(sc)
                if len(out) >= SCOPES_MAX:
                    break
        return out

    @staticmethod
    def _ai_on(cfg):
        ps = cfg.get("provider_settings") if callable(getattr(cfg, "get", None)) else None
        return not (callable(getattr(ps, "get", None)) and ps.get("enable", True) is False)

    def _sessions(self):
        """4.30 的会话覆盖（一.5 那三个键）：有效配置里单独关了本插件 / 关了 AI / 停用了这个会话。4.29 没有会话覆盖 → None"""
        ctx = self.ctx
        if getattr(ctx, "agent", None) is None:
            return None
        base_ai = self._ai_on(ctx.get_config() or {})
        scopes, hits = self._known_scopes(), []
        for umo in scopes:
            pu = fk.parse_umo(umo)
            try:
                c = ctx.get_config(umo=umo) or {}
                off = self.plugin_name in [str(x) for x in (c.get("disabled_plugins") or [])]
                ps = c.get("platform_settings") or {}
                bl = {str(x).strip() for x in (ps.get("id_blacklist") or [])} if callable(getattr(ps, "get", None)) else set()
                ai_off = base_ai and not self._ai_on(c)
            except Exception:  # noqa: BLE001  这个会话读不到：跳过
                continue
            gid = pu["group_id"]
            black = umo in bl or bool(gid and gid in bl)
            if off or ai_off or black:
                hits.append({"show": self.p.mem.masker.gid(gid) if gid else "", "g": self.p.mem.masker.key("g", gid) if gid else "",
                             "private": not gid, "plugin_off": off, "llm_off": ai_off, "blacklisted": black})
        return {"checked": len(scopes), "hits": hits}

    def _caps(self):
        mem = self.p.mem
        hc = dict(mem.host_caps() or {})
        seen = float(getattr(mem, "stream_seen", 0.0) or 0.0)
        return {
            "temp_part": bool(hc.get("text_part")),
            "web": bool(getattr(self.p, "web_ok", False)),
            "steering": str(hc.get("steering") or mem.steer_mode() or ""),
            "steer_key": bool(hc.get("steer_key")),
            "run_end_reason": bool(hc.get("run_end_reason")),
            "plugin_hooks": self.plugin_hooks,
            "hook_filter": str(hc.get("hook_filter") or ""),
            "stream_seen": (time.time() - seen) if seen else None,
        }

    def _model(self):
        mem, ctx = self.p.mem, self.ctx
        pid = str(mem.sub("extract").get("provider_id") or "").strip()
        pm = getattr(ctx, "provider_manager", None)
        inst = getattr(pm, "inst_map", None) if pm is not None else None
        st = mem._xstate()
        return {"provider_id": pid, "exists": fk.provider_exists(ctx, pid) if pid else None,
                "providers_loaded": (len(inst) > 0) if hasattr(inst, "__len__") else None,
                "last_model": str(st.get("model") or ""), "chat_model": bool(st.get("chat_model")), "how": str(st.get("how") or "")}

    def _store(self):
        mem = self.p.mem
        st, now = mem.store, time.time()
        try:
            mt = os.path.getmtime(st.path) if Path(st.path).exists() else 0.0
        except OSError:
            mt = 0.0
        try:
            broken = len(fk.list_broken(st.path))
        except Exception:  # noqa: BLE001
            broken = 0
        try:
            bks = st.backups()
        except Exception:  # noqa: BLE001
            bks = []
        try:
            writable = os.access(str(Path(st.path).parent), os.W_OK)
        except Exception:  # noqa: BLE001
            writable = None
        hm = ""
        if mt:
            try:
                hm = mem.clock().hm(mt)
            except Exception:  # noqa: BLE001
                hm = ""
        js = getattr(mem, "_pjs", None)
        return {"readonly": bool(st.readonly), "health": st.health(), "broken": broken, "writable": writable,
                "last_write_ago": max(0.0, now - mt) if mt else 0, "last_write_hm": hm,
                "backup": str(bks[0].get("label") or "") if bks else "", "pending_health": js.health() if js is not None else ""}

    def _profiles(self):
        """AstrBot 的每一份配置文件 → [{"name", "cfg"}]（默认那份在前）；拿不到就只看默认配置"""
        out = []
        try:
            acm = getattr(self.ctx, "astrbot_config_mgr", None)
            confs = dict(getattr(acm, "confs", None) or {})
            names = {}
            try:
                for info in acm.get_conf_list():
                    names[str(info.get("id"))] = str(info.get("name") or "")
            except Exception:  # noqa: BLE001
                pass
            for cid, conf in sorted(confs.items(), key=lambda kv: kv[0] != "default"):
                out.append({"name": "默认" if cid == "default" else (names.get(cid) or str(cid)[:8]), "cfg": conf})
        except Exception:  # noqa: BLE001
            out = []
        if not out:
            try:
                out = [{"name": "默认", "cfg": self.ctx.get_config()}]
            except Exception:  # noqa: BLE001
                out = []
        return out

    def _tz_profiles(self):
        """每份配置文件的时区，现在的 UTC 偏移跟本插件的钟比（4.30 按会话用那份配置的时区给模型「现在」；名字不一样、偏移一样的不算）"""
        mine = self.p.mem.tz()
        out = []
        for p in self._profiles():
            cfg = p.get("cfg")
            try:
                name = str((cfg.get("timezone") if callable(getattr(cfg, "get", None)) else "") or "").strip()
            except Exception:  # noqa: BLE001
                name = ""
            same = None
            if name:
                try:
                    off = fk.Clock(override=name).now().utcoffset()
                    same = off is not None and abs(off.total_seconds() / 3600.0 - mine) < 1e-6
                except Exception:  # noqa: BLE001
                    same = None
            out.append({"name": p.get("name") or "", "tz": name, "same": same})
        return out

    def _lm(self):
        lm = self.p.lm
        st = dict(lm.state)
        sub = lm.sub()
        return {"installed": lm.installed(), "found": bool(st.get("found")), "mode": lm.mode(), "version": str(st.get("version") or ""),
                "tier": str(st.get("tier") or ""), "tier_why": str(st.get("tier_why") or ""), "write": bool(st.get("write")),
                "write_why": str(st.get("write_why") or ""), "recall": bool(st.get("recall")), "recall_why": str(st.get("recall_why") or ""),
                "recall_on": truthy(sub.get("recall_fade"), False), "write_on": truthy(sub.get("write_filter"), True),
                "why": str(st.get("why") or "")}

    def _aiguard(self):
        peer = fk.peer(self.ctx, "aiguard")
        return {"installed": peer is not None, "api": callable(getattr(peer, "is_bot", None))}

    def _progress(self, extra=None):
        """攒着还没整理的群（跟 /记忆 我的 为空时同一句：MemoryMod.progress_text）；extra：另外要算的那个群（发指令的）"""
        mem = self.p.mem
        out, now = [], time.time()
        scopes = [sc for sc, p in mem.pending.items() if p.get("lines") and fk.parse_umo(sc)["type"] == "group"][:PROGRESS_MAX]
        if extra and extra not in scopes:
            scopes.append(extra)
        for sc in scopes:
            gid = fk.parse_umo(sc)["group_id"]
            if not gid:
                continue
            p = mem.pending.get(sc) or {}
            out.append({"show": mem.masker.gid(gid), "g": mem.masker.key("g", gid), "rounds": mem._rounds(p) if p else 0,
                        "text": mem.progress_text(sc, "", now, mine=False)})
        return out

    def _pending(self):
        mem = self.p.mem
        sc = [p for p in mem.pending.values() if p.get("lines")]
        return {"scopes": len(sc), "lines": sum(mem._rounds(p) for p in sc)}

    def _today(self):
        d = self.p.mem.store.today()
        lm = d.get("lm") if isinstance(d.get("lm"), dict) else {}
        react = {k: int(d.get(f"react_{k}") or 0) for k in ("correct", "deny", "never", "avoid")}
        return dict(lm), react

    def facts(self, booting=False, here_scope=""):
        """体检要的事实。某一样读不出来 → CK.Err（用到它的那几项变「查不了」）"""

        def safe(fn):
            try:
                return fn()
            except Exception as e:  # noqa: BLE001
                return CK.Err(type(e).__name__)

        mem = self.p.mem
        try:
            lm_today, react = self._today()
        except Exception as e:  # noqa: BLE001
            lm_today = react = CK.Err(type(e).__name__)
        here = ""
        if here_scope:
            gid = fk.parse_umo(here_scope)["group_id"]
            here = mem.masker.key("g", gid) if gid else ""
        lm = getattr(self.p, "lm", None)
        return {
            "plugin": self.plugin_name,
            "name": DISPLAY,
            "version": f"v{self.version}",
            "at": int(time.time()),
            "booting": bool(booting),
            "astrbot": safe(fk.astrbot_version),
            "config": safe(lambda: {k: (dict(v) if isinstance(v, dict) else v) for k, v in dict(self.p.config or {}).items()}),
            "schema": self.schema(),
            "mode": safe(self._mode),
            "platforms": safe(self._platforms),
            "session": safe(self._sessions),
            "caps": safe(self._caps),
            "not_applicable": [(k, w) for k, w in NOT_APPLICABLE],
            "model": safe(self._model),
            "spend": safe(mem.spend_info),
            "store": safe(self._store),
            "tz": safe(mem.tz_info),
            "tz_profiles": safe(self._tz_profiles),
            "profiles": safe(self._profiles),
            "lm": safe(self._lm) if lm is not None else CK.Err("没有 LivingMemory 那一块"),
            "others": safe(lambda: [dict(e) for e in lm.others]) if lm is not None else [],
            "other_mode": safe(lm.other_mode) if lm is not None else "remind",
            "aiguard": safe(self._aiguard),
            "progress": safe(lambda: self._progress(here_scope or None)),
            "here": here,
            "pending": safe(self._pending),
            "lm_today": lm_today,
            "react_today": react,
            "holds": safe(lambda: list(mem.holds.view()["rows"])) if getattr(mem, "holds", None) is not None else [],
        }

    # ───────── 跑、缓存 ─────────
    def report(self, *, force=False, booting=False):
        """体检 → 三.2 的结构。结果缓存 60 秒（force=True 不用缓存）；booting=True（冷启动那一次：平台、模型还没加载）不进缓存"""
        c = self._cache
        if not force and not booting and c and time.time() - c[0] < CACHE_SEC:
            return c[1]
        try:
            rep = CK.run_all(self.facts(booting))
        except Exception as e:  # noqa: BLE001  不该发生（单项出错 run_all 自己兜着）：给一份空的
            _say("warning", fk.clip(f"{TAG} 体检出错（不影响使用）：{e!r}", 200))
            rep = CK.run_all({"plugin": self.plugin_name, "name": DISPLAY, "version": f"v{self.version}", "at": int(time.time())}, checks=())
        if not booting:
            self._cache = (time.time(), rep)
        return rep

    def brief(self):
        """state 里顺带的体检汇总：{error, warn, info, ok, skip, at, headline}（面板外壳的状态块读 doctor 接口；这份给别的地方看）；
        出错 → None"""
        try:
            rep = self.report()
            items = CK.visible(rep.get("items"), all_=True)
            c = fk.check_counts(items)
            return dict(c, at=int(rep.get("at") or 0), headline=CK.scrub(fk.check_headline(c, items)))
        except Exception:  # noqa: BLE001
            return None

    def _gap(self, key, now):
        last = self._said.get(key)
        if last is not None and now - last < GAP_SEC:
            return False
        self._said[key] = now
        if len(self._said) > 2000:
            for k in sorted(self._said, key=self._said.get)[:1000]:
                self._said.pop(k, None)
        return True

    def _admin_qq(self):
        """AstrBot 管理员里有没有数字 QQ 号（默认 admins_id = ["astrbot"]，不是 QQ 号：装完插件在私聊里谁都用不了体检）；读不到 → 当有"""
        try:
            ids = self.ctx.get_config().get("admins_id") or []
        except Exception:  # noqa: BLE001
            return True
        ids = ids if isinstance(ids, (list, tuple)) else [ids]
        return any(str(x).strip().isdigit() and len(str(x).strip()) >= 5 for x in ids)

    def _here_item(self, scope, g):
        """发指令的那个群：攒到哪了（现算）"""
        mem = self.p.mem
        gid = fk.parse_umo(scope)["group_id"]
        show = mem.masker.gid(gid)
        p = mem.pending.get(scope) or {}
        return CK.item(f"own.progress@{g[:6]}", CK.G_OWN, "ok", f"{show}：还没整理的 {mem._rounds(p) if p else 0} 轮",
                       now=CK.clip(mem.progress_text(scope, "", time.time(), mine=False), 120), scope=f"group:{show}", g=g)

    def cmd(self, event):
        """/记忆 体检：只读。→ 回的字 / None（30 秒内这个群已经回过：这次不回）"""
        if getattr(self.p, "_closed", False):
            return None
        mem = self.p.mem
        gid = fk.group_id_of(event)
        uid = fk.sender_id_of(event)
        now = time.time()
        try:
            ok, _key, _label, _rank = fk.authority(event, self.ctx, allow=("astrbot", "owner", "admin"))
        except Exception:  # noqa: BLE001
            ok = False
        if ok and mem.is_other_bot_uid(uid):
            ok = False   # 认 AI 认出来的别家机器人：就算是群管理员也不给
        g = mem.masker.key("g", gid) if gid else ""
        if not ok:
            if not self._gap(("deny", g, uid), now):
                return None
            return DENY + ("\n" + DENY_PRIVATE_HINT if not gid and not self._admin_qq() else "")
        if not self._gap(("doc", g or f"p:{uid}"), now):
            return None
        rep = self.report()
        if gid:
            items = [x for x in CK.visible(rep.get("items"), g=g) if not (str(x.get("id") or "").startswith("own.progress@") and x.get("_g") == g)]
            items.append(self._here_item(fk.umo_of(event), g))
            items.sort(key=CK._rank)
            # 十.1 的聊天格式（fishkit.check_chat）：要处理 / 建议照列（群里最多 6 条），再加最要紧的 2 条提示（first 的「新手先做」在前，
            # 十一.2）；倒数第二行「只读…要改的请 AstrBot 管理员在 WebUI 里改」，最后一行写面板在哪
            return fk.check_chat(dict(rep, items=items), limit=fk.CHECK_CHAT_MAX, panel=bool(getattr(self.p, "web_ok", False)),
                                 tips=2, panel_at=self.panel_at())
        return fk.check_chat(dict(rep, items=CK.visible(rep.get("items"), all_=True)), limit=CK.PRIVATE_MAX,
                             panel=bool(getattr(self.p, "web_ok", False)), tips=2, panel_at=self.panel_at())

    def panel_at(self):
        """「WebUI 左侧「扩展功能」→「记忆卫生面板」」（fishkit.panel_where：9 个插件同一种写法）"""
        return fk.panel_where(DISPLAY, plugin=self.plugin_name)["text"]

    def web(self, force=False):
        """面板状态块和「体检明细」（doctor 接口的 data，十.2）：三.2 的结构（打码，去掉内部字段）+ headline（一句话状态，
        fishkit.check_headline）+ peers（认得 / 装了的同类插件）；要处理 / 建议的项带 faq（README「常见问题」里对应那一条）"""
        rep = self.report(force=force)
        items = CK.visible(rep.get("items"), all_=True)
        return CK.public(rep, items, headline=fk.check_headline(fk.check_counts(items), items))

    # ───────── 开机、平台加载完：只把问题写进日志 ─────────
    def schedule(self, why="开机", delay=BOOT_DELAY, booting=False):
        """起一个任务过 delay 秒体检一次、把问题写进日志（同一个 why 还没跑的那个在，就不再起：几个平台一起加载完只跑一次）"""
        if getattr(self.p, "_closed", False):
            return None
        old = self._pending_boot.get(why)
        if old is not None and not old.done():
            return old
        try:
            t = asyncio.get_running_loop().create_task(self.boot(why, delay=delay, booting=booting))
        except RuntimeError:
            return None
        self.tasks.add(t)
        self._pending_boot[why] = t
        t.add_done_callback(self.tasks.discard)
        return t

    async def boot(self, why="开机", *, delay=0.0, booting=False):
        """体检一次，要处理 / 建议一条一行写进日志（同一项 30 分钟内不重复记；提示不写成警告），最后一行汇总 → 这次的结果（出错 → None）"""
        try:
            if delay:
                await asyncio.sleep(delay)
            if getattr(self.p, "_closed", False):
                return None
            rep = self.report(force=True, booting=booting)
            lines = fk.check_log(rep, cmd=CK.CMD, why=why)
            # 跟 check_log 同一个顺序：一条问题一行。同一项（id + 状态）30 分钟内记过就不再记（「现在」那半句变了也算同一项）
            probs = CK.problems(rep.get("items") or [])
            now = time.time()
            for x, ln in zip(probs, lines[:-1]):
                k = (str(x.get("id") or ""), str(x.get("status") or ""), str(x.get("scope") or ""))
                if now - self._logged.get(k, -1e9) < RELOG_SEC:
                    continue
                self._logged[k] = now
                _say("warning", f"{TAG} {ln}")
            _say("info", f"{TAG} {lines[-1]}")
            return rep
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            _say("warning", fk.clip(f"{TAG} 开机体检出错（不影响使用）：{e!r}", 200))
            return None

    def close(self):
        for t in list(self.tasks):
            t.cancel()
