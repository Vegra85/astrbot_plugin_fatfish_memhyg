# -*- coding: utf-8 -*-
"""存档：plugin_data/astrbot_plugin_fatfish_memhyg/memory.json

    {"schema": 1, "facts": [...], "taboos": [...], "protect": {QQ号: [名字]}, "owners": {群号: 群主QQ}, "next_sid": n,
     "daily": {...}, "totals": {...}, "events": [...], "lm_seen": {...}}

一条记忆（fact）：
    id / sid（短编号：/记忆 我的 里显示「#12」，删也按它删 —— 不按列表里第几条，中间来一次提炼也不会删错）
    text（正文：只有名字，没有 QQ 号）/ scope（哪个会话：群或私聊，按会话分开存，私聊的事不会在群里想起来）
    uid（说话人 QQ 号，只放字段里）/ who（当时的名字）/ src（出处：消息 id 列表）/ said（那句话的时间）/ ts（记下的时间）
    date + date_approx（事情的日子；拿不准 = 约）/ kind / imp / key（谁.方面）/ lvl + g + lr（遗忘曲线：等级、被加强的倍数、上次想起）
    status：active 在用 / superseded 已改（被新说法取代，原文留着，by 指向新条）/ forgotten 面板里忘掉的 / faded 超上限淡出的
    （后两种面板能找回）；supersedes：这条取代了哪几条；impostor：说话人名片像谁但不是本人
用户自己删的（/记忆 删）是真删，不留底。"""

import json
import os
import time
from pathlib import Path

from . import dates

SCHEMA = 1
ACTIVE = "active"
INACTIVE_KEEP = 600      # 已改 / 忘掉 / 淡出的最多留这么多条（面板能找回），再多删最旧的
EVENTS_KEEP = 80


def _day(now, tz_hours):
    return dates.day_of(now, tz_hours).isoformat()


