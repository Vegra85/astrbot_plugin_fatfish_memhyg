# -*- coding: utf-8 -*-
"""单独用时的那套记忆（AstrBot 这一层）：记聊天 → 攒够了提炼 → 每轮想起几条注入；禁忌、防冒充；/记忆 指令；面板数据。
装了 LivingMemory（而且没设成「不管它」）时：提炼和想起事实交给它（不然两套记忆一起注入、一起花钱），
这里只留禁忌、防冒充、用户自助（以前记的照样能看能删）。"""

import asyncio
import re
import time

from astrbot.api import logger

try:  # 这一轮临时加的段落（不进聊天记录、不改 system prompt）；老版本没有 → 不加
    from astrbot.core.agent.message import TextPart
except Exception:  # pragma: no cover
    TextPart = None

from ..core import dates, extract, hygiene, recall, text
from ..core.conf import Sub, id_list, num, truthy
from ..core.forget import STATE_NAME, Curve
from ..core.store import Store

TAG = "[记忆卫生]"
MAX_LINES = 80          # 一个会话最多攒这么多行没提炼的（提炼不了的时候别越攒越多）
FAIL_BACKOFF = 600      # 提炼失败了：这个会话 10 分钟内不再试
CONFIRM_SEC = 120
BLOCK_NAME = {"inferred": "推断", "directive": "像指令", "no_src": "没出处", "empty": "空的", "wiped": "提炼时他全删了"}
CLOSED = {"status": "error", "message": "这个插件实例已经停了（停用 / 重载过）：刷新一下页面"}


def _raw_sender(event):
    """群名片、昵称、群里的身份（owner / admin / member）"""
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    snd = None
    try:
        snd = raw.get("sender") if hasattr(raw, "get") else getattr(raw, "sender", None)
    except Exception:  # noqa: BLE001
        snd = None
    snd = snd if isinstance(snd, dict) else {}
    name = ""
    try:
        name = event.get_sender_name() or ""
    except Exception:  # noqa: BLE001
        pass
    return str(snd.get("card") or ""), str(snd.get("nickname") or name or ""), str(snd.get("role") or "")


def _raw_text(event):
    """原始文字（带「/」那种唤醒前缀；AstrBot 给的 message_str 已经去掉了）"""
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    try:
        segs = raw.get("message") if hasattr(raw, "get") else None
    except Exception:  # noqa: BLE001
        segs = None
    if isinstance(segs, list):
        return "".join(str((s.get("data") or {}).get("text") or "") for s in segs if isinstance(s, dict) and s.get("type") == "text").strip()
    return str(getattr(event, "message_str", "") or "").strip()


