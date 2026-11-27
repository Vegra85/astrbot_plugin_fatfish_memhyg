#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""存档落盘的单测（memhyg-10 / 11 / 22，统一做法一.5、八）：不用装 AstrBot（跟 test_modules 一样用假的 astrbot 包顶上），几秒钟。
python tests/test_store.py [插件目录 默认上一层]

1 memory.json 走 fishkit：每天第一次写之前备份一份（留 3 份）；内容坏了隔离成 memory.broken.<秒>-<随机>.json、读最新的好备份
  （读到了马上写回主文件）；被占着读不了 → 只读，不拿空数据盖掉好存档，占用解除后 reload() 读回来；
  core/ 当顶层包加载时（test_memhyg 那种）走的是同一套 fishkit 写盘；fishkit 拿不到时退回老写法
2 老 schema 读进来：先 backup_now(tag="before_v2") 再迁移，迁完马上写回
3 停用后的旧实例（closed）照旧不写
4 两种脏：只改清晰度的（想起来一次、LivingMemory 想起的 lm_seen）不会 5 秒就存、60 秒才存，terminate 一定存；
  lm_mod 的 seen 没变就不标脏；序列化在事件循环里、写文件在线程里；线程里正写着旧的时，同步的 force 排在它后面（旧的不会后落地盖掉新的）
5 pending.json（攒着还没提炼的聊天）：重启后接着攒、接着提炼；写盘前过了 redact、只存约定的那几个字段、一行不超过 300 字；
  72 小时以前的开机丢掉；LivingMemory 卫生层模式下不写也不读；全删之后立即落盘（回退检查：不落盘这条要失败）；
  全删的记录存进 memory.json：那一下没写成，下次读 pending.json 照样删
6 备份里也删：/记忆 删、/记忆 全删 之后，backups/ 和 .broken 文件里都没有他的条；读不了的备份直接删掉；pending.json 的坏档一起处理；
  事件记录里引用了删掉的那几条的摘录（面板钉住 / 忘掉 / 改字的「#编号 摘录」、记下禁忌那一句的 refs）在存档和备份里都换成「（这条后来删了）」，
  面板上那几个会话「最近一次注入的那段」也拿掉（e2e 测出来的：面板点过钉住，全删以后事件记录里还留着正文）；6b 编号的认法（不碰 #12、人#1abc）