class Store:
    def __init__(self, path, clock=time.time, warn=None, tz_hours=8):
        self.path = Path(path)
        self.clock = clock
        self.warn = warn or (lambda m: None)
        self.tz = tz_hours
        self.closed = False      # 插件实例停了：再也不往文件里写（不然旧实例拿旧数据把新实例的覆盖掉）
        self.version = 0         # 记忆的内容变了（加、删、改状态）才加 1：词分量缓存看这个
        self.data = self._load()
        self._dirty = False
        self._saved_at = 0.0

    # ───── 读 / 存 ─────
    def _load(self):
        d = None
        if self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8-sig"))
            except Exception as e:  # noqa: BLE001  存档坏了：旧文件改名留着，从空的开始
                self.warn(f"存档读不了（{e!r}），旧文件改名留着，从空的开始")
                try:
                    self.path.replace(self.path.with_suffix(f".broken.{int(time.time())}.json"))
                except OSError:
                    pass
        d = d if isinstance(d, dict) else {}
        d.setdefault("schema", SCHEMA)
        for k, v in (("facts", []), ("taboos", []), ("events", [])):
            if not isinstance(d.get(k), list):
                d[k] = v
        for k in ("protect", "owners", "daily", "totals", "lm_seen"):
            if not isinstance(d.get(k), dict):
                d[k] = {}
        d["facts"] = [f for f in d["facts"] if isinstance(f, dict) and f.get("id") and f.get("text")]
        d["taboos"] = [t for t in d["taboos"] if isinstance(t, dict) and t.get("uid") and t.get("what")]
        # 以前没有短编号的补上（按记下的先后）
        try:
            nxt = int(d.get("next_sid") or 0)
        except (TypeError, ValueError):
            nxt = 0
        used = {int(x["sid"]) for x in d["facts"] + d["taboos"] if str(x.get("sid", "")).isdigit()}
        nxt = max([nxt] + [u + 1 for u in used] + [1])
        for x in sorted((x for x in d["facts"] + d["taboos"] if not str(x.get("sid", "")).isdigit()), key=lambda x: float(x.get("ts") or 0)):
            x["sid"] = nxt
            nxt += 1
        d["next_sid"] = nxt
        return d

    def new_sid(self):
        n = int(self.data.get("next_sid") or 1)
        self.data["next_sid"] = n + 1
        return n

    def changed(self):
        """记忆的内容变了（不是光改了清晰度）"""
        self.version += 1
        self.mark()

    def mark(self):
        self._dirty = True

    @property
    def dirty(self):
        return self._dirty

    def save(self, force=False):
        """有变化就尽快存（AstrBot 被直接关掉时不调 terminate）：最多 3 秒存一次，剩下的后台补上"""
        if self.closed:
            return False
        self._dirty = True
        now = self.clock()
        if not force and now - self._saved_at < 3:
            return False
        self._saved_at = now
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            self._dirty = False
            return True
        except Exception as e:  # noqa: BLE001
            self.warn(f"存档失败：{e!r}")
            return False

    # ───── 记忆 ─────
    @property
    def facts(self):
        return self.data["facts"]

    def find(self, fid):
        fid = str(fid or "")
        return next((f for f in self.facts if f.get("id") == fid), None)

    def active(self, scope=None):
        return [f for f in self.facts if f.get("status", ACTIVE) == ACTIVE and (scope is None or f.get("scope") == scope)]

    def add(self, f):
        if not str(f.get("sid", "")).isdigit():
            f["sid"] = self.new_sid()
        self.facts.append(f)
        self.changed()
        return f

    def find_sid(self, sid):
        try:
            sid = int(str(sid).strip().lstrip("#＃"))
        except (TypeError, ValueError):
            return None, None
        for f in self.facts:
            if f.get("sid") == sid:
                return "fact", f
        for t in self.data["taboos"]:
            if t.get("sid") == sid:
                return "taboo", t
        return None, None

    def supersede(self, old, new, now):
        """新说法取代旧的：旧条留着标「已改」，原文和日期都不动"""
        old["status"], old["by"], old["changed_ts"] = "superseded", new["id"], float(now)
        new.setdefault("supersedes", [])
        if old["id"] not in new["supersedes"]:
            new["supersedes"].append(old["id"])
        self.changed()

    def latest_old(self, f, within_days=30, now=None):
        """这条取代过的、最近改的那条旧说法（想起来时附一行「以前记的是…」）"""
        now = self.clock() if now is None else now
        olds = [self.find(i) for i in f.get("supersedes") or ()]
        olds = [o for o in olds if o and now - float(o.get("changed_ts") or 0) <= within_days * 86400]
        return max(olds, key=lambda o: float(o.get("changed_ts") or 0)) if olds else None

    def _drop(self, f):
        """真删一条，连同它取代过的、同一个人的旧说法"""
        gone, todo = set(), [f]
        while todo:
            g = todo.pop()
            if not g or g["id"] in gone:
                continue
            gone.add(g["id"])
            for i in g.get("supersedes") or ():
                h = self.find(i)
                if h and str(h.get("uid") or "") == str(g.get("uid") or ""):
                    todo.append(h)
        self.data["facts"] = [x for x in self.facts if x["id"] not in gone]
        for x in self.facts:  # 别的条还指着删掉的：断开
            if x.get("supersedes"):
                x["supersedes"] = [i for i in x["supersedes"] if i not in gone]
            if x.get("by") in gone:
                x.pop("by", None)
        self.changed()
        return len(gone)

    # ───── 给用户自己看 / 删（按短编号 sid，不按第几条）─────
    def listing(self, uid, scope=None):
        """他的记忆 + 他的禁忌（列表里显示各自的 #编号）。scope=None = 所有地方（私聊里看）；给了 scope = 只看这个群的"""
        uid = str(uid)
        fs = [f for f in self.active(scope) if str(f.get("uid") or "") == uid]
        fs.sort(key=lambda f: float(f.get("ts") or 0))
        ts = [t for t in self.data["taboos"] if str(t.get("uid")) == uid and (scope is None or t.get("scope") == scope)]
        ts.sort(key=lambda t: float(t.get("ts") or 0))
        return [("fact", f) for f in fs] + [("taboo", t) for t in ts]

    def old_count(self, uid, scope=None):
        uid = str(uid)
        return sum(
            1
            for f in self.facts
            if str(f.get("uid") or "") == uid and f.get("status") != ACTIVE and (scope is None or f.get("scope") == scope)
        )

    def delete_item(self, uid, sid, scope=None):
        """删他的 #sid 那一条 → 删掉的那一项（("fact"/"taboo", 内容)）或 None（没有这个编号 / 不是他的 / 不是这个群的）。
        只认他列表里看得到的（在用的记忆、他的禁忌）"""
        kind, x = self.find_sid(sid)
        if x is None or str(x.get("uid") or "") != str(uid) or (scope is not None and x.get("scope") != scope):
            return None
        if kind == "fact":
            if x.get("status", ACTIVE) != ACTIVE:
                return None
            self._drop(x)
        else:
            self.data["taboos"] = [t for t in self.data["taboos"] if t is not x]
            self.mark()
        return kind, x

    def delete_all(self, uid, scope=None):
        """删他的全部（在用的、已改的、忘掉的都删；禁忌也删）→ (记忆条数, 禁忌条数)"""
        uid = str(uid)
        fs = [f for f in self.facts if str(f.get("uid") or "") == uid and (scope is None or f.get("scope") == scope)]
        ids = {f["id"] for f in fs}
        self.data["facts"] = [f for f in self.facts if f["id"] not in ids]
        for x in self.facts:
            if x.get("supersedes"):
                x["supersedes"] = [i for i in x["supersedes"] if i not in ids]
        before = len(self.data["taboos"])
        self.data["taboos"] = [
            t for t in self.data["taboos"] if not (str(t.get("uid")) == uid and (scope is None or t.get("scope") == scope))
        ]
        self.changed()
        return len(ids), before - len(self.data["taboos"])

    # ───── 面板：钉住 / 忘掉 / 找回 ─────
    def forget(self, fid, now, why="面板里点了忘掉"):
        f = self.find(fid)
        if not f or f.get("status", ACTIVE) != ACTIVE:
            return False
        f["status"], f["why"], f["faded_ts"] = "forgotten", why, float(now)
        self.changed()
        return True

    def restore(self, fid, curve, now):
        """忘掉的 / 淡出的 / 已改的拿回来，从现在开始重新算（清晰度回到 1）"""
        f = self.find(fid)
        if not f or f.get("status", ACTIVE) == ACTIVE:
            return False
        f["status"] = ACTIVE
        for k in ("why", "faded_ts", "by", "changed_ts"):
            f.pop(k, None)
        f["g"] = max(1.0, curve.gain(f))
        f["lr"] = float(now)
        self.changed()
        return True

    def pin(self, fid, on, curve, now):
        f = self.find(fid)
        if not f:
            return False
        curve.pin(f, bool(on), now)
        self.mark()
        return True

    def enforce_caps(self, curve, now, per_scope=200, total=3000):
        """在用的太多：先淡出最不清楚、等级最低、最旧的（钉住的最后动）→ 淡出了几条"""
        n = 0

        def keep(f):
            return (curve.pinned(f), curve.clarity(f, now), curve.lvl(f), float(f.get("ts") or 0))

        by = {}
        for f in self.active():
            by.setdefault(f.get("scope"), []).append(f)
        for fs in by.values():
            if len(fs) > per_scope:
                fs.sort(key=keep)
                for f in fs[: len(fs) - per_scope]:
                    f["status"], f["why"], f["faded_ts"] = "faded", "超过上限，最淡的先淡出", float(now)
                    n += 1
        act = self.active()
        if len(act) > total:
            act.sort(key=keep)
            for f in act[: len(act) - total]:
                f["status"], f["why"], f["faded_ts"] = "faded", "超过上限，最淡的先淡出", float(now)
                n += 1
        old = [f for f in self.facts if f.get("status", ACTIVE) != ACTIVE]
        if len(old) > INACTIVE_KEEP:
            old.sort(key=lambda f: float(f.get("changed_ts") or f.get("faded_ts") or f.get("ts") or 0))
            drop = {f["id"] for f in old[: len(old) - INACTIVE_KEEP]}
            self.data["facts"] = [f for f in self.facts if f["id"] not in drop]
        if n:
            self.changed()
        return n

    # ───── 禁忌 ─────
    def add_taboo(self, uid, who, kind, what, scope, mid, now):
        """→ True = 新记的；同一个人同一件事说第二遍只更新时间"""
        uid = str(uid)
        for t in self.data["taboos"]:
            if str(t.get("uid")) == uid and t.get("kind") == kind and t.get("what") == what and t.get("scope") == scope:
                t["ts"], t["who"] = float(now), who or t.get("who")
                self.mark()
                return False
        self.data["taboos"].append(
            {"uid": uid, "who": who, "kind": kind, "what": what, "scope": scope, "src": [str(mid)] if mid else [], "ts": float(now),
             "sid": self.new_sid()}
        )
        mine = [t for t in self.data["taboos"] if str(t.get("uid")) == uid]
        if len(mine) > 20:  # 一个人最多记 20 条，太多的是在刷
            old = min(mine, key=lambda t: float(t.get("ts") or 0))
            self.data["taboos"].remove(old)
        self.mark()
        return True

    def taboos_of(self, uid, scope=None):
        """他的禁忌；给了 scope = 只要在这个会话里说的（禁忌按会话分开：私聊里说的不带进群）"""
        return [t for t in self.data["taboos"] if str(t.get("uid")) == str(uid) and (scope is None or t.get("scope") == scope)]

    def drop_taboo_sid(self, sid):
        before = len(self.data["taboos"])
        self.data["taboos"] = [t for t in self.data["taboos"] if t.get("sid") != sid]
        if len(self.data["taboos"]) != before:
            self.mark()
            return True
        return False

    def drop_taboo(self, uid, kind, what):
        before = len(self.data["taboos"])
        self.data["taboos"] = [
            t for t in self.data["taboos"] if not (str(t.get("uid")) == str(uid) and t.get("kind") == kind and t.get("what") == what)
        ]
        if len(self.data["taboos"]) != before:
            self.mark()
            return True
        return False

    # ───── 防冒充：受保护的人用过的名字 ─────
    def note_protected_name(self, uid, names):
        uid = str(uid)
        cur = self.data["protect"].setdefault(uid, [])
        changed = False
        for n in names:
            n = str(n or "").strip()
            if n and len(n) <= 30 and n not in cur:
                cur.append(n)
                changed = True
        if len(cur) > 8:
            del cur[: len(cur) - 8]
        if changed:
            self.mark()
        return changed

    def protected(self, uids):
        return {u: list(self.data["protect"].get(str(u)) or []) for u in uids}

    def note_owner(self, gid, uid):
        """群主（QQ 里这个群的群主）也防冒充 —— 只在他自己的群里算"""
        gid, uid = str(gid), str(uid)
        if gid and uid and self.data["owners"].get(gid) != uid:
            self.data["owners"][gid] = uid
            self.mark()
            return True
        return False

    def owner_of(self, gid):
        return str(self.data["owners"].get(str(gid)) or "")

    # ───── 今天的数 / 记录 ─────
    def today(self, now=None):
        now = self.clock() if now is None else now
        day = _day(now, self.tz)
        d = self.data["daily"]
        if d.get("day") != day:
            d.clear()
            d.update({"day": day, "calls": 0, "ok": 0, "fail": 0, "added": 0, "repeat": 0, "superseded": 0, "blocked": {}, "qq": 0, "dates": 0, "lm": {}})
            self.mark()
        return d

    def bump(self, key, n=1, sub=None, now=None):
        d = self.today(now)
        tot = self.data["totals"]
        if sub:
            d.setdefault(sub, {})
            d[sub][key] = int(d[sub].get(key, 0)) + n
            tot.setdefault(sub, {})
            tot[sub][key] = int(tot[sub].get(key, 0)) + n
        else:
            d[key] = int(d.get(key, 0)) + n
            tot[key] = int(tot.get(key, 0)) + n
        self.mark()

    def event(self, text, now=None):
        now = self.clock() if now is None else now
        ev = self.data["events"]
        ev.append({"t": int(now), "text": str(text)[:200]})
        del ev[: max(0, len(ev) - EVENTS_KEEP)]
        self.mark()