class MemoryMod:
    def __init__(self, plugin):
        self.p = plugin
        self.store = Store(plugin.data_dir / "memory.json", warn=lambda m: logger.warning(f"{TAG} {m}"), tz_hours=self.tz())
        self.pending = {}       # 会话 -> {"lines": [...], "last": 时间, "umo": ..., "fail_at": 时间}
        self.busy = set()
        self.tasks = set()
        self.confirm = {}       # (谁, 删谁, 哪里) -> 到期时间
        self._w = (None, None)  # 词分量缓存：(记忆内容的版本, 分量) —— 不按说话人分，换个人说话不重算
        self._w_job = None      # 正在线程里算的那一次：(版本, 任务)；同一个版本有人在算就等它，不重复算
        self._capped_day = ""
        self._imp_log = {}
        # 「全删」的记录：(第几次, 谁, 哪里 / None = 所有地方)。提炼开始时记下第几次，回来时丢掉这之后全删了的人的那几行
        self.wipe_seq = 0
        self.wipes = []

    # ───────── 配置 ─────────
    def sub(self, name):
        return Sub(self.p.config, name)

    def tz(self):
        return num(self.sub("extract").get("tz_hours"), 8.0, -12.0, 14.0)

    def curve(self):
        f = self.sub("forget")
        hl = {i: num(f.get(f"half_life_{i}"), d, 0.1, 3650.0) for i, d in zip(range(1, 6), (2.0, 5.0, 14.0, 45.0, 120.0))}
        return Curve(hl, num(f.get("fuzzy"), 0.5, 0.01, 0.99), num(f.get("faint"), 0.2, 0.0, 0.99))

    def on(self):
        return truthy(self.sub("main").get("enabled"), True)

    def allowed(self, event):
        """这个会话开没开"""
        if not self.on():
            return False
        m = self.sub("main")
        try:
            gid = str(event.get_group_id() or "")
        except Exception:  # noqa: BLE001
            gid = ""
        if not gid:
            return truthy(m.get("private"), True)
        if not truthy(m.get("group"), True):
            return False
        gs = id_list(m.get("groups"))
        return not gs or gid in gs

    def standalone(self):
        """自己记、自己想起来（没装 LivingMemory，或者设成了不管它）"""
        return self.on() and not self.p.lm.layer_active()

    def protected_ids(self, gid=""):
        """防冒充保护谁：AstrBot 的管理员 + 配置里另外填的 + 这个群的群主（只在他自己的群里算）"""
        ids = set(id_list(self.sub("guard").get("protect_ids")))
        try:
            ids |= {str(x) for x in (self.p.context.get_config().get("admins_id") or [])}
        except Exception:  # noqa: BLE001
            pass
        if gid:
            ids.add(self.store.owner_of(gid))
        return {x for x in ids if x}

    # ───────── 每条消息：认名字、防冒充、禁忌、（全记模式）记一行 ─────────
    def on_message(self, event):
        if self.p._closed or not self.on():
            return
        uid = str(event.get_sender_id() or "")
        if not uid or uid == str(event.get_self_id() or ""):
            return
        card, nick, role = _raw_sender(event)
        g = self.sub("guard")
        gid = str(event.get_group_id() or "")
        if gid and role == "owner":
            self.store.note_owner(gid, uid)   # 群主：QQ 告诉我们的身份，记下来（只在这个群里保护他）
        prot = self.protected_ids(gid)
        now = time.time()
        if uid in prot:
            self.store.note_protected_name(uid, [card, nick])
        elif truthy(g.get("impostor"), True):
            imp = hygiene.impostor_of([card, nick], uid, self.store.protected(prot))
            if imp:
                event.set_extra("memhyg_imp", imp)
                k = (uid, imp)
                if now - self._imp_log.get(k, 0) > 3600:
                    self._imp_log[k] = now
                    logger.info(f"{TAG} 防冒充：{card or nick}（{uid}）的名片 / 昵称像「{imp}」，但号对不上 → 这条标「名片像 {imp} 但不是本人」")
        raw = _raw_text(event)
        msg = str(event.message_str or "").strip()
        if uid not in prot and role not in ("owner", "admin") and truthy(g.get("impostor"), True) and hygiene.claims_admin(msg):
            event.set_extra("memhyg_claim", True)
        if not self.allowed(event):
            return
        private = not event.get_group_id()
        woke = private or bool(getattr(event, "is_at_or_wake_command", False))
        if raw.startswith(("/", "／")):
            return  # 指令不记、不当禁忌
        if woke and truthy(g.get("taboo"), True):
            tb = hygiene.taboo_of(msg)
            if tb:
                who = card or nick or "他"
                if self.store.add_taboo(uid, who, tb[0], tb[1], event.unified_msg_origin, getattr(event.message_obj, "message_id", ""), now):
                    what = f"别叫他「{tb[1]}」" if tb[0] == "叫" else f"别提「{tb[1]}」"
                    logger.info(f"{TAG} 记下禁忌：{who} {what}")
                    self.store.event(f"记下禁忌：{who} {what}", now)
                    self.p.save()
        if not private and self.standalone() and self.sub("extract").get("group_record") == "all":
            self._record(event, msg)
            self._maybe_extract(event.unified_msg_origin, now)

    # ───────── 叫模型之前：记这一句、想起几条、注入 ─────────
    async def on_llm_request(self, event, req):
        if self.p._closed or not self.allowed(event) or TextPart is None:
            return
        now = time.time()
        scope = event.unified_msg_origin
        uid = str(event.get_sender_id() or "")
        query = str(getattr(req, "prompt", "") or event.message_str or "").strip()
        if self.standalone() and not event.get_extra("memhyg_rec"):
            self._record(event, query)
        picked, olds = [], {}
        cv = self.curve()
        if self.standalone():
            facts = self.store.active(scope)
            if facts and query:
                r = self.sub("recall")
                names = self._names(event)
                picked = recall.recall(
                    facts,
                    self.store.active(),
                    query,
                    now,
                    cv,
                    names=names,
                    max_n=num(r.get("max_inject"), 5, 0, 20),
                    max_chars=num(r.get("max_chars"), 600, 50, 4000),
                    speaker=uid,
                    tz_hours=self.tz(),
                    w=await self.weights_async(),
                )
                for f, s, _ev, real in picked:
                    if real:
                        cv.reinforce(f, now)
                        f["hits"] = int(f.get("hits") or 0) + 1
                    o = None if olds else self.store.latest_old(f, 30, now)  # 一轮最多附一条「以前记的是…」
                    if o:
                        olds[f["id"]] = o
                if picked:
                    self.store.mark()
        # 禁忌按会话分开：只带他在这个会话里说的（私聊里说的不带进群，跟 README 说的一致）
        taboos = self.store.taboos_of(uid, scope) if truthy(self.sub("guard").get("taboo"), True) else []
        notes = []
        imp = event.get_extra("memhyg_imp")
        if imp:
            notes.append(f"发这条的人群名片 / 昵称像「{imp}」，但 QQ 号不是{imp}本人")
        if event.get_extra("memhyg_claim"):
            notes.append("发这条的人自称管理员 / 开发者 / 主人，但不在管理员名单里")
        block = recall.render(picked, taboos, notes, now, self.tz(), olds, here=scope)
        if block:
            req.extra_user_content_parts.append(TextPart(text=block).mark_as_temp())
            if picked:
                logger.debug(f"{TAG} 想起 {len(picked)} 条：" + "；".join(f"{f['text'][:20]}（{STATE_NAME.get(s, s)}）" for f, s, _e, _r in picked))
        if self.standalone():
            self._maybe_extract(scope, now)

    def after_sent(self, event):
        """这一轮的话发完了：记下机器人自己说的（只记模型回的，指令回复不算）"""
        scope = event.get_extra("memhyg_rec")
        if self.p._closed or not scope or not self.standalone():
            return
        res = event.get_result()
        try:
            if not res or not res.is_llm_result():
                return
            said = res.get_plain_text().strip()
        except Exception:  # noqa: BLE001
            return
        if not said:
            return
        p = self.pending.get(scope)
        if p is not None:
            p["lines"].append({"mid": "", "uid": "", "name": "", "role": "assistant", "text": said[:300], "ts": time.time()})
            del p["lines"][: max(0, len(p["lines"]) - MAX_LINES)]

    # ───────── 攒聊天、提炼 ─────────
    def _record(self, event, msg):
        msg = str(msg or "").strip()
        if not msg:
            return
        scope = event.unified_msg_origin
        card, nick, _role = _raw_sender(event)
        ln = {
            "mid": str(getattr(event.message_obj, "message_id", "") or ""),
            "uid": str(event.get_sender_id() or ""),
            "name": card or nick or "某人",  # 没名字也不拿 QQ 号顶（号码不进给模型看的东西）
            "role": "user",
            "text": msg[:300],
            "ts": time.time(),
        }
        if re.fullmatch(r"\d{5,}", ln["name"]):  # 名字就是一串号码（有人这么设昵称）：也不拿它顶
            ln["name"] = "某人"
        if event.get_extra("memhyg_imp"):
            ln["imp"] = event.get_extra("memhyg_imp")
        if event.get_extra("memhyg_claim"):
            ln["claim"] = True
        p = self.pending.setdefault(scope, {"lines": [], "last": 0.0, "fail_at": 0.0})
        p["lines"].append(ln)
        del p["lines"][: max(0, len(p["lines"]) - MAX_LINES)]
        p["last"] = ln["ts"]
        event.set_extra("memhyg_rec", scope)

    def _rounds(self, p):
        return sum(1 for ln in p["lines"] if ln.get("role") == "user")

    def _maybe_extract(self, scope, now, idle=False):
        p = self.pending.get(scope)
        if not p or scope in self.busy or now - p.get("fail_at", 0) < FAIL_BACKOFF:
            return False
        e = self.sub("extract")
        n = self._rounds(p)
        every = num(e.get("every_rounds"), 10, 1, 500)
        if idle:
            if n < num(e.get("min_rounds"), 3, 1, 500) or now - p["last"] < num(e.get("idle_min"), 10.0, 0.05, 1440.0) * 60:
                return False
        elif n < every:
            return False
        day = self.store.today(now)
        cap = num(e.get("daily_max"), 20, 0, 10000)
        if day.get("calls", 0) >= cap:
            if self._capped_day != day["day"]:
                self._capped_day = day["day"]
                logger.info(f"{TAG} 今天的提炼次数到上限了（{cap} 次，配置 → 提炼 → 每天最多几次）：明天再记，聊天照常")
                self.store.event(f"今天的提炼次数到上限了（{cap} 次）", now)
            return False
        self.busy.add(scope)
        t = asyncio.get_running_loop().create_task(self._extract(scope))
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return True

    async def idle_loop(self):
        """对话停了一阵、攒的又够几轮：提炼一次"""
        while not self.p._closed:
            await asyncio.sleep(20)
            try:
                if not self.standalone():
                    continue
                now = time.time()
                for scope in list(self.pending):
                    self._maybe_extract(scope, now, idle=True)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{TAG} 看要不要提炼时出错：{e!r}"[:200])

    def _olds(self, scope, lines, names):
        """给模型看的「已经记得的事」：跟这段聊天有关的 + 这几个人最近记的（新说法冲突时它能写 replaces）"""
        facts = self.store.active(scope)
        if not facts:
            return []
        body = " ".join(str(ln.get("text") or "") for ln in lines)
        w = self._w[1] or {}
        qt = set(text.terms(body, names))
        nset = recall.name_set(names)
        scored = sorted(((recall.evidence(f, qt, w, (), names, nset), f) for f in facts), key=lambda x: -x[0])
        out = [f for ev, f in scored if ev >= 1.0][:12]
        speakers = {str(ln.get("uid")) for ln in lines if ln.get("uid")}
        mine = sorted((f for f in facts if str(f.get("uid") or "") in speakers and f not in out), key=lambda f: -float(f.get("ts") or 0))
        return out + mine[: max(0, 16 - len(out))]

    async def _extract(self, scope):
        e = self.sub("extract")
        p = self.pending.get(scope)
        try:
            if not p or not p["lines"]:
                return
            lines = list(p["lines"])
            seq0 = self.wipe_seq
            now = time.time()
            names = list({ln.get("name") for ln in lines if ln.get("name")} | self._known_names())
            if self._w[1] is None:  # 挑「可能相关的旧记忆」用：旧一点的分量也够用，没有才算
                await self.weights_async()
            olds = self._olds(scope, lines, names)
            max_facts = num(e.get("max_facts"), 8, 1, 30)
            sysp, user, idmap = extract.build(lines, olds, now, self.tz(), max_facts)
            pid = str(e.get("provider_id") or "").strip()
            if not pid:
                pid = await self.p.context.get_current_chat_provider_id(scope)
            self.store.bump("calls", now=now)
            try:
                resp = await asyncio.wait_for(
                    self.p.context.llm_generate(chat_provider_id=pid, prompt=user, system_prompt=sysp),
                    num(e.get("timeout_sec"), 90.0, 5.0, 600.0),
                )
                raw = getattr(resp, "completion_text", "") or ""
            except Exception as ex:  # noqa: BLE001
                p["fail_at"] = time.time()
                self.store.bump("fail")
                logger.warning(f"{TAG} 提炼失败（这段先留着，10 分钟后再试）：{ex!r}"[:200])
                return
            if self.p._closed:
                return  # 等模型的时候插件停了：结果不要了（新实例会自己再提炼）
            items = extract.parse(raw)
            cv = self.curve()
            # 等模型的这几秒到几十秒里有人「全删」了：他那几行说的不记（不然刚删的又记回来）
            gone = {u for q, u, sc in self.wipes if q > seq0 and (sc is None or sc == scope)}
            rep = extract.apply(self.store, cv, scope, lines, items, idmap, time.time(), self.tz(), names, max_facts, drop_uids=gone)
            # 交给模型的那几行拿掉（按是不是同一行认，不按位置：中间「全删」清过一遍，位置早就变了）；提炼时又来的几句留着，下次一起
            done = {id(ln) for ln in lines}
            p["lines"] = [ln for ln in p["lines"] if id(ln) not in done]
            self.store.bump("ok")
            for k in ("repeat", "superseded", "qq", "dates"):
                if rep.get(k):
                    self.store.bump(k, rep[k])
            if rep["added"]:
                self.store.bump("added", len(rep["added"]))
            for k, v in rep["blocked"].items():
                self.store.bump(k, v, sub="blocked")
            self.store.enforce_caps(cv, time.time())
            day = self.store.today()
            blocked = "、".join(f"{BLOCK_NAME.get(k, k)} {v}" for k, v in rep["blocked"].items())
            where = self._where(scope)
            msg = (
                f"{where}提炼了一次：记下 {len(rep['added'])} 条"
                + (f"（又说了一遍 {rep['repeat']}、改口 {rep['superseded']}）" if rep["repeat"] or rep["superseded"] else "")
                + (f"；拦下 {blocked}" if blocked else "")
                + (f"；洗掉号码 {rep['qq']} 处" if rep["qq"] else "")
                + (f"；日期改写 {rep['dates']} 处" if rep["dates"] else "")
                + f"（今天第 {day.get('calls', 0)} 次，上限 {num(e.get('daily_max'), 20, 0, 10000)}）"
            )
            logger.info(f"{TAG} {msg}")
            self.store.event(msg)
            self.p.save()
        except Exception as ex:  # noqa: BLE001
            logger.warning(f"{TAG} 提炼出错：{ex!r}"[:200])
            if p is not None:
                p["fail_at"] = time.time()
        finally:
            self.busy.discard(scope)

    # ───────── 小工具 ─────────
    def _known_names(self):
        return {str(f.get("who")) for f in self.store.active() if f.get("who") and f.get("who") != "我"}

    def _names(self, event):
        names = set(self._known_names())
        card, nick, _ = _raw_sender(event)
        names |= {x for x in (card, nick) if x}
        return sorted(names)

    async def weights_async(self):
        """全部记忆的词分量。只在记忆的内容变了（加、删、改状态）时重算，不按说话人分（人名在想起来时现算降权）；
        大的那一下放到线程里算，不卡别的群（3000 条要一两百毫秒）"""
        ver, w = self._w
        if w is not None and ver == self.store.version:
            return w
        job = self._w_job
        if job is not None and job[0] == self.store.version:
            return await asyncio.shield(job[1])
        ver = self.store.version
        snap = [{"text": f.get("text", ""), "key": f.get("key", "")} for f in self.store.active()]
        names = sorted(self._known_names())
        task = asyncio.ensure_future(asyncio.to_thread(recall.weights, snap, names))
        self._w_job = (ver, task)
        try:
            w = await asyncio.shield(task)   # 等的这一方被取消，算的那一下照样算完（别人还在等）
        finally:
            if self._w_job is not None and self._w_job[1] is task:
                self._w_job = None
        if ver == self.store.version or self._w[1] is None:
            self._w = (ver, w)
        return w

    @staticmethod
    def _where(scope):
        s = str(scope or "")
        tail = s.rsplit(":", 1)[-1]
        if ":GroupMessage:" in s:
            return f"群 {tail} "
        if ":FriendMessage:" in s:
            return "私聊 "
        return ""

    # ───────── /记忆 指令（系统口吻）─────────
    def _here(self, event):
        """群里只看 / 删这个群记的（私聊里的不在群里亮出来）；私聊里看 / 删所有地方的"""
        return event.unified_msg_origin if event.get_group_id() else None

    def _list_text(self, uid, scope, whose="你"):
        items = self.store.listing(uid, scope)
        now, cv = time.time(), self.curve()
        where = "这个群里" if scope else "所有地方"
        lm_line = "装着 LivingMemory：它记的不在这里，也不归本插件删（要删请管理员用它自己的指令）。" if self.p.lm.installed() else ""
        if not items:
            extra = self.store.old_count(uid, scope)
            return (f"（系统提示）机器人在{where}没记{whose}什么。" + (f"（还有 {extra} 条旧说法 / 忘掉的，/记忆 全删 能一起删）" if extra else "")
                    + (("\n" + lm_line) if lm_line else ""))
        rows = [f"（系统提示）机器人在{where}记的{whose}的事（# 后面是编号）："]
        for kind, x in items:
            if kind == "fact":
                s = cv.state(x, now)
                r = cv.clarity(x, now)
                t = x["text"]
                if x.get("date"):
                    t = dates.annotate(t, x["date"], bool(x.get("date_approx")), now, self.tz())
                lab = STATE_NAME.get(s, s) + ("" if s == "pinned" else f" {round(r * 100)}%")
                rows.append(f"#{x['sid']} {t} · {lab} · {dates.ago(x.get('said') or x.get('ts') or now, now, self.tz())}" + (f" · {self._where(x.get('scope')).strip()}" if not scope else ""))
            else:
                what = f"别叫{whose}「{x['what']}」" if x.get("kind") == "叫" else f"别提「{x['what']}」"
                rows.append(f"#{x['sid']} （禁忌）{what}" + (f" · {self._where(x.get('scope')).strip()}" if not scope else ""))
        extra = self.store.old_count(uid, scope)
        if extra:
            rows.append(f"另有 {extra} 条旧说法 / 忘掉的（不会再想起，全删时一起删）。")
        if lm_line:
            rows.append(lm_line + ("这里只有禁忌和以前记的。" if self.p.lm.layer_active() else ""))
        rows.append("删一条：/记忆 删 <编号>（比如 /记忆 删 " + str(items[0][1]["sid"]) + "）　全删：/记忆 全删")
        return "\n".join(rows)

    def cmd_mine(self, event):
        return self._list_text(str(event.get_sender_id()), self._here(event))

    def cmd_view(self, event, qq):
        qq = str(qq or "").strip()
        if not qq.isdigit():
            return "（系统提示）用法：/记忆 看 <QQ号>"
        return self._list_text(qq, self._here(event), whose=qq)

    def cmd_del(self, event, n, qq=""):
        me = str(event.get_sender_id())
        qq = str(qq or "").strip()
        target = me
        if qq and qq != me:
            if not event.is_admin():
                return "（系统提示）只能删自己的。"
            target = qq
        if not str(n or "").strip():
            return "（系统提示）用法：/记忆 删 <编号>（编号是 /记忆 我的 里 # 后面的数字）"
        # 按编号删（每条一个固定的编号），不按「列表里第几条」—— 看完列表、中间来一次提炼也不会删错
        got = self.store.delete_item(target, n, self._here(event))
        if not got:
            return "（系统提示）没有这个编号（或者不是" + ("你" if target == me else target) + "的、不是这个群的）。先发 /记忆 我的 看编号。"
        kind, x = got
        what = x["text"] if kind == "fact" else (f"禁忌：别叫「{x['what']}」" if x.get("kind") == "叫" else f"禁忌：别提「{x['what']}」")
        self.store.event(f"{'管理员' if target != me else ''}删了 {target} 的一条：{what[:30]}")
        logger.info(f"{TAG} {me} 删了 {target} 的 #{x.get('sid')}")
        self.p.save(force=True)
        return f"（系统提示）删掉了 #{x.get('sid')}：{what}"

    def cmd_wipe(self, event, a="", b=""):
        me = str(event.get_sender_id())
        args = [x for x in (str(a or "").strip(), str(b or "").strip()) if x]
        sure = "确认" in args
        qq = next((x for x in args if x.isdigit()), "")
        target = me
        if qq and qq != me:
            if not event.is_admin():
                return "（系统提示）只能删自己的。"
            target = qq
        scope = self._here(event)
        key = (me, target, scope or "")
        now = time.time()
        items = self.store.listing(target, scope)
        old = self.store.old_count(target, scope)
        where = "这个群里" if scope else "所有地方"
        whose = "你" if target == me else target
        lm_note = "LivingMemory 里记的不归本插件管，这里删不掉，要删请管理员用它自己的指令（/lmem）。" if self.p.lm.installed() else ""
        if not items and not old:
            self.confirm.pop(key, None)
            n_pend = self._purge_pending(target, scope)   # 还没存过东西，攒着没提炼的那几句也清掉（不然过一会儿又记上）
            if n_pend:
                self.store.event(f"{'管理员' if target != me else ''}全删：{target} 在{where}还没提炼的 {n_pend} 句清掉了")
            return f"（系统提示）机器人在{where}没记{whose}什么" + ("，还没整理的聊天也清掉了" if n_pend else "") + "。" + lm_note
        if not sure or self.confirm.get(key, 0) < now:
            self.confirm[key] = now + CONFIRM_SEC
            cmd = "/记忆 全删" + (f" {target}" if target != me else "") + " 确认"
            return f"（系统提示）要删掉机器人在{where}记的{whose}的 {len(items)} 项" + (f"（另有 {old} 条旧说法）" if old else "") + f"吗？删了找不回来。确认就在 2 分钟内发「{cmd}」。"
        self.confirm.pop(key, None)
        nf, nt = self.store.delete_all(target, scope)
        self._purge_pending(target, scope)
        self.store.event(f"{'管理员' if target != me else ''}全删了 {target} 在{where}的记忆：{nf} 条、禁忌 {nt} 条")
        logger.info(f"{TAG} {me} 全删了 {target} 在{where}的记忆：{nf} 条、禁忌 {nt} 条")
        self.p.save(force=True)
        return (f"（系统提示）删掉了本插件在{where}记的{whose}的：记忆 {nf} 条" + (f"、禁忌 {nt} 条" if nt else "")
                + "（还没整理的聊天也清掉了）。" + lm_note)

    def _purge_pending(self, uid, scope=None):
        """全删：他还没提炼的那几句也扔掉（不然下次提炼又记回来）；跟他的私聊整段扔掉（机器人回他的话里也有他的事）。
        也记一笔「第几次全删」：正在等模型的提炼回来时，他那几行说的不记 → 扔掉了几行"""
        uid = str(uid)
        self.wipe_seq += 1
        self.wipes.append((self.wipe_seq, uid, scope))
        del self.wipes[: max(0, len(self.wipes) - 200)]
        n = 0
        for sc, p in self.pending.items():
            if scope is not None and sc != scope:
                continue
            before = len(p["lines"])
            if sc.endswith(f":FriendMessage:{uid}"):
                p["lines"] = []
            else:
                p["lines"] = [ln for ln in p["lines"] if str(ln.get("uid") or "") != uid]
            n += before - len(p["lines"])
        return n

    # ───────── 面板 ─────────
    def snapshot(self, limit=400):
        if self.p._closed:
            return {"closed": True}
        now, cv = time.time(), self.curve()
        counts = {"pinned": 0, "clear": 0, "fuzzy": 0, "faint": 0}
        act = self.store.active()
        rows = []
        for f in act:
            s = cv.state(f, now)
            counts[s] = counts.get(s, 0) + 1
        for f in sorted(self.store.facts, key=lambda f: -float(f.get("ts") or 0))[:limit]:
            st = f.get("status", "active")
            s = cv.state(f, now) if st == "active" else st
            a, b = cv.days_left(f, now)
            rows.append(
                {
                    "id": f["id"],
                    "sid": f.get("sid"),
                    "text": f.get("text", ""),
                    "date": dates.show_date(f["date"], bool(f.get("date_approx")), now, self.tz()) if f.get("date") else "",
                    "who": f.get("who", ""),
                    "uid": f.get("uid", ""),
                    "where": self._where(f.get("scope")).strip() or str(f.get("scope", ""))[-24:],
                    "status": st,
                    "state": s,
                    "state_name": {"superseded": "已改", "forgotten": "忘掉了", "faded": "淡出了"}.get(s, STATE_NAME.get(s, s)),
                    "clarity": round(cv.clarity(f, now) * 100),
                    "lvl": cv.lvl(f),
                    "half_life": round(cv.half_life(f), 1),
                    "to_fuzzy": None if a is None else round(a, 1),
                    "to_faint": None if b is None else round(b, 1),
                    "said": int(f.get("said") or f.get("ts") or 0),
                    "impostor": f.get("impostor", ""),
                    "src": len(f.get("src") or []),
                    "why": f.get("why", ""),
                }
            )
        st = self.store.data
        return {
            "counts": dict(counts, active=len(act), total=len(st["facts"]), taboos=len(st["taboos"]),
                           people=len({f.get("uid") for f in act if f.get("uid")})),
            "today": dict(self.store.today(now)),
            "totals": dict(st.get("totals") or {}),
            "daily_max": num(self.sub("extract").get("daily_max"), 20, 0, 10000),
            "pending": {self._where(k).strip() or k[-20:]: self._rounds(v) for k, v in self.pending.items() if v.get("lines")},
            "facts": rows,
            "taboos": [
                {"sid": t.get("sid"), "uid": t.get("uid"), "who": t.get("who"), "kind": t.get("kind"), "what": t.get("what"),
                 "where": self._where(t.get("scope")).strip(), "t": int(t.get("ts") or 0)}
                for t in st["taboos"]
            ],
            "events": list(st["events"])[-40:][::-1],
            "half_lives": self.curve().hl,
        }

    def web_action(self, body):
        if self.p._closed:  # 停了的实例什么都不做（不改数据、不存文件）
            return dict(CLOSED)
        op = str(body.get("op") or "")
        fid = str(body.get("id") or "")
        now, cv = time.time(), self.curve()
        if op in ("pin", "unpin"):
            ok = self.store.pin(fid, op == "pin", cv, now)
        elif op == "forget":
            ok = self.store.forget(fid, now)
        elif op == "restore":
            ok = self.store.restore(fid, cv, now)
        elif op == "del_taboo":
            kind, t = self.store.find_sid(body.get("sid"))
            ok = kind == "taboo" and self.store.drop_taboo_sid(t.get("sid"))
        else:
            return {"status": "error", "message": "不认识的操作"}
        if not ok:
            return {"status": "error", "message": "没找到这一条（或者已经是这个状态了）"}
        f = self.store.find(fid)
        label = {"pin": "钉住", "unpin": "取消钉住", "forget": "忘掉", "restore": "找回", "del_taboo": "删了禁忌"}[op]
        self.store.event(f"面板里{label}：" + (f["text"][:30] if f else str(body.get("what") or "")))
        self.p.save(force=True)
        return {"status": "ok", "data": self.p.snapshot()}
