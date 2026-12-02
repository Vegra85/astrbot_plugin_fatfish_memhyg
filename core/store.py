# -*- coding: utf-8 -*-
"""存档：plugin_data/astrbot_plugin_fatfish_memhyg/memory.json

    {"schema": 1, "facts": [...], "taboos": [...], "protect": {QQ号: [名字]}, "owners": {群号: 群主QQ}, "next_sid": n,
     "daily": {...}, "totals": {...}, "events": [...], "lm_seen": {...},
     "ledger": {...}（花费账本：fishkit 的 CostLedger 记在这一节）, "extract_state": {...}（提炼熔断、最近用的模型）,
     "pending_wipes": [...]（全删的记录：攒着的聊天 pending.json 读进来时再按它删一遍，留 72 小时）,
     "pending_recalls": [...]（撤回的记录，memhyg-06：同上，攒着的那句按它删一遍，留 72 小时）,
     "blocked_samples": [...]（第 9 批，memhyg-12③：提炼时拦下的样本，面板「拦下的」只读显示）}

拦下的样本（blocked_samples）：每条 {t, why, text（存之前就打过码：已知名字换成「阿*」、5 位以上的数字打掉，≤60 字）, scope,
uids, mids（出处里的说话人、消息 id：只给「全删 / 撤回时一起删」用，面板不显示）}；7 天自动清、最多 50 条。
全删（scrub_person、delete_all）、撤回（recall）时他的那几条样本一起删 —— 样本是打过码的，可那也是从他的话里来的。
面板改字（edit，memhyg-13②）：在用的那条复制成新的一条（新编号、新文字），旧的留着标「已改」（why=面板改的、edited=True，
by 指向新条）；想起来时不附「以前记的是…」（改错字不算改口）；面板「找回」旧的就跟新的交换（restore）。

一条记忆（fact）：
    id / sid（短编号：/记忆 我的 里显示「#12」，删也按它删 —— 不按列表里第几条，中间来一次提炼也不会删错）
    text（正文：只有名字，没有 QQ 号）/ scope（哪个会话：群或私聊，按会话分开存，私聊的事不会在群里想起来）
    uid（说话人 QQ 号，只放字段里）/ who（当时的名字）/ src（出处：消息 id 列表）/ said（那句话的时间）/ ts（记下的时间）
    date + date_approx（事情的日子；拿不准 = 约）/ kind / imp / key（谁.方面）/ lvl + g + lr（遗忘曲线：等级、被加强的倍数、上次想起）
    status：active 在用 / superseded 已改（被新说法取代，原文留着，by 指向新条）/ forgotten 面板里忘掉的 / faded 超上限淡出的
    （后两种面板能找回）；supersedes：这条取代了哪几条；impostor：说话人名片像谁但不是本人
撤回（memhyg-06，recall()）：出处只有那一条消息的「忘掉」（why=原话撤回了，面板能找回；已改的旧说法也忘掉 ——
不然想起来时还会附一行「以前记的是…」）；出处有好几条的只从 src 里去掉它；禁忌的出处只有它的：本人撤回的才删（taboo_ok），
别人撤回的（群管清理刷屏）只去掉这条出处、禁忌留着 —— 删了找不回来，之后机器人又会那么叫他。
用户自己删的（/记忆 删）是真删，不留底：备份（backups/）和坏档（.broken）里他的那几条也一起删（scrub_backups）。
读不懂的文件（scrub_files）：每日备份照旧直接删（宁可少一份备份）；隔离出来的坏档（.broken）本来就是坏的 JSON，
是管理员手工修复的唯一来源 —— 只有原文里出现了他的号（或这几条的 id）才删，不然留着（最多留 3 份）。

归属（第 6 批，memhyg-C1 / C4）：
  - 一条归谁管（自己看、删、全删）= 说话人（uid）；机器人自己说的（uid 空的）在私聊里算私聊对方的（owner_of），
    跟 _purge_pending「跟他的私聊整段扔」一个口径：私聊全删以后机器人那一侧的条也不留。群里机器人自己的条不归群友管。
  - about：这条说的是谁（提炼时代码按在场的人的名字对照填的号，对不上不填；老存档没有，不强制迁移）。
    别人说的关于他的（about 是他、说话人不是他）：本人在 /记忆 我的 里单独一节看得到、能「忘掉」（软删，面板能找回，
    why=本人忘掉的），全删时一起忘掉；不能真删（是别人说的话）。
  - 找回（restore）一条「已改」的旧说法：取代它的那条（顺着 by 找到还在用的那条）换成「已改」、by 指向找回的这条 ——
    不会两条矛盾的说法同时在用（memhyg-13④）。
  - schema 2（开机迁移，迁之前 backup_now）：以前只靠机器人复述记下的孤儿条（uid 空的、跟某人的一条差不多）并进那个人的条：
    出处并过去，孤儿标「已改」（merged=True，by 指向那个人的条）—— 只合并、不删；删那个人的条时它跟着删。

写盘（统一做法一.5、八；memhyg-11、memhyg-22）：走 fishkit ——
  - 临时文件 + fsync + os.replace；每天第一次写之前把旧文件复制成 backups/memory.bak-年月日.json，留 3 份（日子按跟 AstrBot 走的时区）；
  - 读到内容坏了的：改名成 memory.broken.<秒>-<随机>.json 留着，读最新的那份好备份（读成了马上写回主文件）；
    读不了（被杀毒 / 同步盘 / 备份软件独占）：只读 —— 不写盘，不拿空数据盖掉好存档（reload() 能再试）；
  - schema 比现在的老：先 backup_now(tag="before_v<新>") 再按 MIGRATIONS 一步步迁；
  - 两种脏：mark()（内容、禁忌、今天的数、账本…）存档循环 5 秒内存；mark_soft()（只改了清晰度：lr / g / hits / rv / lm_seen）
    最多 60 秒存一次；save(force=True)（用户删了东西、面板改了、terminate）马上写；
  - 序列化在事件循环里做（dumps 成字符串），只有写文件放进线程（save_async）；同一时间只有一次写盘：线程里正写着的时候，
    同步的 save(force=True) 排在它后面（不然线程里那份旧的后落地，会把刚删掉的又写回去）。
core 是纯逻辑包：插件里 `from .. import fishkit`；单测把 core/ 当顶层包「memhyg_core」加载时按路径加载上一层的 fishkit.py
（两种测试走的是同一套写盘）；fishkit 都拿不到 → 退回老写法（临时文件 + os.replace、坏档改名），不报错。"""

import asyncio
import importlib.util
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

from . import dates, text