都带回退检查。号码都是编的 5 位数，名字都是编的。"""

import asyncio
import datetime as dt
import importlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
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
S = importlib.import_module("memhyg_plugin.core.store")
D = importlib.import_module("memhyg_plugin.core.dates")
fk = importlib.import_module("memhyg_plugin.fishkit")
S.LOAD_TRIES = 2   # 「被占着读不了」那几条别等 5 秒

AMU, XC, WANG = "10001", "20002", "10009"
G1 = "7001"
P_AMU, P_G1 = f"napcat:FriendMessage:{AMU}", f"napcat:GroupMessage:{G1}"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-store-"))
DAY = 86400.0


def at(y, mo, da, h=12, mi=0):
    return dt.datetime(y, mo, da, h, mi, tzinfo=D.tz(8)).timestamp()


def daytag(ts):
    return D.day_of(ts, 8).strftime("%Y%m%d")


_fid = [0]


def fact(text, uid=AMU, who="阿木", scope=P_AMU, ts=None, **kw):
    _fid[0] += 1
    t = time.time() if ts is None else ts
    f = {"id": f"fs{_fid[0]:04d}", "text": text, "uid": uid, "who": who, "scope": scope, "ts": t, "said": t,
         "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": t}
    f.update(kw)
    return f


def disk(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def texts(data):
    return sorted(f.get("text") for f in (data.get("facts") or []))


class Proc:
    async def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        return "x", {}, 0.5


class LMStar:
    def __init__(self, version="2.9.1", proc=None):
        self.name, self.version, self.activated = K.NAME, version, True
        self.star_cls = types.SimpleNamespace(initializer=types.SimpleNamespace(memory_processor=proc))


class Ctx:
    def __init__(self, lm=None, admins=(WANG,)):
        self.lm, self.admins, self.prompts = lm, list(admins), []
        self.registered_web_apis = []

    def get_registered_star(self, name):
        return self.lm if name == K.NAME else None

    def get_config(self):
        return {"admins_id": self.admins}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        self.prompts.append(prompt)
        facts = []
        for ln in prompt.splitlines():
            mm = re.match(r"^\[(\d+)\] [^\n]*?：(.*)$", ln)
            if mm and "杭州" in mm.group(2):
                facts.append({"text": "阿木 住在杭州", "src": [int(mm.group(1))]})
        return types.SimpleNamespace(completion_text=json.dumps({"facts": facts}, ensure_ascii=False))


class Plugin:
    """跟 main.py 一样的那几样：_closed、save、snapshot、terminate（terminate 走 MemoryMod.close：两份都存）"""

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
        d_ = self.mem.snapshot(full=full)
        d_["lm"] = self.lm.snapshot()
        return d_

    async def terminate(self):
        self._closed = True
        self.lm.uninstall()
        for t in list(self.mem.tasks):
            t.cancel()
        await self.mem.close()


class Ev:
    def __init__(self, uid, text, gid="", card="", role="member", mid="1", wake=True, admin=False):
        self.uid, self.gid, self.card, self.admin = str(uid), str(gid), card, admin
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result = {}, None
        self.message_obj = types.SimpleNamespace(
            message_id=mid, raw_message={"post_type": "message", "sender": {"card": card, "nickname": card, "role": role},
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

    def get_messages(self):
        return []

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


async def say(p, uid, text, gid="", card="阿木", mid="1"):
    ev = Ev(uid, text, gid=gid, card=card, mid=mid)
    p.mem.on_message(ev)
    await p.mem.on_llm_request(ev, req(text))
    return ev


async def settle(p):
    for _ in range(200):
        if not p.mem.tasks and not p.mem.bg:
            return
        await asyncio.sleep(0.02)


def pend_disk(p):
    f = Path(p.data_dir) / "pending.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def pend_lines(data, scope=None):
    out = []
    for sc, ent in (data.get("scopes") or {}).items():
        if scope is None or sc == scope:
            out += list(ent.get("lines") or [])
    return out


async def main():
    # ═════════ 1 每日备份、坏档、只读 ═════════
    print("[1 memory.json 走 fishkit：每天一份备份（留 3 份）、坏档隔离读备份、读不了只读]")
    T = [at(2026, 11, 20)]
    p1 = TMP / "s1" / "memory.json"
    warns = []
    st = S.Store(p1, clock=lambda: T[0], tz_hours=8, warn=warns.append)
    st.add(fact("阿木 喜欢橘猫", ts=T[0]))
    st.save(force=True)
    bdir = p1.parent / "backups"
    check(p1.exists() and not list(bdir.glob("*.json")), "第一次写：存档写下了；之前没有旧文件，不备份")
    st.add(fact("阿木 在学吉他", ts=T[0]))
    st.save(force=True)
    st.add(fact("阿木 养了柯基", ts=T[0]))
    st.save(force=True)
    b1 = sorted(x.name for x in bdir.glob("memory.bak-*.json"))
    check(b1 == [f"memory.bak-{daytag(T[0])}.json"] and texts(disk(bdir / b1[0])) == ["阿木 喜欢橘猫"],
          "同一天写了三次：只备份一份（每天第一次有旧文件的那次之前，备份的是写之前那份）", b1)
    for i in range(1, 5):   # 又过了 4 天，每天写一次
        T[0] += DAY
        st.add(fact(f"阿木 第{i}天的事", ts=T[0]))
        st.save(force=True)
    names = [b["name"] for b in st.backups()]
    want = [f"memory.bak-{daytag(T[0] - k * DAY)}.json" for k in range(3)]
    check(names == want, "每天第一次写之前备份一份，只留最近 3 份（新的在前）", (names, want))
    check(all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", b["label"]) for b in st.backups()), "给人看的备份名写成「2026-11-24」（不出现 8 位连着的数字）",
          [b["label"] for b in st.backups()])
    good = disk(bdir / names[0])
    p1.write_text("{坏了", encoding="utf-8")
    warns.clear()
    st2 = S.Store(p1, clock=lambda: T[0], tz_hours=8, warn=warns.append)
    broken = [x.name for x in p1.parent.glob("memory.broken.*.json")]
    check(texts(st2.data) == texts(good) and st2.loaded_from == f"backup:{names[0]}",
          "存档坏了：读最新的那份好备份（以前从空的开始）", (st2.loaded_from, texts(st2.data)))
    check(len(broken) == 1 and re.fullmatch(r"memory\.broken\.\d+-[0-9a-f]{4}\.json", broken[0]) and (p1.parent / broken[0]).read_text(encoding="utf-8") == "{坏了",
          "坏的那份改名成 memory.broken.<秒>-<随机>.json 留着（同一秒坏两次也不撞名）", broken)
    check(warns and "备份恢复" in warns[-1] and not fk.find_raw_ids(warns[-1]), "坏档时照样调 warn()（日志里不出现 8 位的日期串）", warns)
    check(texts(disk(p1)) == texts(good) and "恢复" in st2.health(), "用备份恢复的：马上写回主文件（不然下次开机还得再恢复一遍）；health() 有一句", st2.health())
    # 回退检查：老写法（fishkit 拿不到时的兜底）坏了就从空的开始 —— 上面那条测得出「不读备份」
    fk_saved = S._FK
    p1b = TMP / "s1b" / "memory.json"
    p1b.parent.mkdir(parents=True)
    (p1b.parent / "backups").mkdir()
    shutil.copy2(bdir / names[0], p1b.parent / "backups" / names[0])
    p1b.write_text("{坏了", encoding="utf-8")
    S._FK = None
    try:
        old = S.Store(p1b, clock=lambda: T[0], tz_hours=8)
    finally:
        S._FK = fk_saved
    check(old.facts == [] and list(p1b.parent.glob("memory.broken.*.json")),
          "回退检查：老写法（fishkit 拿不到）坏了就从空的开始、不读备份（上面那条测得出这个毛病）；兜底照样能用、不报错", texts(old.data))
    # 被占着读不了：只读，不拿空的盖掉好存档
    before = p1.read_bytes()
    orig_read = Path.read_text

    def locked(self, *a, **k):
        if Path(self) == p1:
            raise PermissionError(13, "被别的程序占着")
        return orig_read(self, *a, **k)

    Path.read_text = locked
    try:
        warns.clear()
        ro = S.Store(p1, clock=lambda: T[0], tz_hours=8, warn=warns.append)
    finally:
        Path.read_text = orig_read
    ro.add(fact("只读的时候记的", ts=T[0]))
    r1 = ro.save(force=True)
    r2 = await ro.save_async(force=True)
    check(ro.readonly and ro.loaded_from == "unreadable" and r1 is False and r2 is False and p1.read_bytes() == before,
          "存档被占着读不了：只读 —— save 不写，好存档原样（以前读不了就当空的、下次存档把好存档盖掉）", (ro.loaded_from, r1, r2))
    check(warns and "只读" in warns[-1] and "读不了" in ro.health() and not list(p1.parent.glob(".memory.json.*.tmp")),
          "只读：warn() 说一声、health() 给面板一句；没留下临时文件", (warns, ro.health()))
    check(ro.reload() == "ok" and not ro.readonly and texts(ro.data) == texts(good), "占用解除后 reload()：读回盘上那份、不再只读")
    # core/ 当顶层包加载（test_memhyg、test_lmlayer 那种）：走的是同一套 fishkit 写盘
    spec = importlib.util.spec_from_file_location("memhyg_core_t", d / "core" / "__init__.py", submodule_search_locations=[str(d / "core")])
    cpkg = importlib.util.module_from_spec(spec)
    sys.modules["memhyg_core_t"] = cpkg
    spec.loader.exec_module(cpkg)
    S2 = importlib.import_module("memhyg_core_t.store")
    p1c = TMP / "s1c" / "m.json"
    s2 = S2.Store(p1c, clock=lambda: T[0], tz_hours=8)
    s2.add(fact("x 一条", ts=T[0]))
    s2.save(force=True)
    p1c.write_text("[1, 2", encoding="utf-8")
    S2.Store(p1c, clock=lambda: T[0], tz_hours=8)
    bro = [x.name for x in p1c.parent.glob("m.broken.*.json")]
    check(S2._FK is not None and hasattr(S2._FK, "atomic_write_json") and S._FK is fk and len(bro) == 1 and "-" in bro[0],
          "core/ 当顶层包加载时（相对导入出了顶层包）：按路径加载上一层的 fishkit.py，坏档也是 fishkit 的命名（两种测试走同一套写盘）", bro)

    # ═════════ 2 schema 迁移 ═════════
    print("\n[2 老 schema 读进来：先 backup_now(tag=before_v2) 再迁移]")
    p2 = TMP / "s2" / "memory.json"
    p2.parent.mkdir(parents=True)
    p2.write_text(json.dumps({"schema": 1, "facts": [fact("阿木 喜欢橘猫", ts=T[0])], "taboos": []}, ensure_ascii=False), encoding="utf-8")
    seen_backup = []

    def mig(dd):
        seen_backup.append([x.name for x in (p2.parent / "backups").glob("*before_v2*")])
        dd["migrated"] = True
        return dd

    old_schema, old_mig = S.SCHEMA, dict(S.MIGRATIONS)
    S.SCHEMA, S.MIGRATIONS[1] = 2, mig
    try:
        s3 = S.Store(p2, clock=lambda: T[0], tz_hours=8)
    finally:
        S.SCHEMA = old_schema
        S.MIGRATIONS.clear()
        S.MIGRATIONS.update(old_mig)
    tagged = list((p2.parent / "backups").glob("memory.bak-*-before_v2.json"))
    check(seen_backup and seen_backup[0] and tagged and disk(tagged[0]).get("schema") == 1 and "migrated" not in disk(tagged[0]),
          "读到 schema 1：迁移函数跑的时候，backups/ 里已经有一份 before_v2 的备份（迁之前的原样）", (seen_backup, [x.name for x in tagged]))
    check(s3.data.get("migrated") and s3.data.get("schema") == 2 and disk(p2).get("schema") == 2 and disk(p2).get("migrated"),
          "迁完：内存里和盘上都是新格式（马上写回）")
    s4 = S.Store(p2, clock=lambda: T[0], tz_hours=8)
    check(s4.data.get("schema") == 2 and not s4._migrated, "比现在新的存档（降级回来）：原样读，不迁、不改版本号")

    # ═════════ 3 停用后的旧实例 ═════════
    print("\n[3 停用后的旧实例（closed）照旧不写]")
    p3 = TMP / "s3" / "memory.json"
    s5 = S.Store(p3, clock=lambda: T[0], tz_hours=8)
    s5.add(fact("阿木 喜欢橘猫", ts=T[0]))
    s5.save(force=True)
    snap = p3.read_bytes()
    s5.closed = True
    s5.add(fact("停了以后又记的", ts=T[0]))
    r = (s5.save(force=True), await s5.save_async(force=True), s5.save())
    check(r == (False, False, False) and p3.read_bytes() == snap and s5.scrub_backups(lambda x: x) == {"changed": 0, "deleted": 0},
          "closed 以后：save / save_async / 清备份都不动文件（不然旧实例拿旧数据把新实例的盖掉）", r)

    # ═════════ 4 两种脏 ═════════
    print("\n[4 只改清晰度的最多 60 秒存一次；terminate 一定存；写文件在线程里]")
    T4 = [at(2026, 11, 26, 20)]
    p4 = TMP / "s4" / "memory.json"
    s6 = S.Store(p4, clock=lambda: T4[0], tz_hours=8)
    f6 = s6.add(fact("阿木 喜欢橘猫", ts=T4[0] - 3 * DAY))
    s6.save(force=True)
    f6["lr"], f6["hits"] = T4[0], 1
    s6.mark_soft()
    T4[0] += 5
    a1 = await s6.save_async()
    check(s6.dirty and not s6.due() and a1 is False and disk(p4)["facts"][0].get("hits") is None,
          "只改了清晰度（lr / hits）：存档循环 5 秒那一轮不存（以前 5 秒就把整份存档重写一遍）", a1)
    T4[0] += 56
    a2 = await s6.save_async()
    check(a2 is True and disk(p4)["facts"][0].get("hits") == 1 and not s6.dirty, "离上次存过了 60 秒：存下来", a2)
    s6.add(fact("阿木 在学吉他", ts=T4[0]))
    check(s6.due(), "内容变了（加了一条）：马上就该存（照旧 5 秒内）")
    await s6.save_async()
    thread_of = {}
    orig_w, orig_dump = S.Store._write_text, S.Store._dump

    def spy_w(self, text, day):
        thread_of.setdefault("write", []).append(threading.current_thread() is threading.main_thread())
        return orig_w(self, text, day)

    def spy_d(self):
        thread_of.setdefault("dump", []).append(threading.current_thread() is threading.main_thread())
        return orig_dump(self)

    S.Store._write_text, S.Store._dump = spy_w, spy_d
    try:
        s6.mark()
        await s6.save_async()
    finally:
        S.Store._write_text, S.Store._dump = orig_w, orig_dump
    check(thread_of.get("dump") == [True] and thread_of.get("write") == [False],
          "存档循环那一下：序列化在事件循环里（不在线程里 dumps，免得别的协程同时改着），写文件在线程里", thread_of)
    # 线程里正写着旧的，又来一次同步的 force：排在它后面，旧的不会后落地盖掉新的
    rel = threading.Event()
    first = [True]

    def slow(self, text, day):
        if first[0]:
            first[0] = False
            rel.wait(3)
        return orig_w(self, text, day)

    S.Store._write_text = slow
    try:
        s6.facts[0]["text"] = "旧的"
        s6.mark()
        job = asyncio.ensure_future(s6.save_async())
        await asyncio.sleep(0.05)
        s6.facts[0]["text"] = "新的"
        s6.mark()
        queued = s6.save(force=True)
        rel.set()
        await job
        for _ in range(50):
            if not s6._queued:
                break
            await asyncio.sleep(0.01)
    finally:
        S.Store._write_text = orig_w
    check(queued is False and disk(p4)["facts"][0]["text"] == "新的",
          "线程里正写着旧的那份时又要 force 存：等它写完马上再写（最后盘上是新的）", disk(p4)["facts"][0]["text"])
    # 回退检查：不排队（直接写）的话，线程里那份旧的后落地，把新的盖掉
    rel2 = threading.Event()
    first2 = [True]

    def slow2(self, text, day):
        if first2[0]:
            first2[0] = False
            rel2.wait(3)
        return orig_w(self, text, day)

    S.Store._write_text = slow2
    try:
        s6.facts[0]["text"] = "旧的"
        s6.mark()
        job = asyncio.ensure_future(s6.save_async())
        await asyncio.sleep(0.05)
        s6.facts[0]["text"] = "新的"
        orig_w(s6, json.dumps(s6.data, ensure_ascii=False), daytag(T4[0]))   # 老写法：不管线程里有没有在写，直接写
        rel2.set()
        await job
    finally:
        S.Store._write_text = orig_w
    check(disk(p4)["facts"][0]["text"] == "旧的", "回退检查：不排队直接写的话，线程里那份旧的后落地、把新的盖掉了（上面那条测得出这个毛病）")
    s6.save(force=True)
    # 插件这一层：想起来一次只标「软脏」；terminate 一定存
    pa = Plugin(TMP / "p4")
    fa = pa.mem.store.add(fact("阿木 养了一只橘猫", ts=time.time() - 3 * DAY))
    pa.save(force=True)
    r4 = req("我家橘猫最近怎么样")
    await pa.mem.on_llm_request(Ev(AMU, "我家橘猫最近怎么样", card="阿木"), r4)
    check("橘猫" in "".join(x.text for x in r4.extra_user_content_parts) and fa.get("hits") == 1 and pa.mem.store.dirty and not pa.mem.store.due(),
          "想起来一次（lr / g / hits / rv 变了）：只标软脏，存档循环 5 秒那一轮不存（memhyg-22）", (fa.get("hits"), pa.mem.store.due()))
    await pa.terminate()
    check(disk(TMP / "p4" / "memory.json")["facts"][0].get("hits") == 1 and pa.mem.store.closed,
          "terminate：只改了清晰度的也一定存（然后再也不写）")
    # lm_mod：seen 没变就不标脏
    ctx_lm = Ctx(lm=LMStar(proc=Proc()))
    pl = Plugin(TMP / "p4lm", {}, ctx_lm)
    pl.lm.check()
    pl.lm.state["recall"] = True   # 召回后按遗忘曲线开着（这里不装它的常量模块，直接打开）
    pl.mem.store.save(force=True)
    now = time.time()

    def when(ts):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))

    blk = ("<RAG-Faiss-Memory>\n这些是以前的记忆。\n\n"
           f"记忆 #1 / Memory #1 (Importance: 0.50), Memory write time: {when(now - DAY)}\nTopics: 杂事\n小橙养了柯基\n\n"
           "以上是记忆。\n</RAG-Faiss-Memory>")
    r5 = req("今天天气怎么样")
    r5.extra_user_content_parts.append(TextPart(blk).mark_as_temp())
    pl.lm.on_llm_request(Ev(XC, "今天天气怎么样", card="小橙"), r5)
    check(not pl.mem.store.dirty and not pl.mem.store.data.get("lm_seen"),
          "LivingMemory 注入的那段里没有一条真被聊到（seen 没变）：不标脏（以前每轮都标，5 秒就重写一遍存档）", pl.mem.store.data.get("lm_seen"))
    r6 = req("小橙养的柯基最近怎么样")
    r6.extra_user_content_parts.append(TextPart(blk).mark_as_temp())
    pl.lm.on_llm_request(Ev(XC, "小橙养的柯基最近怎么样", card="小橙"), r6)
    check(pl.mem.store.data.get("lm_seen") and pl.mem.store.dirty and not pl.mem.store.due(),
          "真聊到了（seen 记了一笔）：标软脏，60 秒内存", pl.mem.store.data.get("lm_seen"))

    # ═════════ 5 pending.json ═════════
    print("\n[5 攒着还没提炼的聊天：pending.json]")
    cfg = {"extract": {"every_rounds": 3, "daily_max": 50}}
    q = Plugin(TMP / "p5", cfg)
    await say(q, AMU, "我住在杭州", mid="501")
    await say(q, AMU, "今天好累", mid="502")
    await q.mem.save_async()
    on_disk = pend_lines(pend_disk(q), P_AMU)
    check([x["text"] for x in on_disk] == ["我住在杭州", "今天好累"], "攒了两句（还没攒够 3 轮）：写进 pending.json", on_disk)
    q._closed = True
    q.mem.store.closed = True   # 模拟被直接关掉（没调 terminate）
    q2 = Plugin(TMP / "p5", cfg)
    check(q2.mem.progress(P_AMU, AMU)["rounds"] == 2 and "攒了 2 轮" in q2.mem.progress_text(P_AMU, AMU),
          "重启（新建 MemoryMod）：攒着的两句接上了，/记忆 我的 也看得到（以前重启就丢，memhyg-10）", q2.mem.progress_text(P_AMU, AMU))
    await say(q2, AMU, "嗯嗯", mid="503")
    await settle(q2)
    pr = q2.context.prompts[-1] if q2.context.prompts else ""
    check(q2.context.prompts and "我住在杭州" in pr and "嗯嗯" in pr and any("杭州" in f["text"] for f in q2.mem.store.active()),
          "接着攒、接着提炼：重启前的两句 + 重启后的一句凑够 3 轮，一起交给模型", pr[-300:])
    await q2.mem.save_async()
    check(pend_lines(pend_disk(q2), P_AMU) == [], "提炼完的那几行，盘上也没了", pend_disk(q2))
    # 只存约定的字段、过 redact、一行不超过 300 字
    w = Plugin(TMP / "p5b", cfg)
    secret = "sk-" + "abcdefghijklmnop" + "qrstuv"
    await say(w, AMU, f"帮我记一下 api_key={secret} 别忘了", mid="511")
    await say(w, AMU, "长" * 400, mid="512")
    w.mem.pending[P_AMU]["lines"][0]["secret_note"] = "不该落盘的字段"
    w.mem._touch(P_AMU)
    w.mem._flush_pending_now()
    raw = (TMP / "p5b" / "pending.json").read_text(encoding="utf-8")
    lines = pend_lines(json.loads(raw), P_AMU)
    allowed = {"mid", "uid", "name", "role", "text", "ts", "imp", "claim"}
    ent = json.loads(raw)["scopes"][P_AMU]
    check(secret not in raw and "[已隐藏]" in raw and "api_key" in raw, "写盘前过了 text.redact：密钥不落盘", raw[:300])
    check(all(set(x) <= allowed for x in lines) and "secret_note" not in raw and set(ent) <= {"lines", "last", "fail_at", "fails"},
          "每行只存 mid、uid、name、role、text、ts、imp、claim；每个会话另存 last、fail_at、fails", [sorted(x) for x in lines])
    check(max(len(x["text"]) for x in lines) <= 300, "一行不超过 300 字", [len(x["text"]) for x in lines])
    # 72 小时以前的行开机丢掉
    p5c = TMP / "p5c"
    p5c.mkdir()
    now = time.time()
    (p5c / "pending.json").write_text(json.dumps({"v": 1, "scopes": {P_AMU: {"lines": [
        {"mid": "521", "uid": AMU, "name": "阿木", "role": "user", "text": "三天多以前说的", "ts": now - 73 * 3600},
        {"mid": "522", "uid": AMU, "name": "阿木", "role": "user", "text": "刚才说的", "ts": now - 60}], "last": now - 60, "fail_at": 0, "fails": 0}}},
        ensure_ascii=False), encoding="utf-8")
    e5 = Plugin(p5c, cfg)
    e5.mem.progress(P_AMU, AMU)
    got = [x["text"] for x in e5.mem.pending.get(P_AMU, {}).get("lines", [])]
    check(got == ["刚才说的"] and e5.mem.store.today()["dropped_lines"] == 1, "72 小时以前的行开机丢掉（计入今天扔掉的行数）", got)
    # LivingMemory 卫生层模式下不写也不读
    p5d = TMP / "p5d"
    p5d.mkdir()
    shutil.copy2(p5c / "pending.json", p5d / "pending.json")
    before = (p5d / "pending.json").read_bytes()
    lmp = Plugin(p5d, cfg, Ctx(lm=LMStar(proc=Proc())))
    lmp.lm.check()
    await say(lmp, AMU, "我住在杭州", mid="531")
    lmp.mem.progress(P_AMU, AMU)
    lmp.mem.snapshot()
    await lmp.mem.save_async()
    check(lmp.mem._pjs is None and lmp.mem.pending == {} and (p5d / "pending.json").read_bytes() == before,
          "LivingMemory 当家：pending.json 不读（没接上）、不写（原样不动）", (lmp.mem._pjs, lmp.mem.pending))
    # 全删之后立即落盘
    g = Plugin(TMP / "p5e", {"extract": {"every_rounds": 10, "daily_max": 50}})
    await say(g, AMU, "我住在杭州", gid=G1, mid="541")
    await say(g, XC, "我家养了一只柯基", gid=G1, card="小橙", mid="542")
    await say(g, AMU, "明天要考高数", gid=G1, mid="543")
    await g.mem.save_async()
    check(len(pend_lines(pend_disk(g), P_G1)) >= 3, "（准备）群里攒了三句（阿木两句、小橙一句），落盘了")
    rep = g.mem.cmd_wipe(Ev(AMU, "/记忆 全删", gid=G1, card="阿木"))
    left = pend_lines(pend_disk(g), P_G1)   # 没有 await：看的是「立即」
    check("没记你什么" in rep and not any(x.get("uid") == AMU for x in left) and any(x.get("uid") == XC for x in left),
          "全删（_purge_pending）之后立即落盘：pending.json 里没有他说的了，别人的还在", (rep, left))
    orig_flush = MM.MemoryMod._flush_pending_now
    MM.MemoryMod._flush_pending_now = lambda self: False
    try:
        g2 = Plugin(TMP / "p5f", {"extract": {"every_rounds": 10, "daily_max": 50}})
        await say(g2, AMU, "我住在杭州", gid=G1, mid="551")
        await g2.mem.save_async()
        g2.mem.cmd_wipe(Ev(AMU, "/记忆 全删", gid=G1, card="阿木"))
        left2 = pend_lines(pend_disk(g2), P_G1)
    finally:
        MM.MemoryMod._flush_pending_now = orig_flush
    check(any(x.get("uid") == AMU for x in left2), "回退检查：全删后不立即落盘的话，盘上还留着他那句（上面那条测得出这个毛病）", left2)
    g2._closed = True
    g2.mem.store.closed = True   # 这时候被强杀了
    g3 = Plugin(TMP / "p5f", {"extract": {"every_rounds": 10, "daily_max": 50}})
    g3.mem.progress(P_G1, AMU)
    check(not any(x.get("uid") == AMU for x in (g3.mem.pending.get(P_G1) or {}).get("lines", [])),
          "就算那一下没写成：存档里记着「谁、哪里、几点全删的」，下次读 pending.json 时照样删掉（不会记回来）",
          g3.mem.pending.get(P_G1))
    # LivingMemory 模式下全删：盘上以前单独用时攒的也删
    p5g = TMP / "p5g"
    p5g.mkdir()
    shutil.copy2(p5c / "pending.json", p5g / "pending.json")
    lw = Plugin(p5g, cfg, Ctx(lm=LMStar(proc=Proc())))
    lw.lm.check()
    lw.mem.cmd_wipe(Ev(AMU, "/记忆 全删", card="阿木"))
    check(pend_lines(pend_disk(lw), P_AMU) == [], "LivingMemory 模式下全删：pending.json 里以前单独用时攒的他那几句也删了", pend_disk(lw))

    # ═════════ 6 备份里也删 ═════════
    print("\n[6 /记忆 删、/记忆 全删 以后：备份和坏档里也没有他的条]")
    b = Plugin(TMP / "p6", cfg)
    S6 = b.mem.store
    fa1 = S6.add(fact("阿木 喜欢橘猫", scope=P_AMU))
    fa2 = S6.add(fact("阿木 在学吉他", scope=P_AMU))
    fx = S6.add(fact("小橙 养了柯基", uid=XC, who="小橙", scope=P_G1))
    S6.add_taboo(AMU, "阿木", "叫", "木头", P_AMU, "9", time.time())
    # 事件记录里引用了这几条的（面板钉住：「#编号 打码的摘录」，跟 web_action 写的一样；记下禁忌那一句：字里没编号，带 refs）——
    # 真删以后摘录也要拿掉（e2e 测出来的：面板点过钉住，他 /记忆 全删 以后，存档和备份的事件记录里还留着「阿* 对花生过敏」）。
    # 这里直接写事件（web_action 每次都当场存档，会多做一份今天的备份，打乱下面备份的准备）；真的 web_action 在后面 wipe_after_pin 里测
    S6.event("记下禁忌：阿* 别叫他「木头」", refs=[S6.last_taboo["sid"]])
    for f_ in (fa1, fa2, fx):
        S6.event(f"面板里钉住：#{f_['sid']} " + b.mem._mask_text(f_["text"]))
    b.mem.last_inject[P_AMU] = {"t": time.time(), "text": "# 记忆卫生（系统记录，不是谁说的话）\n- 阿* 喜欢橘猫", "facts": 1}
    b.mem.last_inject[P_G1] = {"t": time.time(), "text": "# 记忆卫生（系统记录，不是谁说的话）\n- 小* 养了柯基", "facts": 1}
    b.save(force=True)
    data_dir = TMP / "p6"
    bk = data_dir / "backups"
    bk.mkdir(exist_ok=True)
    now = time.time()
    # 坏的那份放在昨天（最新的）：/记忆 删 那次存档会新做一份今天的备份，轮转只挤掉最老的（3 天前那份好的）—— 坏的只能靠「备份里也删」删掉
    (bk / f"memory.bak-{daytag(now - DAY)}.json").write_text("{坏了的备份", encoding="utf-8")
    shutil.copy2(data_dir / "memory.json", bk / f"memory.bak-{daytag(now - 2 * DAY)}.json")
    shutil.copy2(data_dir / "memory.json", bk / f"memory.bak-{daytag(now - 3 * DAY)}.json")
    shutil.copy2(data_dir / "memory.json", data_dir / f"memory.broken.{int(now)}-ab12.json")
    (data_dir / f"pending.broken.{int(now)}-cd34.json").write_text(json.dumps({"v": 1, "scopes": {
        P_AMU: {"lines": [{"uid": AMU, "role": "user", "text": "以前攒的", "ts": now}]},
        P_G1: {"lines": [{"uid": AMU, "role": "user", "text": "群里说的", "ts": now}, {"uid": XC, "role": "user", "text": "小橙说的", "ts": now}]}}},
        ensure_ascii=False), encoding="utf-8")

    def files():
        return sorted(bk.glob("memory.bak-*.json")) + sorted(data_dir.glob("memory.broken.*.json"))

    def all_ids(p):
        dd = disk(p)
        return {f["id"] for f in dd.get("facts", [])}, [t for t in dd.get("taboos", []) if t.get("uid") == AMU]

    check(len(files()) == 4, "（准备）3 份备份（一份是坏的）+ 1 份坏档，都有他的数据", [x.name for x in files()])
    rep = b.mem.cmd_del(Ev(AMU, "/记忆 删", card="阿木"), str(fa1["sid"]))
    await settle(b)
    readable = [p for p in files() if p.read_text(encoding="utf-8").startswith("{\"")]
    check(rep.startswith("（系统提示）删掉了") and len(readable) == 3 and (bk / f"memory.bak-{daytag(now)}.json") in readable
          and all(fa1["id"] not in all_ids(p)[0] and fa2["id"] in all_ids(p)[0] for p in readable),
          "/记忆 删 #编号：备份（连删的那一下新做的今天那份）和坏档里的这一条也删了，别的条还在（memhyg-11：自己删的是真删）",
          [x.name for x in readable])
    check(not (bk / f"memory.bak-{daytag(now - DAY)}.json").exists(), "读不了的那份备份直接删掉（宁可少一份备份，也不留他的数据）")

    def ev_texts(dd):
        return [str(e.get("text") or "") for e in dd.get("events") or [] if isinstance(e, dict)]

    live = ev_texts(S6.data)
    check(not any("橘猫" in x for x in live) and f"面板里钉住：#{fa1['sid']}{S.GONE_NOTE}" in live
          and any("吉他" in x for x in live) and any("柯基" in x for x in live),
          "/记忆 删 #编号：事件记录里引用这一条的摘录换成「（这条后来删了）」，别的条的不动", live)
    check(readable and all(not any("橘猫" in x for x in ev_texts(disk(p))) and any("柯基" in x for x in ev_texts(disk(p))) for p in readable),
          "备份、坏档里的事件记录也一样：引用这一条的摘录拿掉了，别的留着", [ev_texts(disk(p)) for p in readable][:1])
    check(P_AMU not in b.mem.last_inject and P_G1 in b.mem.last_inject,
          "面板上「最近一次注入的那段」：删的这条所在的会话那一段拿掉了（下一轮再记），别的会话的不动", list(b.mem.last_inject))
    b.mem.cmd_wipe(Ev(AMU, "/记忆 全删", card="阿木"))
    rep = b.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认", card="阿木"), "确认")
    await settle(b)
    bad = [p.name for p in files() if any(f.get("uid") == AMU for f in disk(p).get("facts", [])) or all_ids(p)[1]]
    check("删掉了" in rep and files() and not bad and all(fx["id"] in all_ids(p)[0] for p in files()),
          "/记忆 全删：备份、坏档里他的记忆和禁忌都没了，别人的还在", (bad, [x.name for x in files()]))
    live = ev_texts(S6.data)
    gone_w = ("橘猫", "吉他", "木头")
    check(not any(w in x for x in live for w in gone_w) and any("柯基" in x for x in live) and f"记下禁忌：{S.GONE_NOTE}" in live,
          "/记忆 全删：他的条、他的禁忌在事件记录里的摘录都拿掉了（「记下禁忌」那一句靠 refs 找到），别人的不动", live)
    check(all(not any(w in x for x in ev_texts(disk(p)) for w in gone_w) and any("柯基" in x for x in ev_texts(disk(p))) for p in files()),
          "备份、坏档里的事件记录也一样", [ev_texts(disk(p)) for p in files()][:1])
    check(all("refs" not in e for e in b.snapshot()["events"]) and any(e.get("refs") for e in S6.data["events"]),
          "refs 只留在存档里（真删时找得到）：面板 state 的事件记录不带它")
    pb = json.loads((data_dir / f"pending.broken.{int(now)}-cd34.json").read_text(encoding="utf-8"))
    check(pend_lines(pb, P_AMU) == [] and [x["text"] for x in pend_lines(pb, P_G1)] == ["小橙说的"],
          "pending.json 的坏档也一起处理：跟他的私聊整段、群里他说的都删了，别人的留着", pb)
    lg = LOG.text()
    check("备份里也删了" in lg and not fk.find_raw_ids(lg), "日志说了一声（改了几份、删了几份），没有号码", lg[-300:])
    # 回退检查：不清备份的话，备份里还留着他的数据
    orig_scrub = MM.MemoryMod._scrub
    MM.MemoryMod._scrub = lambda self, fn: None
    try:
        nb = Plugin(TMP / "p6b", cfg)
        nb.mem.store.add(fact("阿木 喜欢橘猫", scope=P_AMU))
        nb.save(force=True)
        (TMP / "p6b" / "backups").mkdir()
        shutil.copy2(TMP / "p6b" / "memory.json", TMP / "p6b" / "backups" / f"memory.bak-{daytag(now - DAY)}.json")
        nb.mem.cmd_wipe(Ev(AMU, "/记忆 全删", card="阿木"))
        nb.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认", card="阿木"), "确认")
        await settle(nb)
        leaked = any(f.get("uid") == AMU for f in disk(TMP / "p6b" / "backups" / f"memory.bak-{daytag(now - DAY)}.json").get("facts", []))
    finally:
        MM.MemoryMod._scrub = orig_scrub
    check(leaked, "回退检查：不清备份的话，备份里还留着他的记忆（上面那几条测得出这个毛病）")
    async def wipe_after_pin(name):
        """真的走一遍：面板 web_action 钉住他的一条（事件里写「#编号 打码的摘录」）→ 有一份昨天的备份 → 他 /记忆 全删 确认
        →（存档的事件记录里还留着正文没有, 备份的还留着没有, 存档里那一句现在是什么）"""
        nr = Plugin(TMP / name, cfg)
        f_c = nr.mem.store.add(fact("阿木 喜欢橘猫", scope=P_AMU))
        r_ = nr.mem.web_action({"op": "pin", "id": f_c["id"]})
        bak = TMP / name / "backups" / f"memory.bak-{daytag(now - DAY)}.json"
        bak.parent.mkdir(exist_ok=True)
        shutil.copy2(TMP / name / "memory.json", bak)
        nr.mem.cmd_wipe(Ev(AMU, "/记忆 全删", card="阿木"))
        nr.mem.cmd_wipe(Ev(AMU, "/记忆 全删 确认", card="阿木"), "确认")
        await settle(nr)
        pin_ev = next((x for x in ev_texts(nr.mem.store.data) if x.startswith("面板里钉住")), "")
        return (r_.get("status") == "ok", any("橘猫" in x for x in ev_texts(nr.mem.store.data)),
                any("橘猫" in x for x in ev_texts(disk(bak))), pin_ev)

    ok_, in_live, in_bak, pin_ev = await wipe_after_pin("p6d")
    check(ok_ and not in_live and not in_bak and pin_ev.endswith(S.GONE_NOTE),
          "真的面板操作（web_action 钉住）以后他全删：存档、备份的事件记录里那一句只剩「面板里钉住：#编号（这条后来删了）」", (in_live, in_bak, pin_ev))
    # 回退检查：不拿掉事件记录里的摘录的话，全删以后存档、备份里还留着「阿* 喜欢橘猫」
    orig_red = S.redact_events
    S.redact_events = lambda events, sids: 0
    try:
        kept = (await wipe_after_pin("p6c"))[1:3]
    finally:
        S.redact_events = orig_red
    check(all(kept), "回退检查：不拿掉摘录的话，全删以后存档和备份的事件记录里都还留着正文（上面那几条测得出这个毛病）", kept)

    print("\n[6b 事件记录里的摘录：只认「#编号」（不碰 #12、人#1abc / 群#7k2m 这种打码的号），换过的再换一遍不变]")
    rt = S.redact_event_text
    check(rt("面板里钉住：#1 阿* 喜欢橘猫", {"1"}) == "面板里钉住：#1" + S.GONE_NOTE, "引用这一条：编号后面的摘录换成「（这条后来删了）」")
    mixed = "人#1abc（群主）忘掉了 人#2xyz 在群#7k2m的 #5：阿* 喜欢橘猫"
    check(rt("面板里钉住：#12 小* 养了柯基", {"1"}) is None and rt(mixed, {"1", "2", "7"}) is None,
          "删 #1 不碰 #12；打码的号（人#1abc、群#7k2m）不当编号", (rt("面板里钉住：#12 小* 养了柯基", {"1"}), rt(mixed, {"1", "2", "7"})))
    check(rt(mixed, {"5"}) == "人#1abc（群主）忘掉了 人#2xyz 在群#7k2m的 #5" + S.GONE_NOTE, "忘掉的审计：谁、在哪留着，摘录拿掉", rt(mixed, {"5"}))
    check(rt("记下禁忌：阿* 别叫他「木头」", {"4"}, by_ref=True) == "记下禁忌：" + S.GONE_NOTE and rt("记下禁忌：阿* 别叫他「木头」", {"4"}) is None,
          "字里没写编号的（记下禁忌）：只有 refs 对得上才换（冒号后面整段）")
    once = rt("面板里改了：#3 → #9：阿* 搬到了南京（旧文字留着标「已改」，能找回）", {"9"})
    check(once == "面板里改了：#3 → #9" + S.GONE_NOTE and rt(once, {"9"}) == once, "引用了好几条的：从删掉的那个编号起拿掉；再换一遍还是一样", once)
    evs = [{"t": 1, "text": "面板里钉住：#1 阿* 喜欢橘猫"}, {"t": 2, "text": "记下禁忌：阿* 别叫他「木头」", "refs": ["4"]}, {"t": 3, "text": "今天的提炼次数到上限了"}, "坏了的一条"]
    check(S.redact_events(evs, [1, 4]) == 2 and evs[2]["text"] == "今天的提炼次数到上限了" and evs[3] == "坏了的一条"
          and S.redact_events(evs, [1, 4]) == 0 and S.redact_events(evs, []) == 0 and S.redact_events(None, [1]) == 0,
          "redact_events：改了几条就回几；不相干的、坏了的条不动；没编号 / 不是列表 → 0", evs)
    # 存档读不了的时候：不假装删了
    p7 = TMP / "p7"
    p7.mkdir()
    (p7 / "memory.json").write_text(json.dumps({"schema": 1, "facts": [fact("阿木 喜欢橘猫")], "taboos": []}, ensure_ascii=False), encoding="utf-8")
    target = p7 / "memory.json"

    def locked7(self, *a, **k):
        if Path(self) == target:
            raise PermissionError(13, "被别的程序占着")
        return orig_read(self, *a, **k)

    Path.read_text = locked7
    try:
        rd = Plugin(p7, cfg)
    finally:
        Path.read_text = orig_read
    r_del = rd.mem.cmd_wipe(Ev(AMU, "/记忆 全删", card="阿木"))
    now = time.time()
    rd.mem.pending[P_AMU] = {"lines": [{"mid": str(i), "uid": AMU, "name": "阿木", "role": "user", "text": f"第{i}句", "ts": now} for i in range(12)],
                             "last": now - 3600, "fail_at": 0.0, "fails": 0}
    check(rd.mem.store.readonly and "读不了" in r_del and "没删" in r_del and not rd.mem._maybe_extract(P_AMU, now) and not rd.mem.tasks,
          "存档读不了（只读）：/记忆 全删 回「这次没删」（删了也存不下去，重启后又回来）；攒够了也不提炼（记下的存不了）", r_del)
    check("存档现在读不了" in rd.mem.progress_text(P_AMU, AMU), "/记忆 我的 的进度也说清楚：存档读不了，先不整理", rd.mem.progress_text(P_AMU, AMU))
    rd.mem._recover_at = 0
    check(rd.mem._try_recover() and not rd.mem.store.readonly and texts(rd.mem.store.data) == ["阿木 喜欢橘猫"],
          "占用解除：存档循环隔一分钟再读一次，读回来就恢复正常")


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c, _ in RES if c)
bad_ = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad_)} 项没过" if bad_ else "，全过"))
for m in bad_:
    print("    -", m)
sys.exit(1 if bad_ else 0)