class _HideAstrBot:
    """按路径加载 fishkit 的那一下假装没装 AstrBot：fishkit 开头会拿 astrbot.api 的 logger，
    在装了 AstrBot 的环境里跑纯逻辑单测时，会把整个 AstrBot（建 data/、开数据库）拖进来"""

    def find_spec(self, name, path=None, target=None):
        if name == "astrbot" or name.startswith("astrbot."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


def _load_fishkit():
    """插件里 core 是「<插件>.core」：from .. import fishkit（跟 main.py、modules 用的是同一个模块）。
    单测把 core/ 当顶层包加载时，相对导入超出了顶层包（ImportError）→ 按路径加载上一层的 fishkit.py；都不行 → None（老写法）"""
    try:
        from .. import fishkit as fk  # noqa: PLC0415

        return fk
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        return None
    name = "memhyg_core_fishkit"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parent.parent / "fishkit.py"
    if not path.is_file():
        return None
    hide = None
    if "astrbot" not in sys.modules:
        hide = _HideAstrBot()
        sys.meta_path.insert(0, hide)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception:  # noqa: BLE001
        return None
    finally:
        if hide is not None:
            try:
                sys.meta_path.remove(hide)
            except ValueError:
                pass
    sys.modules[name] = mod
    return mod


_FK = _load_fishkit()

SCHEMA = 2
ACTIVE = "active"
MERGED_WHY = "机器人复述的，并进了说话人那条"   # 孤儿条并进去以后写的原因（面板「已改」那一栏看得到）
ABOUT_FORGET_WHY = "本人忘掉的（别人说的关于他的）"
_FRIEND = ":FriendMessage:"


def private_peer(scope):
    """私聊会话（「平台:FriendMessage:QQ号」）→ 对方的号；群、看不懂的 → "" """
    s = str(scope or "")
    i = s.find(_FRIEND)
    return s[i + len(_FRIEND):] if i >= 0 else ""


def owner_of(f):
    """这条归谁管（自己看、删、全删）：说话人；机器人自己说的（uid 空的）在私聊里算对方的，群里不归谁（C1）"""
    u = str(f.get("uid") or "")
    return u or private_peer(f.get("scope"))


def _merge_orphans(d):
    """schema 1 → 2（memhyg-C1）：只靠机器人复述记下的孤儿条（uid 空的、不是机器人自己的事）跟同一个会话里某人的一条差不多
    （没变、日子一样、相似度 > 0.6）→ 并进那个人的条：出处并过去，孤儿标「已改」（merged=True，by 指向那条）。只合并、不删"""
    if not isinstance(d, dict) or not isinstance(d.get("facts"), list):
        return d
    from .extract import changed   # 不在模块开头引：extract 不依赖 store，这里只在迁移时用一次

    def ts_of(f):
        try:
            return float(f.get("ts") or 0)
        except (TypeError, ValueError):
            return 0.0

    facts = [f for f in d["facts"] if isinstance(f, dict) and f.get("id") and f.get("text")]
    now = time.time()
    people = [f for f in facts if str(f.get("uid") or "") and f.get("status", ACTIVE) == ACTIVE]
    for o in facts:
        if str(o.get("uid") or "") or o.get("status", ACTIVE) != ACTIVE or o.get("kind") == "self" or str(o.get("text", "")).startswith("我"):
            continue
        try:   # 只是把重复的并起来：哪一条看不懂就跳过它，迁移照样往下走（不能因为一条怪数据读不进存档）
            best, sim = None, 0.6
            for g in people:
                if g.get("scope") != o.get("scope") or changed(g.get("text"), o.get("text")):
                    continue
                if o.get("date") and g.get("date") and str(o["date"])[:10] != str(g["date"])[:10]:
                    continue
                s = text.similarity(g.get("text"), o.get("text"))
                if s > sim or (best is not None and s == sim and ts_of(g) > ts_of(best)):
                    best, sim = g, s
            if best is None:
                continue
            src = [str(x) for x in best.get("src") or ()] if isinstance(best.get("src"), list) else []
            more = [str(m) for m in o.get("src") or () if str(m) and str(m) not in src] if isinstance(o.get("src"), list) else []
            sup = [str(x) for x in best.get("supersedes") or ()] if isinstance(best.get("supersedes"), list) else []
        except Exception:  # noqa: BLE001
            continue
        best["src"] = (src + more)[-8:]
        o["status"], o["by"], o["changed_ts"], o["why"], o["merged"] = "superseded", best["id"], now, MERGED_WHY, True
        if o["id"] not in sup:
            best["supersedes"] = sup + [o["id"]]
    return d


# 存档格式迁移：老版本号 n → 函数(数据) → 数据（把 n 迁成 n+1）。读到 schema 比 SCHEMA 小的：先 backup_now(tag="before_v<SCHEMA>")，
# 再从老版本一步步迁到 SCHEMA，迁完马上写回。1 → 2：孤儿条目并进那个人的条（第 6 批，C1）
MIGRATIONS = {1: _merge_orphans}
INACTIVE_KEEP = 600      # 已改 / 忘掉 / 淡出的最多留这么多条（面板能找回），再多删最旧的
EVENTS_KEEP = 80
KEEP_BACKUPS = 3         # backups/ 里留几份每日备份
KEEP_BROKEN = 3          # 坏档（.broken）最多留几份（里面也有用户的数据，不能无限攒）
SOFT_GAP = 60.0          # 只改了清晰度：最多 60 秒存一次（断电最多丢一分钟的清晰度变化）
LOAD_TRIES = 34          # 开机读存档：被占着时最多等约 5 秒（fishkit 的做法），还不行就只读
PENDING_WIPE_KEEP = 72 * 3600   # 全删的记录留多久（攒着的聊天最多留 72 小时，比它老的读进来就丢）
RECALL_WHY = "原话撤回了"        # 撤回的那句是唯一出处：这条「忘掉」时写的原因（面板「拦下的 / 忘掉的」里看得到）
EDIT_WHY = "面板改的"            # 面板改字（memhyg-13②）：旧文字留着标「已改」时写的原因
SAMPLE_KEEP = 7 * 86400          # 拦下的样本（memhyg-12③）留几天
SAMPLE_MAX = 50                  # 最多留几条（再多扔最早的）
SAMPLE_CHARS = 60                # 一条最多几个字（调用方打完码再截；这里再保险截一道）
GONE_NOTE = "（这条后来删了）"    # 事件记录引用了真删掉的那一条：编号后面的摘录换成这句


def _sid_ref(sid):
    """事件记录里引用这一条的写法「#编号」：前面不是 人 / 群（「人#2abc」「群#7k2m」是打码的号，编码里也有数字）、不是 # 和数字，
    后面不是数字（删 #1 不碰 #12）"""
    return re.compile(rf"(?<![人群#\d])#{re.escape(str(sid))}(?!\d)")


def redact_event_text(text, sids, by_ref=False):
    """一条事件记录引用了真删掉的这几条 → 编号后面的字拿掉（面板操作、忘掉的审计都把打过码的正文摘录写在「#编号」后面），
    换成「（这条后来删了）」→ 新的字 / None（没引用）。by_ref：事件上记着引用了它（refs）、字里却没写编号（「记下禁忌：…」）
    → 第一个冒号后面整段换掉。已经换过的再换一遍还是一样"""
    s = str(text or "")
    ends = [m.end() for m in (_sid_ref(x).search(s) for x in sids) if m]
    if ends:
        return s[: min(ends)] + GONE_NOTE
    if by_ref:
        i = s.find("：")
        return (s[: i + 1] if i >= 0 else "") + GONE_NOTE
    return None


def redact_events(events, sids):
    """事件记录（就地改）：引用了这几条（#编号 / refs）的那几条换成 redact_event_text 的样子 → 改了几条。
    真删的东西不在事件记录里换个地方又留下来（memhyg-11：面板钉住 / 忘掉 / 改字的摘录、记下禁忌那一句）"""
    want = {str(x) for x in sids or () if x is not None and str(x).strip()}
    if not want or not isinstance(events, list):
        return 0
    n = 0
    for e in events:
        if not isinstance(e, dict):
            continue
        refs = {str(x) for x in e.get("refs") or () if x is not None}
        new = redact_event_text(e.get("text"), want, by_ref=bool(refs & want))
        if new is not None and new != e.get("text"):
            e["text"] = new
            n += 1
    return n


def _sids_of(items):
    return {x.get("sid") for x in items or () if isinstance(x, dict) and x.get("sid") is not None}


def _day(now, tz_hours):
    return dates.day_of(now, tz_hours).isoformat()


def _bak_label(name):
    """「memory.bak-<年月日 8 位>-before_v2.json」→「2026-11-26（before_v2）」：给人看的地方不出现 8 位连着的数字"""
    s = str(name or "")
    i = s.find(".bak-")
    if i < 0:
        return s
    rest = s[i + 5:].rsplit(".", 1)[0]
    day, _, tag = rest.partition("-")
    if len(day) == 8 and day.isdigit():
        day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    return day + (f"（{tag}）" if tag else "")


# ───── 备份里也删（memhyg-11）：给 scrub_backups 的函数（数据 → 改过的数据 / None = 这份里没有他的）─────
# 函数上可以挂 raw_hit(原文) → True / False：读不懂的坏档（.broken）原文里有没有他的数据（有才删，不然留着）
_BAD = object()


def raw_has_id(raw, value):
    """坏档原文里有没有这个号 / id（整段对上：前后不是字母、数字；「1001」不会对上「10012」）"""
    v = str(value or "").strip()
    if not v:
        return False
    return re.search(r"(?<![0-9A-Za-z])" + re.escape(v) + r"(?![0-9A-Za-z])", str(raw or "")) is not None


def tmp_files_of(path):
    """atomic_write_text 写到一半崩溃留下的临时文件「.<名>.<pid>.<随机>.tmp」（跟 fishkit 一样的样子）+ 老写法的 <名>.tmp"""
    p = Path(path)
    out = []
    try:
        out = [f for f in p.parent.glob(f".{p.name}.*.tmp") if f.is_file()]
        old = p.with_suffix(".tmp")
        if old.is_file():
            out.append(old)
    except OSError:
        pass
    return out


def _unlink_ok(f):
    try:
        Path(f).unlink()
        return True
    except OSError:
        return False


def scrub_files(files, fn, write, unreadable="delete", tmp=()):
    """备份里也删的那一套（Store.scrub_backups、pending.json 的坏档都用它）→ {"changed", "deleted", "kept"}。
    每份文件：读得懂的 → fn(数据) → 改过的数据就写回去（写不回去：这份里确实有他的数据 → 删）/ None 不动；
    读不懂的（不是 JSON、fn 认不出是存档）按 unreadable：
      "delete"（每日备份）：直接删 —— 宁可少一份备份，也不留他的数据；
      函数 raw_hit(原文)（坏档 .broken）：原文里有他的数据才删，不然留着（坏档是管理员手工修复的唯一来源）；
      None：一律留着。
    读都读不出来（被占着）的：每日备份照旧试着删，别的留着。tmp：写到一半留下的临时文件（一分钟以前的删）"""
    out = {"changed": 0, "deleted": 0, "kept": 0}
    for f in files:
        try:
            raw = Path(f).read_bytes().decode("utf-8", errors="replace").lstrip("﻿")
        except OSError:
            if unreadable == "delete" and _unlink_ok(f):
                out["deleted"] += 1
            else:
                out["kept"] += 1
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            data = _BAD
        new = _BAD
        if data is not _BAD:
            try:
                new = fn(data)
            except Exception:  # noqa: BLE001  读得出来、但不是存档的样子：跟读不懂的一样处理
                new = _BAD
        if new is _BAD:
            hit = unreadable == "delete"
            if callable(unreadable):
                try:
                    hit = bool(unreadable(raw))
                except Exception:  # noqa: BLE001
                    hit = False
            if hit and _unlink_ok(f):
                out["deleted"] += 1
            else:
                out["kept"] += 1
            continue
        if new is None:
            continue
        try:
            write(f, json.dumps(new, ensure_ascii=False, default=str))
            out["changed"] += 1
        except Exception:  # noqa: BLE001  改好了写不回去：这份里确实有他的数据 → 删
            if _unlink_ok(f):
                out["deleted"] += 1
    for f in tmp:
        try:
            if time.time() - f.stat().st_mtime >= 60.0:
                f.unlink()
                out["deleted"] += 1
        except OSError:
            pass
    return out


def _unlink_refs(facts, gone):
    for x in facts:
        if isinstance(x, dict):
            if x.get("supersedes"):
                x["supersedes"] = [i for i in x["supersedes"] if i not in gone]
            if x.get("by") in gone:
                x.pop("by", None)


def _chain(facts, roots, uid):
    """从这几条起，连同它们取代过的、同一个人的旧说法（并进来的孤儿条也算：它就是这条的复述）（跟 Store._drop 的口径一样）→ id 集合"""
    by_id = {f.get("id"): f for f in facts if isinstance(f, dict)}
    gone, todo = set(), [by_id.get(i) for i in roots]
    while todo:
        g = todo.pop()
        if not g or g.get("id") in gone:
            continue
        gone.add(g.get("id"))
        for i in g.get("supersedes") or ():
            h = by_id.get(i)
            if h and (str(h.get("uid") or "") == str(uid) or h.get("merged")):
                todo.append(h)
    return gone


def _person_ids(facts, uid, scope=None):
    """全删要删的：归他管的（owner_of：他说的，私聊里机器人那一侧的）+ 并进这些条的孤儿条"""
    ids = {f.get("id") for f in facts
           if isinstance(f, dict) and owner_of(f) == uid and (scope is None or f.get("scope") == scope)}
    ids |= {f.get("id") for f in facts if isinstance(f, dict) and f.get("merged") and f.get("by") in ids}
    return ids


def sample_of(s, uid, scope=None):
    """这条拦下的样本算不算他的（全删时一起删）：出处里有他说的话，或者是跟他的私聊里的（跟 _purge_pending「私聊整段扔」一个口径）"""
    if not isinstance(s, dict) or (scope is not None and s.get("scope") != scope):
        return False
    uid = str(uid)
    return uid in [str(u) for u in s.get("uids") or ()] or private_peer(s.get("scope")) == uid


def scrub_person(uid, scope=None):
    """全删（/记忆 全删、AstrBot 管理员全删）的同一个删法：去掉这个人在这里（scope=None = 所有地方）的全部记忆和禁忌
    （第 9 批起：拦下的样本里他的那几条也删）"""
    uid = str(uid)

    def fn(d):
        if not isinstance(d, dict):
            raise ValueError("不是存档")
        facts = d.get("facts") if isinstance(d.get("facts"), list) else []
        taboos = d.get("taboos") if isinstance(d.get("taboos"), list) else []
        samples = d.get("blocked_samples") if isinstance(d.get("blocked_samples"), list) else []
        ids = _person_ids(facts, uid, scope)
        keep_t = [t for t in taboos
                  if not (isinstance(t, dict) and str(t.get("uid")) == uid and (scope is None or t.get("scope") == scope))]
        keep_s = [s for s in samples if not sample_of(s, uid, scope)]
        if not ids and len(keep_t) == len(taboos) and len(keep_s) == len(samples):
            return None
        gone = _sids_of(f for f in facts if isinstance(f, dict) and f.get("id") in ids) | _sids_of(t for t in taboos if t not in keep_t)
        d["facts"] = [f for f in facts if not (isinstance(f, dict) and f.get("id") in ids)]
        _unlink_refs(d["facts"], ids)
        d["taboos"] = keep_t
        if "blocked_samples" in d:
            d["blocked_samples"] = keep_s
        redact_events(d.get("events"), gone)   # 这份备份的事件记录里引用了这几条的摘录也拿掉
        return d

    fn.raw_hit = lambda raw: raw_has_id(raw, uid)   # 读不懂的坏档：原文里有他的号才删（陌生人的空全删动不了别人的坏档）
    return fn


def _fresh_samples(lst, now):
    """拦下的样本里还在 7 天以内的（最多 50 条，扔最早的）"""
    out = [s for s in lst or () if isinstance(s, dict) and now - _num(s.get("t")) <= SAMPLE_KEEP]
    return out[-SAMPLE_MAX:]


def _num(x, default=0.0):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if v == v else default


def scrub_items(uid, fact_ids=(), taboo=None):
    """/记忆 删 <编号>、面板删禁忌的同一个删法：记忆按 id（连同它取代过的、同一个人的旧说法）；禁忌按编号或者内容"""
    uid, roots = str(uid), [str(i) for i in fact_ids or () if i]
    tb = dict(taboo) if isinstance(taboo, dict) else None

    def same_taboo(t):
        if not isinstance(t, dict) or tb is None:
            return False
        if tb.get("sid") is not None and t.get("sid") == tb.get("sid") and str(t.get("uid")) == str(tb.get("uid")):
            return True
        return all(str(t.get(k) or "") == str(tb.get(k) or "") for k in ("uid", "kind", "what", "scope"))

    def fn(d):
        if not isinstance(d, dict):
            raise ValueError("不是存档")
        facts = d.get("facts") if isinstance(d.get("facts"), list) else []
        taboos = d.get("taboos") if isinstance(d.get("taboos"), list) else []
        gone = (_chain(facts, roots, uid) | set(roots)) if roots else set()
        keep_t = [t for t in taboos if not same_taboo(t)]
        if not any(isinstance(f, dict) and f.get("id") in gone for f in facts) and len(keep_t) == len(taboos):
            return None
        sids = _sids_of(f for f in facts if isinstance(f, dict) and f.get("id") in gone) | _sids_of(t for t in taboos if t not in keep_t)
        d["facts"] = [f for f in facts if not (isinstance(f, dict) and f.get("id") in gone)]
        _unlink_refs(d["facts"], gone)
        d["taboos"] = keep_t
        redact_events(d.get("events"), sids)   # 这份备份的事件记录里引用了这几条的摘录也拿掉
        return d

    def raw_hit(raw):
        """读不懂的坏档：原文里有删的这几条（按 id）、或者有这条禁忌（他的号 + 那个词）才删"""
        if any(raw_has_id(raw, i) for i in roots):
            return True
        return tb is not None and raw_has_id(raw, tb.get("uid")) and bool(str(tb.get("what") or "")) and str(tb.get("what")) in str(raw)

    fn.raw_hit = raw_hit
    return fn


class Store:
    def __init__(self, path, clock=time.time, warn=None, tz_hours=8, *, keep_backups=KEEP_BACKUPS, load_tries=None):
        """tz_hours：时区（小时数），或者一个不带参数、返回小时数的函数 —— 给函数就每次现取
        （插件传的是「跟 AstrBot 的时区走」的那个：AstrBot 改了时区，日界跟着变，不用重启）。
        备份文件名里的「哪天」也按它算（跟今天的数、账本是同一个时区）。load_tries：开机读存档被占着时重试几次（不给 = LOAD_TRIES）"""
        self.path = Path(path)
        self.clock = clock
        self.warn = warn or (lambda m: None)
        self.tz = tz_hours
        self.keep = max(0, int(keep_backups))
        self.load_tries = max(1, int(load_tries if load_tries is not None else LOAD_TRIES))
        self.closed = False      # 插件实例停了：再也不往文件里写（不然旧实例拿旧数据把新实例的覆盖掉）
        self.readonly = False    # 开机时存档读不了（被别的程序占着）：不写盘（不拿空数据盖掉好存档）
        self.loaded_from = "missing"   # ok / missing / backup:<名> / broken / unreadable（fishkit 的 load_json）
        self.version = 0         # 记忆的内容变了（加、删、改状态）才加 1：词分量缓存看这个
        self.last_gone = set()   # 上一次 _drop 真删掉的那几条的 id（给「备份里也删」用）
        self.last_taboo = None   # 上一次 add_taboo 记下 / 更新的那条禁忌
        self.last_swapped = None  # 上一次 restore 找回旧说法时，换成「已改」的那条（面板、事件记录说一声）
        self._mver = 0           # 每标一次脏加 1
        self._hv = 0             # 最近一次 mark() 时的 _mver（> _wv = 有内容没存）
        self._sv = 0             # 最近一次 mark_soft() 时的 _mver
        self._wv = 0             # 已经写到盘上的那一版
        self._job = None         # 线程里正在写的那一次（asyncio 任务）
        self._queued = False     # 已经排好「它写完马上再同步写一次」
        self._migrated = False
        self._clean_tmp()
        self.data = self._prepare(self._load())
        self._saved_at = float(self.clock())
        if self._migrated or str(self.loaded_from).startswith("backup:"):
            # 迁过格式 / 用备份恢复的：马上写回主文件（不然这次没改东西又被强杀，下次开机还得再恢复一遍）
            self.mark()
            self.save(force=True)

    # ───── 读 ─────
    def _load(self, tries=None):
        fk = _FK
        if fk is None:
            return self._load_old()
        try:
            d, how = fk.load_json(self.path, None, tries=tries or self.load_tries, keep_broken=KEEP_BROKEN)
            if how == "ok" and not isinstance(d, dict):
                # 读得出来、但不是存档的样子（比如被改成了一个列表）：也当坏档隔离起来，再去读备份
                self._isolate()
                d, how = fk.load_json(self.path, None, tries=2, keep_broken=KEEP_BROKEN)
                if how == "missing":
                    how = "broken"
        except Exception as e:  # noqa: BLE001  fishkit 出了意外：当读不了（只读，不盖掉）
            d, how = None, "unreadable"
            self.warn(f"读存档时出错（{type(e).__name__}）：先只读")
        self.loaded_from = how
        self.readonly = how == "unreadable"
        if how.startswith("backup:"):
            self.warn(f"存档坏了（内容不是 JSON）：坏的那份改名成 memory.broken.<时间>.json 留着，用 {_bak_label(how[7:])} 的备份恢复了")
        elif how == "broken":
            self.warn("存档读不了（内容坏了），旧文件改名留着（memory.broken.<时间>.json），备份也读不了：从空的开始")
        elif how == "unreadable":
            self.warn("存档读不了（多半被杀毒 / 同步盘 / 备份软件占着）：这次运行只读 —— 不写盘、不提炼、不删，"
                      "免得拿空的盖掉好存档；占用解除后会自动再读（或者重载插件：插件卡片底部的刷新图标）")
        return d if isinstance(d, dict) else {}

    def _load_old(self):
        """fishkit 拿不到时的老写法：坏了改名留着，从空的开始"""
        d = None
        self.loaded_from = "missing"
        if self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8-sig"))
                self.loaded_from = "ok"
            except Exception as e:  # noqa: BLE001  存档坏了：旧文件改名留着，从空的开始
                self.loaded_from = "broken"
                self.warn(f"存档读不了（{e!r}），旧文件改名留着，从空的开始")
                try:
                    self.path.replace(self.path.with_suffix(f".broken.{int(time.time())}.json"))
                except OSError:
                    pass
        return d if isinstance(d, dict) else {}

    def _isolate(self):
        dst = self.path.with_name(f"{self.path.stem}.broken.{int(time.time())}-{secrets.token_hex(2)}{self.path.suffix}")
        try:
            os.replace(self.path, dst)
        except OSError:
            pass

    def _prepare(self, d):
        d = d if isinstance(d, dict) else {}
        if not d:
            d["schema"] = SCHEMA
        try:
            v = int(d.get("schema") or 1)
        except (TypeError, ValueError):
            v = 1
        if v < SCHEMA:
            if self.loaded_from == "ok" and self.backup_now(f"before_v{SCHEMA}") == "":
                self.warn(f"存档格式要从 v{v} 迁到 v{SCHEMA}，迁之前的备份没做成（照样迁；每日备份里还有老的）")
            for n in range(max(1, v), SCHEMA):
                fn = MIGRATIONS.get(n)
                if fn is not None:
                    try:
                        d = fn(d) or d
                    except Exception as e:  # noqa: BLE001  迁移出错不能让存档读不进来：这一步跳过（迁之前的备份在 backups/ 里）
                        self.warn(f"存档格式从 v{n} 迁到 v{n + 1} 时出错（{type(e).__name__}）：这一步跳过，数据照旧读进来")
            d["schema"] = SCHEMA
            self._migrated = True
        d.setdefault("schema", SCHEMA)
        for k, val in (("facts", []), ("taboos", []), ("events", []), ("pending_wipes", []), ("pending_recalls", []), ("blocked_samples", [])):
            if not isinstance(d.get(k), list):
                d[k] = val
        d["blocked_samples"] = _fresh_samples(d["blocked_samples"], float(self.clock()))   # 开机顺手清掉 7 天以前的
        for k in ("protect", "owners", "daily", "totals", "lm_seen", "extract_state"):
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

    def reload(self):
        """只读的时候（开机时存档被占着）再读一次 → loaded_from。读到了就换成盘上那份：只读期间不提炼、不删，
        丢掉的只是那段时间的计数和事件记录。不是只读 / 停了 → 什么都不做"""
        if self.closed or not self.readonly:
            return self.loaded_from
        d = self._load(tries=3)
        if self.readonly:
            return self.loaded_from
        self._migrated = False
        self.data = self._prepare(d)
        self.version += 1
        self._wv = self._mver
        if self._migrated or str(self.loaded_from).startswith("backup:"):
            self.mark()
            self.save(force=True)
        return self.loaded_from

    def health(self):
        """面板 / 体检一句话：'' = 正常"""
        lf = str(self.loaded_from or "")
        if self.readonly:
            return "存档读不了（多半被杀毒 / 同步盘 / 备份软件占着）：这次运行不写盘、不整理、不删；占用解除后会自动再读（或者重载插件：插件卡片底部的刷新图标）"
        if lf.startswith("backup:"):
            return f"存档坏过，已经用 {_bak_label(lf[7:])} 的备份恢复了；坏的那份改名成 memory.broken.<时间>.json 留着"
        if lf == "broken":
            return "存档坏过、备份也读不了，从空的开始了；坏的那份改名成 memory.broken.<时间>.json 留着"
        return ""

    def new_sid(self):
        n = int(self.data.get("next_sid") or 1)
        self.data["next_sid"] = n + 1
        return n

    # ───── 脏 / 存 ─────
    def changed(self):
        """记忆的内容变了（不是光改了清晰度）"""
        self.version += 1
        self.mark()

    def mark(self):
        """存档里有东西变了（内容、禁忌、今天的数、账本…）：存档循环 5 秒内存"""
        self._mver += 1
        self._hv = self._mver

    def mark_soft(self):
        """只改了清晰度（想起来一次：lr / g / hits / rv；LivingMemory 想起的那几条 lm_seen）：最多 60 秒存一次，terminate 一定存"""
        self._mver += 1
        self._sv = self._mver

    @property
    def dirty(self):
        return self._hv > self._wv or self._sv > self._wv

    def due(self, now=None):
        """这一轮存档循环该不该存：内容变了 → 该；只改了清晰度 → 离上次存过了 60 秒才该"""
        if self.closed or self.readonly:
            return False
        now = float(self.clock() if now is None else now)
        return self._hv > self._wv or (self._sv > self._wv and now - self._saved_at >= SOFT_GAP)

    def writing(self):
        return self._job is not None and not self._job.done()

    def save(self, force=False):
        """force：现在就写（同步：用户删了东西、面板改了、terminate）。线程里正好在写上一份 → 等它写完马上再同步写一次。
        不 force：只标脏，存档循环 5 秒内在线程里写（以前是「3 秒内直接在事件循环里写」）"""
        if self.closed:
            return False
        if not force:
            self.mark()
            return False
        if self.readonly:
            return False
        if self.writing():
            if not self._queued:
                self._queued = True
                self._job.add_done_callback(self._requeue)
            return False
        now = float(self.clock())
        ver = self._mver
        text = self._dump()
        if text is None:
            return False
        return self._done(self._write_text(text, self._day_tag(now)), ver, now)

    def _requeue(self, _fut):
        self._queued = False
        self.save(force=True)

    async def save_async(self, force=False, now=None):
        """存档循环（每 5 秒）调：该存才存（见 due）；序列化在事件循环里做，写文件放进线程（Windows 上 fsync、换文件可能卡几十毫秒）。
        写的时候又改了 → 还算脏，下一轮再写"""
        if self.closed or self.readonly or self.writing():
            return False
        now = float(self.clock() if now is None else now)
        if not force and not self.due(now):
            return False
        ver = self._mver
        text = self._dump()
        if text is None:
            return False
        job = asyncio.ensure_future(asyncio.to_thread(self._write_text, text, self._day_tag(now)))
        self._job = job

        def late(f):
            try:
                e = f.result()
            except BaseException:  # noqa: BLE001
                e = "没写完"
            self._done(e, ver, now, quiet=True)

        try:
            err = await asyncio.shield(job)
        except asyncio.CancelledError:   # 存档循环被取消（terminate）：线程照样写完，写完把账记上（terminate 会等它）
            job.add_done_callback(late)
            raise
        return self._done(err, ver, now)

    async def wait_idle(self):
        """等线程里正在写的那一次写完（terminate 先等它，再同步写最后一次）"""
        job = self._job
        if job is not None and not job.done():
            try:
                await asyncio.shield(job)
            except Exception:  # noqa: BLE001
                pass

    def run_after_write(self, fn):
        """等线程里正在写的那一次（以及排在它后面的同步存档）写完再跑 fn；没在写 → 马上跑。
        「备份里也删」要排在「删之后的那次存档」后面：不然线程里那份删之前的旧数据后落地、又被转进备份"""
        if self.writing():
            self._job.add_done_callback(lambda _f: fn())
        else:
            fn()

    def _done(self, err, ver, now, quiet=False):
        if err:
            if not quiet:
                self.warn(f"存档失败：{str(err)[:120]}")
            return False
        self._saved_at = float(now)
        self._wv = max(self._wv, ver)
        return True

    def _dump(self):
        try:
            return json.dumps(self.data, ensure_ascii=False, default=str)
        except Exception as e:  # noqa: BLE001  比如别的协程同时在改（同步存档不会；这里兜底）
            self.warn(f"存档序列化失败（这次没写）：{type(e).__name__}")
            return None

    def _day_tag(self, now):
        """备份文件名里的「年月日」：按跟 AstrBot 走的时区（跟今天的数、账本同一个时区）"""
        try:
            return dates.day_of(now, self.tz_hours()).strftime("%Y%m%d")
        except Exception:  # noqa: BLE001
            return time.strftime("%Y%m%d", time.gmtime(float(now) + 8 * 3600))

    def _bdir(self):
        return self.path.parent / "backups"

    def _write_text(self, text, day):
        """真写盘（存档循环里在线程里跑；force 的在事件循环里跑）→ "" = 写成了，否则是出错的原因（不往外抛）。
        每天第一次写之前把旧文件复制成 backups/memory.bak-年月日.json（留 3 份；坏的、读不了的不进备份 —— fishkit 的 backup_now）"""
        p = self.path
        fk = _FK
        try:
            if fk is None:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, p)
                return ""
            if self.keep > 0 and p.exists() and not (self._bdir() / f"{p.stem}.bak-{day}{p.suffix}").exists():
                fk.backup_now(p, day=day, keep=self.keep)
            fk.atomic_write_text(p, text)
            return ""
        except Exception as e:  # noqa: BLE001
            return repr(e)

    # ───── 备份 ─────
    def backups(self):
        """这份存档的备份 → [{"name", "day", "t", "size", "label"}]，新的在前（label：「2026-11-26」这种给人看的）"""
        fk = _FK
        if fk is None:
            return []
        out = []
        for b in fk.list_backups(self.path):
            b = dict(b)
            b["label"] = _bak_label(b.get("name"))
            out.append(b)
        return out

    def backup_now(self, tag=""):
        """现在就备份一份（版本迁移前、以后恢复前）→ 文件名 / ''（没有存档、存档是坏的、读不了）"""
        fk = _FK
        if fk is None or self.closed:
            return ""
        try:
            return fk.backup_now(self.path, tag, keep=self.keep + 2, day=self._day_tag(self.clock()))
        except Exception:  # noqa: BLE001
            return ""

    def _tmp_files(self):
        p = self.path
        out = []
        try:
            out = [f for f in p.parent.glob(f".{p.name}.*.tmp") if f.is_file()]
            old = p.with_suffix(".tmp")
            if old.is_file():
                out.append(old)
        except OSError:
            pass
        return out

    def _clean_tmp(self, older_than=60.0):
        """写到一半崩溃留下的临时文件：清掉一分钟以前的（别碰正在写的）"""
        for f in self._tmp_files():
            try:
                if time.time() - f.stat().st_mtime >= older_than:
                    f.unlink()
            except OSError:
                pass

    def scrub_backups(self, fn):
        """用户真删他的数据（/记忆 删、/记忆 全删、面板删禁忌）：主存档以外还留着他数据的文件也照样删（memhyg-11）。
        fn(数据) → 改过的数据 / None（这份里没有他的）；fn.raw_hit(原文)（可选）→ 读不懂的坏档里有没有他的数据：
          - backups/ 里的每日备份：能改就改；读不了、改不了的直接删（宁可少一份备份，也不留他的数据）；
          - 隔离出来的坏档（.broken）：能改就改；读不懂的（本来就是坏的 JSON）只有 raw_hit 说原文里有他的数据才删，
            不然留着 —— 坏档里是坏之前最新的那份存档，是管理员手工修复的唯一来源（没给 raw_hit 的一律留着）；
          - 写到一半留下的临时文件：一分钟以前的直接删。
        可以放进线程里跑（只碰备份文件，不碰内存里的数据）→ {"changed", "deleted"}（留着的读不懂的坏档另计 kept）"""
        out = {"changed": 0, "deleted": 0}
        if self.closed:
            return out
        fk = _FK
        baks, broken = [], []
        try:
            if fk is not None:
                baks = [self._bdir() / b["name"] for b in fk.list_backups(self.path)]
                broken = list(fk.list_broken(self.path))
            else:
                broken = [f for f in self.path.parent.glob(f"{self.path.stem}.broken.*{self.path.suffix}") if f.is_file()]
        except OSError:
            baks, broken = [], []

        def write(f, text):
            if fk is not None:
                fk.atomic_write_text(f, text)
            else:
                Path(f).write_text(text, encoding="utf-8")

        for part in (scrub_files(baks, fn, write, "delete"),
                     scrub_files(broken, fn, write, getattr(fn, "raw_hit", None), tmp=self._tmp_files())):
            out["changed"] += part["changed"]
            out["deleted"] += part["deleted"]
            if part["kept"]:
                out["kept"] = out.get("kept", 0) + part["kept"]
        return out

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
        # 忘掉了的旧说法不附（撤回了原话的旧说法会被「忘掉」：不能再从「以前记的是…」里漏出来）；
        # 并进来的孤儿条（机器人复述的同一件事）不是改口，也不附；面板改字换下来的旧文字（edited）也不附 —— 改错字不算改口
        olds = [o for o in olds if o and o.get("status") == "superseded" and not o.get("merged") and not o.get("edited")
                and now - float(o.get("changed_ts") or 0) <= within_days * 86400]
        return max(olds, key=lambda o: float(o.get("changed_ts") or 0)) if olds else None

    def _drop(self, f):
        """真删一条，连同它取代过的、同一个人的旧说法（删掉的 id 记在 last_gone：备份里也照这个删）；
        事件记录里引用了这几条的摘录一起拿掉（redact_events）"""
        gone = _chain(self.facts, [f["id"]], f.get("uid") or "") if f else set()
        sids = _sids_of(x for x in self.facts if x["id"] in gone)
        self.data["facts"] = [x for x in self.facts if x["id"] not in gone]
        _unlink_refs(self.facts, gone)   # 别的条还指着删掉的：断开
        self.last_gone = set(gone)
        self.redact(sids)
        self.changed()
        return len(gone)

    def redact(self, sids):
        """真删了这几条（#编号）：事件记录里引用它们的摘录换成「（这条后来删了）」→ 改了几条"""
        n = redact_events(self.data.get("events"), sids)
        if n:
            self.mark()
        return n

    # ───── 给用户自己看 / 删（按短编号 sid，不按第几条）─────
    def listing(self, uid, scope=None):
        """他的记忆 + 他的禁忌（列表里显示各自的 #编号）。scope=None = 所有地方（私聊里看）；给了 scope = 只看这个群的。
        他的 = 归他管的（owner_of：他说的；私聊里机器人那一侧说的也算）"""
        uid = str(uid)
        fs = [f for f in self.active(scope) if owner_of(f) == uid]
        fs.sort(key=lambda f: float(f.get("ts") or 0))
        ts = [t for t in self.data["taboos"] if str(t.get("uid")) == uid and (scope is None or t.get("scope") == scope)]
        ts.sort(key=lambda t: float(t.get("ts") or 0))
        return [("fact", f) for f in fs] + [("taboo", t) for t in ts]

    def old_count(self, uid, scope=None):
        uid = str(uid)
        return sum(
            1
            for f in self.facts
            if owner_of(f) == uid and f.get("status") != ACTIVE and (scope is None or f.get("scope") == scope)
        )

    def about_me(self, uid, scope=None):
        """别人说的关于他的（在用的；about 是他、说话人不是他）→ [条]，按记下的先后。群里只看这个群的（scope），私聊里看所有地方的"""
        uid = str(uid)
        fs = [f for f in self.active(scope) if str(f.get("about") or "") == uid and owner_of(f) != uid]
        fs.sort(key=lambda f: float(f.get("ts") or 0))
        return fs

    def forget_about(self, uid, sid, now, scope=None, why=ABOUT_FORGET_WHY):
        """他忘掉别人说的关于他的 #sid（软删：不再想起，面板能找回；不是真删 —— 那是别人说的话）→ 那一条 / None"""
        kind, x = self.find_sid(sid)
        if kind != "fact" or x is None or x not in self.about_me(uid, scope):
            return None
        return x if self.forget(x["id"], now, why=why) else None

    def forget_about_all(self, uid, now, scope=None, why=ABOUT_FORGET_WHY):
        """全删时：别人说的关于他的一起忘掉（软删）→ 忘掉了几条"""
        fs = self.about_me(uid, scope)
        for f in fs:
            f["status"], f["why"], f["faded_ts"] = "forgotten", why, float(now)
        if fs:
            self.changed()
        return len(fs)

    def delete_item(self, uid, sid, scope=None):
        """删他的 #sid 那一条 → 删掉的那一项（("fact"/"taboo", 内容)）或 None（没有这个编号 / 不是他的 / 不是这个群的）。
        只认他列表里看得到的（在用的记忆、他的禁忌）"""
        kind, x = self.find_sid(sid)
        if x is None or (scope is not None and x.get("scope") != scope):
            return None
        if kind == "fact":
            if owner_of(x) != str(uid) or x.get("status", ACTIVE) != ACTIVE:
                return None
            self._drop(x)
        else:
            if str(x.get("uid") or "") != str(uid):
                return None
            self.data["taboos"] = [t for t in self.data["taboos"] if t is not x]
            self.redact(_sids_of([x]))
            self.mark()
        return kind, x

    def delete_all(self, uid, scope=None):
        """删他的全部（在用的、已改的、忘掉的都删；私聊里机器人那一侧的也删；禁忌也删）→ (记忆条数, 禁忌条数)。
        别人说的关于他的不在这里（不是他的话）：调用方另外 forget_about_all（软删）。事件记录里引用了删掉的这些的摘录一起拿掉"""
        uid = str(uid)
        ids = _person_ids(self.facts, uid, scope)
        gone_t = [t for t in self.data["taboos"] if str(t.get("uid")) == uid and (scope is None or t.get("scope") == scope)]
        sids = _sids_of(f for f in self.facts if f["id"] in ids) | _sids_of(gone_t)
        self.data["facts"] = [f for f in self.facts if f["id"] not in ids]
        _unlink_refs(self.facts, ids)
        before = len(self.data["taboos"])
        self.data["taboos"] = [t for t in self.data["taboos"] if not any(t is g for g in gone_t)]
        self.drop_samples(uid, scope)
        self.last_gone = set(ids)
        self.redact(sids)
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

    def _head(self, f):
        """顺着 by 往后找：取代了 f 的那一串里，现在还在用的那条（f ← n1 ← n2：n2）；断了、绕圈了、最后那条不在用 → None"""
        seen, g = {f.get("id")}, self.find(f.get("by"))
        while g is not None and g.get("id") not in seen:
            if g.get("status", ACTIVE) == ACTIVE:
                return g
            if g.get("status") != "superseded":
                return None
            seen.add(g.get("id"))
            g = self.find(g.get("by"))
        return None

    def restore(self, fid, curve, now):
        """忘掉的 / 淡出的 / 已改的拿回来，从现在开始重新算（清晰度回到 1）→ True / False。
        找回的是「已改」的旧说法：取代它的那条（还在用的）换成「已改」、by 指向这条（两条矛盾的说法不会同时在用，memhyg-13④）；
        换下来的那条记在 self.last_swapped（给面板、事件记录说一声）"""
        self.last_swapped = None
        f = self.find(fid)
        if not f or f.get("status", ACTIVE) == ACTIVE:
            return False
        head = self._head(f) if f.get("status") == "superseded" and not f.get("merged") else None
        was_edit = bool(f.get("edited"))   # 面板改字换下来的旧文字：换回去以后，新的那条也按「改字」算（想起来时不附「以前记的是…」）
        f["status"] = ACTIVE
        # 找回 = 管理员认为这条没问题：「他说过不对 / 不想聊」的标记一起去掉（第 8 批，memhyg-C2）
        for k in ("why", "faded_ts", "by", "changed_ts", "merged", "disputed", "disputed_kind", "disputed_ts", "disputed_by", "avoid", "edited"):
            f.pop(k, None)
        f["g"] = max(1.0, curve.gain(f))
        f["lr"] = float(now)
        if head is not None:
            head["status"], head["by"], head["changed_ts"] = "superseded", f["id"], float(now)
            head["supersedes"] = [i for i in head.get("supersedes") or () if i != f["id"]]
            if was_edit:
                head["edited"], head["why"] = True, EDIT_WHY
            sup = list(f.get("supersedes") or [])
            if head["id"] not in sup:
                f["supersedes"] = sup + [head["id"]]
            self.last_swapped = head
        self.changed()
        return True

    def edit(self, fid, text, now, *, new_id, date=None, approx=False):
        """面板改字（memhyg-13②）：在用的那条换成新文字 → 新的那条 / None（没有这条、不在用）。
        新条是旧条的副本：谁说的、说的是谁、出处、在哪、什么时候说的、等级、遗忘曲线的进度、钉没钉都照旧；新编号、新文字。
        date：None = 日子不动；"" = 拿掉；"YYYY-MM-DD" = 换成这天（approx 跟着）—— 调用方按新文字算好（extract.edit_date）。
        「他说过不对」的标记不带过去（改过了）；他说过不想聊（avoid）照旧。
        旧条留着标「已改」：why=面板改的、edited=True（想起来时不附「以前记的是…」）、by 指向新条；面板「找回」旧条就跟新条交换"""
        f = self.find(fid)
        if not f or f.get("status", ACTIVE) != ACTIVE or not str(text or "").strip():
            return None
        skip = ("id", "sid", "text", "supersedes", "by", "why", "changed_ts", "faded_ts", "merged", "edited",
                "disputed", "disputed_kind", "disputed_ts", "disputed_by")
        g = {k: (list(v) if isinstance(v, list) else v) for k, v in f.items() if k not in skip}
        g.update(id=str(new_id), text=str(text), ts=float(now), edited_ts=float(now), status=ACTIVE, supersedes=[f["id"]])
        if date is not None:
            g.pop("date", None)
            g.pop("date_approx", None)
            if date:
                g["date"] = str(date)
                if approx:
                    g["date_approx"] = True
        self.add(g)
        f["status"], f["by"], f["changed_ts"], f["why"], f["edited"] = "superseded", g["id"], float(now), EDIT_WHY, True
        self.changed()
        return g

    def pin(self, fid, on, curve, now):
        f = self.find(fid)
        if not f:
            return False
        curve.pin(f, bool(on), now)
        self.mark()
        return True

    # ───── 撤回（memhyg-06）─────
    def recall(self, mid, scope_ok, now=None, why=RECALL_WHY, taboo_ok=None):
        """这条消息被撤回了（不管是谁撤的：群管撤回也说明这条消息没了）→ {"forgot": [条], "trimmed": [条], "taboos": [禁忌], "taboos_kept": [禁忌]}。
        mid：消息 id（字符串，int / str 都先过 norm_id 再给）；scope_ok(会话) → 这个会话是不是撤回的那条所在的地方。
          - 出处只有它的：在用的、已改的旧说法 →「忘掉」（why=原话撤回了，面板能找回）；src 留着（面板看得到出处几条）。
            本来就忘掉 / 淡出了的不动（不在用、不会想起；面板找回是管理员自己的选择）
          - 出处有好几条的：只从 src 里去掉它（别的几句还在，这条照样记得）
          - 禁忌的出处只有它的：taboo_ok(禁忌) 为真（他本人撤回的）才删（他把「别叫我 X」撤回了）；
            别人撤回的（群管清理刷屏）只从出处里去掉它，禁忌留着（taboos_kept）—— 删禁忌是真删、找不回来；
            taboo_ok 不给 = 都删（老调用方式）。出处有好几条的只去掉它
        多号部署时同一个会话（umo）下两个号的消息 id 可能撞上（每个 NapCat 各自编号）：这种极端情况会多忘掉一条，
        面板里能找回（会话 umo 里没有机器人号，没法再分）"""
        mid = str(mid or "").strip()
        out = {"forgot": [], "trimmed": [], "taboos": [], "taboos_kept": []}
        if not mid:
            return out
        now = float(self.clock() if now is None else now)
        for f in self.facts:
            src = [str(x) for x in f.get("src") or ()]
            if mid not in src or not scope_ok(f.get("scope")):
                continue
            rest = [x for x in src if x != mid]
            if rest:
                f["src"] = rest
                out["trimmed"].append(f)
            elif f.get("status", ACTIVE) in (ACTIVE, "superseded"):
                f["status"], f["why"], f["faded_ts"] = "forgotten", why, now
                out["forgot"].append(f)
        keep = []
        for t in self.data["taboos"]:
            src = [str(x) for x in t.get("src") or ()]
            if mid in src and scope_ok(t.get("scope")):
                rest = [x for x in src if x != mid]
                if not rest:
                    ok = True
                    if taboo_ok is not None:
                        try:
                            ok = bool(taboo_ok(t))
                        except Exception:  # noqa: BLE001  认不出是谁撤的：从轻（留着）
                            ok = False
                    if ok:
                        out["taboos"].append(t)
                        continue
                    out["taboos_kept"].append(t)
                t["src"] = rest
            keep.append(t)
        if out["taboos"]:
            self.data["taboos"] = keep
            self.redact(_sids_of(out["taboos"]))   # 本人撤回删掉的禁忌：「记下禁忌：…」那一句也拿掉
        # 拦下的样本（第 9 批）里出处有这条消息的：一起删（打过码的，可也是从这句话里来的）
        samples = self.data.get("blocked_samples") or []
        keep_s = [s for s in samples if not (isinstance(s, dict) and mid in [str(x) for x in s.get("mids") or ()] and scope_ok(s.get("scope")))]
        out["samples"] = len(samples) - len(keep_s)
        if out["samples"]:
            self.data["blocked_samples"] = keep_s
        if out["forgot"] or out["trimmed"]:
            self.changed()
        elif out["taboos"] or out["taboos_kept"] or out["samples"]:
            self.mark()
        return out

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

    # ───── 拦下的样本（第 9 批，memhyg-12③：面板「拦下的」只读显示）─────
    def note_samples(self, samples, scope, now=None):
        """提炼时拦下的样本存起来：samples = [{"why", "text"（调用方已经打过码）, "uids", "mids"}]；
        7 天自动清、最多 50 条（扔最早的）→ 存了几条"""
        now = float(self.clock() if now is None else now)
        cur = self.data.get("blocked_samples") or []
        lst = _fresh_samples(cur, now)
        pruned = len(lst) != len(cur)
        n = 0
        for s in samples or ():
            t = str(s.get("text") or "").strip() if isinstance(s, dict) else ""
            if not t:
                continue
            lst.append({"t": now, "why": str(s.get("why") or ""), "text": t[:SAMPLE_CHARS], "scope": str(scope or ""),
                        "uids": [str(u) for u in s.get("uids") or () if str(u or "")][:8],
                        "mids": [str(m) for m in s.get("mids") or () if str(m or "")][:8]})
            n += 1
        if n or pruned:
            self.data["blocked_samples"] = lst[-SAMPLE_MAX:]
            self.mark()
        return n

    def samples(self, now=None):
        """最近拦下的（新的在前）：只回 7 天以内的；看的时候顺手清掉过期的（只改了这一节：最多 60 秒存一次）"""
        now = float(self.clock() if now is None else now)
        cur = self.data.get("blocked_samples") or []
        lst = _fresh_samples(cur, now)
        if len(lst) != len(cur):
            self.data["blocked_samples"] = lst
            self.mark_soft()
        return list(reversed(lst))

    def drop_samples(self, uid, scope=None):
        """全删：他的那几条样本一起删（出处里有他说的话 / 跟他的私聊里的）→ 删了几条"""
        cur = self.data.get("blocked_samples") or []
        keep = [s for s in cur if not sample_of(s, uid, scope)]
        if len(keep) != len(cur):
            self.data["blocked_samples"] = keep
            self.mark()
        return len(cur) - len(keep)

    # ───── 禁忌 ─────
    def add_taboo(self, uid, who, kind, what, scope, mid, now):
        """→ True = 新记的；同一个人同一件事说第二遍只更新时间（这一句的消息 id 也记进出处：撤回其中一句，另一句还算数）"""
        uid = str(uid)
        for t in self.data["taboos"]:
            if str(t.get("uid")) == uid and t.get("kind") == kind and t.get("what") == what and t.get("scope") == scope:
                t["ts"], t["who"] = float(now), who or t.get("who")
                src = [str(x) for x in t.get("src") or ()]
                if mid and str(mid) not in src:
                    t["src"] = (src + [str(mid)])[-8:]
                self.last_taboo = t
                self.mark()
                return False
        t = {"uid": uid, "who": who, "kind": kind, "what": what, "scope": scope, "src": [str(mid)] if mid else [], "ts": float(now),
             "sid": self.new_sid()}
        self.data["taboos"].append(t)
        self.last_taboo = t   # 调用方记「记下禁忌」那一句时带上它的编号（refs：真删时拿掉那一句）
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
            self.redact([sid])
            self.mark()
            return True
        return False

    def drop_taboo(self, uid, kind, what):
        before = len(self.data["taboos"])
        gone = [t for t in self.data["taboos"] if str(t.get("uid")) == str(uid) and t.get("kind") == kind and t.get("what") == what]
        self.data["taboos"] = [t for t in self.data["taboos"] if not any(t is g for g in gone)]
        if len(self.data["taboos"]) != before:
            self.redact(_sids_of(gone))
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

    # ───── 全删的记录（攒着的聊天 pending.json 读进来时再按它删一遍）─────
    def note_wipe(self, uid, scope, now=None):
        """全删 / 群管全忘掉：记一笔（谁、哪里、什么时候）。pending.json 下次读进来时，这之前他说的那几行照样删 ——
        哪怕那一下没写成（文件被占着、刚好撞上线程里在写的旧数据、写完之前被强杀），也不会记回来。只留 72 小时"""
        now = float(self.clock() if now is None else now)
        w = self.data["pending_wipes"]
        w.append({"u": str(uid), "s": str(scope or ""), "t": now})
        self.data["pending_wipes"] = [x for x in w if isinstance(x, dict) and now - float(x.get("t") or 0) <= PENDING_WIPE_KEEP][-500:]
        self.mark()

    def wipes_since(self, now=None):
        now = float(self.clock() if now is None else now)
        return [x for x in self.data["pending_wipes"] if isinstance(x, dict) and now - float(x.get("t") or 0) <= PENDING_WIPE_KEEP]

    def note_recall(self, info, now=None):
        """撤回、而且攒着的聊天里真有那句（memhyg-06）：记一笔 {"m": 消息 id, "p": 平台, "k": group/friend, "g": 群号, "u": 私聊对方}。
        pending.json 下次读进来时那句照样删 —— 哪怕这一下立即落盘没写成。只留 72 小时、最多 500 条"""
        now = float(self.clock() if now is None else now)
        rec = {k: str(info.get(k) or "") for k in ("m", "p", "k", "g", "u")}
        if not rec["m"]:
            return
        rec["t"] = now
        w = self.data["pending_recalls"]
        w.append(rec)
        self.data["pending_recalls"] = [x for x in w if isinstance(x, dict) and now - float(x.get("t") or 0) <= PENDING_WIPE_KEEP][-500:]
        self.mark()

    def recalls_since(self, now=None):
        now = float(self.clock() if now is None else now)
        return [x for x in self.data["pending_recalls"] if isinstance(x, dict) and now - float(x.get("t") or 0) <= PENDING_WIPE_KEEP]

    # ───── 今天的数 / 记录 ─────
    def tz_hours(self):
        """现在按几时区分天（给的是函数就现取；取不到 / 填坏了按北京时间）"""
        t = self.tz
        try:
            h = float(t() if callable(t) else t)
        except Exception:  # noqa: BLE001
            return 8.0
        return h if h == h else 8.0

    def today(self, now=None):
        now = self.clock() if now is None else now
        day = _day(now, self.tz_hours())
        d = self.data["daily"]
        if d.get("day") != day:
            d.clear()
            d.update({"day": day, "calls": 0, "ok": 0, "fail": 0, "added": 0, "repeat": 0, "superseded": 0, "blocked": {}, "qq": 0, "dates": 0,
                      "lm": {}, "dropped_lines": 0})
            self.mark()
        return d

    def bump(self, key, n=1, sub=None, now=None, soft=False):
        """今天的数、累计的数 +n。soft=True：只是个统计（比如 LivingMemory 想起的那几条淡掉了几条），跟清晰度一样最多 60 秒存一次"""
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
        if soft:
            self.mark_soft()
        else:
            self.mark()

    def event(self, text, now=None, refs=()):
        """记一条事件（打过码的字）。refs：这条事件说的是哪几条（#编号），字里没写编号的（「记下禁忌：…」）靠它在真删时找到、拿掉摘录"""
        now = self.clock() if now is None else now
        ev = self.data["events"]
        e = {"t": int(now), "text": str(text)[:200]}
        r = [str(x) for x in refs or () if x is not None and str(x).strip()]
        if r:
            e["refs"] = r[:8]
        ev.append(e)
        del ev[: max(0, len(ev) - EVENTS_KEEP)]
        self.mark()
