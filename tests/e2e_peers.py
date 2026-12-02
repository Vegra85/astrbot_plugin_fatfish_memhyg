#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
端到端测试（和别的记忆插件一起装）：真的 AstrBot（4.29.4 / 4.30.0b2 都跑）+ 这个插件 + 假 QQ 端 + 假模型 + 测试里自己写的两个假插件。
竞品源码只看不跑：LivingMemory 用一个同名的假插件（版本 2.15.0、process_conversation 签名一样、有 core/base/constants 的头尾常量、
用 2.10 以后的条目头、总结的 metadata 带 profile_updates）；别的长期记忆插件用一个同名空壳（astrbot_plugin_mnemosyne）。
  第一轮（单独用）：提炼出钉住的「阿木.称呼：小鱼」→ 他只说「早」也带「## 说话的这个人」；记下禁忌
  第二轮（装了 Mnemosyne 空壳，默认「只提醒」）：日志只说一次（等过一次 30 秒的轮询）、体检出警告、面板顶上提示；两套照常一起用
  第三轮（livingmemory.other_memory = guard_only）：不提炼、不记攒着的聊天、不注入事实和「说话的这个人」，禁忌照样带
  第四轮（换成假 LivingMemory 2.15.0，召回后按遗忘曲线开着）：
    认出来、挂上写入前过滤；「能挂但没实测过」的版本有标注（日志、面板、体检）；本插件自己的提炼暂停；LM 模式下不带「## 说话的这个人」
    写入前过滤：它库里存的总结、关键事实、用户档案（profile_updates）里的判断和号码洗掉，「明天」换成日期，它自己的字段原样
    召回后的遗忘曲线认得 2.10 以后的条目头：刚写的照常注入；改成 20 天前、不重要 → 拿掉；明着问「还记得吗」→ 留着、标很模糊
    它换了认不出来的条目头：原样不动，面板和体检写「它带给模型的那段格式变了，没在做」，不再说「开」
    后台接口停用 / 启用它：on_plugin_unloaded / on_plugin_loaded 一来就重新看（不用等 30 秒的轮询）
  最后：日志里没有本插件的 Traceback；隐私守护（本插件的日志行、面板默认返回、/记忆 体检 的回复里没有测试号码和名字）
  第零轮（给了 --lm-read <真 LivingMemory 源码目录> 才有）：只读它的源码（ast 解析：不 import、不运行它的任何代码），核对假插件照着写的那几样
    还对得上 —— 版本、注入头尾常量、process_conversation 的签名、2.10 以后的条目头写法（照它的写法拼一条，本插件认得出）、profile_updates、
    插件实例上 initializer 的 memory_processor / memory_engine、记忆引擎 list_memories_page / archive_memories 的签名（lmhook.engine_ok 核对的样子）、
    配置表里记忆作用域那两项（filtering_settings.memory_scope_mode / use_session_filtering）
真 LivingMemory 要作者同意才跑：tests/e2e_astrbot.py --lm <源码目录>（版本从它的 metadata.yaml 读，不写死）。
用法：python tests/e2e_peers.py [插件目录 默认上一层] [--keep] [--alone（没有兄弟插件逻辑，忽略）] [--lm-read <LivingMemory 源码目录>]
只在临时文件夹里跑：模型是假的、QQ 端是假的、不连外网。人名、号码都是编的。
"""

import ast
import asyncio
import datetime as dt
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fakebot as fb  # noqa: E402


def _arg(name):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None


_pos = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and sys.argv[i - 1] != "--lm-read"]
PLUGIN_SRC = Path(_pos[0] if _pos else Path(__file__).resolve().parent.parent).resolve()
LM_READ = _arg("--lm-read")
KEEP = "--keep" in sys.argv
SLOW = fb.SLOW
VER = fb.meta_version(PLUGIN_SRC)
BOOT = f"{fb.TAG} {VER} 已启用"
AB_VER = fb.astrbot_version()
TZ8 = dt.timezone(dt.timedelta(hours=8))

SELF, AMU, LW = 99999, 10001, 10009
CARDS = {SELF: "机器人", AMU: "阿木", LW: "老王"}
NUMS = (SELF, AMU, LW)
NAMES = ("阿木", "老王")
LM_NAME = "astrbot_plugin_livingmemory"
LM_VER = "2.15.0"
MN_NAME = "astrbot_plugin_mnemosyne"
FMT_CHANGED = "它带给模型的那段格式变了，没在做"
R = fb.Results()
check = R.check

# 假 LivingMemory 每次总结都给这一份（写死、不调模型）：带推断、「明天」、ID 号；用户档案的更新里带判断、号码、相对日期
LM_SUMMARY = {
    "content": "我和老王聊了体检的事。老王好像不喜欢我。老王(ID: 10009)明天要去体检",
    "importance": 0.8,
    "metadata": {
        "summary": "我和老王聊了体检的事。老王好像不喜欢我。老王(ID: 10009)明天要去体检",
        "topics": ["体检"],
        "key_facts": ["老王(ID: 10009)明天要去体检", "我觉得老王对我很冷淡"],
        "sentiment": "neutral",
        "importance": 0.8,
        "profile_updates": [
            {"section": "preferences", "field": "性格", "value": "老王这个人很小气", "operation": "set", "evidence": "聊天里看出来的", "confidence": 0.6},
            {"section": "basic", "field": "QQ号", "value": "10009", "operation": "set", "evidence": "他自己说的", "confidence": 0.9},
            {"section": "status", "field": "近况", "value": "明天要去医院体检", "operation": "set", "evidence": "他自己说的", "confidence": 0.8},
            {"section": "basic", "field": "称呼", "value": "老王", "operation": "set", "evidence": "他自己说的", "confidence": 0.9},
        ],
    },
}

FAKE_LM_MAIN = '''# -*- coding: utf-8 -*-
"""测试用的假 LivingMemory（记忆卫生 e2e 写的，不是真插件）：同名、版本 2.15.0，只有记忆卫生挂得上去的那几样 ——
initializer.memory_processor.process_conversation(messages, is_group_chat, persona_id)（协程）、core/base/constants 的注入头尾、
2.10 以后的条目头（「记忆 #n · 重要性 0.80 · 时间 · 话题 …」）、总结的 metadata 带 profile_updates。
每个会话攒到两轮总结一次（只一次；内容写死在 SUMMARY 里，不调模型），存进 plugin_data 下的 fake_lm_db.json；每轮按这个会话存的条注入。
fake_lm_db.json 里 format 写 "v3"：换一种认不出来的条目头（测「格式变了」）"""

import json
import time
from datetime import datetime
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, StarTools

try:
    from astrbot.core.agent.message import TextPart
except Exception:  # noqa: BLE001
    TextPart = None

from .core.base import constants as C

NAME = "astrbot_plugin_livingmemory"
SUMMARY = json.loads(__SUMMARY__)


class _Processor:
    def __init__(self):
        self.calls = 0

    async def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        self.calls += 1
        meta = json.loads(json.dumps(SUMMARY["metadata"], ensure_ascii=False))
        return SUMMARY["content"], meta, float(SUMMARY["importance"])


class _Initializer:
    def __init__(self):
        self.memory_processor = _Processor()
        self.memory_engine = None


class FakeLivingMemory(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.initializer = _Initializer()
        self.hist = {}
        self.rounds = {}

    def _path(self):
        return Path(StarTools.get_data_dir(NAME)) / "fake_lm_db.json"

    def _db(self):
        try:
            return json.loads(self._path().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {"format": "v2", "docs": []}

    def _save(self, db):
        p = self._path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)

    @staticmethod
    def _block(docs, fmt):
        entries = []
        for i, d in enumerate(docs, 1):
            when = datetime.fromtimestamp(float(d.get("create_time") or time.time())).strftime("%Y-%m-%d %H:%M")
            imp = float(d.get("importance") or 0.5)
            topics = "、".join((d.get("metadata") or {}).get("topics") or [])
            if fmt == "v3":
                head = f"记忆 #{i} | 重要性={imp:.2f} | {when}"
            else:
                head = f"记忆 #{i} · 重要性 {imp:.2f} · {when}" + (f" · 话题 {topics}" if topics else "")
            entries.append(head + "\\n" + str(d.get("text") or ""))
        return (C.MEMORY_INJECTION_HEADER + "\\n下面是跟这次对话可能有关的长期记忆（测试用的假 LivingMemory）。\\n\\n"
                + "\\n\\n".join(entries) + "\\n\\n以上是记忆。\\n" + C.MEMORY_INJECTION_FOOTER)

    @filter.on_llm_request()
    async def handle_memory_recall(self, event: AstrMessageEvent, req: ProviderRequest):
        umo = event.unified_msg_origin
        self.hist.setdefault(umo, []).append({"role": "user", "content": str(event.message_str or ""),
                                             "sender_id": str(event.get_sender_id()), "sender_name": str(event.get_sender_name() or ""),
                                             "timestamp": time.time()})
        db = self._db()
        docs = [d for d in db.get("docs") or [] if d.get("umo") == umo]
        if docs and TextPart is not None:
            req.extra_user_content_parts.append(TextPart(text=self._block(docs, db.get("format") or "v2")).mark_as_temp())

    @filter.on_llm_response()
    async def handle_memory_reflection(self, event: AstrMessageEvent, resp):
        umo = event.unified_msg_origin
        h = self.hist.setdefault(umo, [])
        h.append({"role": "assistant", "content": str(getattr(resp, "completion_text", "") or ""), "timestamp": time.time()})
        self.rounds[umo] = self.rounds.get(umo, 0) + 1
        if self.rounds[umo] != 2:
            return
        content, meta, imp = await self.initializer.memory_processor.process_conversation(
            messages=h[-4:], is_group_chat=bool(event.get_group_id()), persona_id=None)
        db = self._db()
        docs = db.setdefault("docs", [])
        docs.append({"id": len(docs) + 1, "umo": umo, "text": content, "metadata": meta, "importance": imp, "create_time": time.time()})
        self._save(db)
        logger.info(f"[假 LivingMemory] 总结了一次，存了第 {len(docs)} 条")
'''

FAKE_LM_FILES = {
    "metadata.yaml": f"name: {LM_NAME}\ndisplay_name: LivingMemory\nauthor: e2e\nversion: {LM_VER}\n"
                     "desc: 记忆卫生 e2e 用的假 LivingMemory（只有挂得上去的那几样）\nastrbot_version: \">=4.24.2,<5\"\n",
    "main.py": FAKE_LM_MAIN.replace("__SUMMARY__", repr(json.dumps(LM_SUMMARY, ensure_ascii=False))),
    "core/__init__.py": "",
    "core/base/__init__.py": "",
    "core/base/constants.py": '# -*- coding: utf-8 -*-\nMEMORY_INJECTION_HEADER = "<RAG-Faiss-Memory>"\nMEMORY_INJECTION_FOOTER = "</RAG-Faiss-Memory>"\n',
}
FAKE_MN_FILES = {
    "metadata.yaml": f"name: {MN_NAME}\ndisplay_name: Mnemosyne 测试空壳\nauthor: e2e\nversion: 0.0.1\ndesc: 记忆卫生 e2e 用的同名空壳（什么都不做）\n",
    "main.py": "# -*- coding: utf-8 -*-\nfrom astrbot.api.star import Context, Star\n\n\nclass FakeMnemosyne(Star):\n"
               "    def __init__(self, context: Context, config=None):\n        super().__init__(context)\n",
}


def rules():
    return [
        ("以后叫我小鱼就行", lambda n: {"text": "阿木 希望别人叫他小鱼", "src": [n], "importance": 4, "key": "阿木.称呼", "pin": True}),
        ("我住在杭州", lambda n: {"text": "阿木 住在杭州", "src": [n], "importance": 4, "key": "阿木.住处"}),
    ]


def md_of(day):
    return f"{day.month:02d}-{day.day:02d}"


def lm_source_facts(src):
    """只读真 LivingMemory 的源码（ast.parse：不 import、不运行它的任何代码）→ 假插件照着写的那几样，它那边各是什么"""
    src = Path(src)
    out = {"version": "", "header": None, "footer": None, "proc": None, "proc_async": False,
           "head_fmt": False, "join": False, "time_fmt": False, "topic_fmt": False, "profile_updates": False,
           "init_cls": "", "cls_attrs": {}, "list_page": None, "archive": None, "scope_keys": set()}
    try:
        m = re.search(r"^version:\s*['\"]?v?([^'\"\s]+)", (src / "metadata.yaml").read_text(encoding="utf-8"), re.M)
        out["version"] = m.group(1) if m else ""
    except (OSError, UnicodeDecodeError):
        pass
    # 插件实例上的 self.initializer = 某个类(…)（main.py）：写入前过滤顺着 star_cls.initializer.memory_processor 找它的处理器
    try:
        for node in ast.walk(ast.parse((src / "main.py").read_text(encoding="utf-8"))):
            tgt = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if any(isinstance(t, ast.Attribute) and t.attr == "initializer" and isinstance(t.value, ast.Name) and t.value.id == "self"
                   for t in tgt) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
                out["init_cls"] = node.value.func.id
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        pass
    # 它的配置表里记忆作用域那两项（本插件读它们判断私聊记忆分不分得出会话：lmhook.scope_mode）
    try:
        fs = json.loads((src / "_conf_schema.json").read_text(encoding="utf-8")).get("filtering_settings") or {}
        out["scope_keys"] = set((fs.get("items") or {}).keys()) & {"memory_scope_mode", "use_session_filtering"}
    except (OSError, ValueError, AttributeError):
        pass
    core = src / "core"
    for p in sorted(core.rglob("*.py")) if core.is_dir() else []:
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        rel = p.relative_to(src).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):   # 每个类在方法里给 self.xxx 赋过值的属性名（找 initializer 那个类的 memory_processor / memory_engine）
                names = out["cls_attrs"].setdefault(node.name, set())
                for sub in ast.walk(node):
                    tgt = sub.targets if isinstance(sub, ast.Assign) else [sub.target] if isinstance(sub, ast.AnnAssign) else []
                    names.update(t.attr for t in tgt if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self")
            if isinstance(node, ast.Assign) and rel == "core/base/constants.py" and isinstance(node.value, ast.Constant):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id in ("MEMORY_INJECTION_HEADER", "MEMORY_INJECTION_FOOTER"):
                        out["header" if t.id.endswith("HEADER") else "footer"] = node.value.value
            elif isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name in ("list_memories_page", "archive_memories"):
                # 记忆引擎的两个公开方法（私聊记忆的列出、归档：lmhook.engine_ok 核对的样子）→ 是不是协程、按位置 / 按名字的参数
                out["list_page" if node.name == "list_memories_page" else "archive"] = {
                    "async": isinstance(node, ast.AsyncFunctionDef), "pos": [a.arg for a in node.args.posonlyargs + node.args.args][1:],
                    "kw": [a.arg for a in node.args.kwonlyargs]}
            elif isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == "process_conversation":
                out["proc"] = [a.arg for a in node.args.args]
                out["proc_async"] = isinstance(node, ast.AsyncFunctionDef)
            elif isinstance(node, ast.JoinedStr):
                lits = [v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
                specs = ["".join(c.value for c in v.format_spec.values if isinstance(c, ast.Constant))
                         for v in node.values if isinstance(v, ast.FormattedValue) and isinstance(v.format_spec, ast.JoinedStr)]
                if lits[:2] == ["记忆 #", " · 重要性 "] and ".2f" in specs:
                    out["head_fmt"] = True
                if lits and lits[0] == "话题 ":
                    out["topic_fmt"] = True
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                fv = node.func.value
                if node.func.attr == "join" and isinstance(fv, ast.Constant) and fv.value == " · ":
                    out["join"] = True
                a0 = node.args[0] if node.args else None
                if node.func.attr == "strftime" and isinstance(a0, ast.Constant) and a0.value == "%Y-%m-%d %H:%M":
                    out["time_fmt"] = True
            elif isinstance(node, ast.Constant) and node.value == "profile_updates":
                out["profile_updates"] = True
    return out


def lm_read_round(src):
    """第零轮：只读核对（不起 AstrBot）"""
    print("\n[第零轮：只读真 LivingMemory 的源码（ast 解析，不 import、不运行），核对假插件照着写的那几样]")
    sys.path.insert(0, str(PLUGIN_SRC))
    from core import lmhook, lmlayer   # 本插件自己的纯函数（core/ 不 import AstrBot）
    lf = lm_source_facts(src)
    check(lf["version"] == LM_VER, f"真 LivingMemory 的版本 {lf['version'] or '?'} 跟假插件一样（{LM_VER}）", lf["version"])
    check(lf["header"] == lmlayer.HEADER and lf["footer"] == lmlayer.FOOTER,
          "注入那段的头尾常量（core/base/constants.py）跟假插件、本插件认的一样", (lf["header"], lf["footer"]))
    check(lf["proc_async"] and (lf["proc"] or [])[1:4] == list(lmhook.PARAMS),
          "process_conversation 是协程、参数 messages / is_group_chat / persona_id（写入前过滤挂的就是它）", lf["proc"])
    check(lf["head_fmt"] and lf["join"] and lf["time_fmt"] and lf["topic_fmt"],
          "条目头：「记忆 #n · 重要性 0.00」再用「 · 」接写入时间（%Y-%m-%d %H:%M）、「话题 …」—— 假插件照这个写",
          {k: lf[k] for k in ("head_fmt", "join", "time_fmt", "topic_fmt")})
    sample = f"{lmlayer.HEADER}\n记忆 #1 · 重要性 0.80 · 2026-11-20 13:40 · 话题 体检\n老王 要去体检\n{lmlayer.FOOTER}"
    pb = lmlayer.parse_block(sample)
    check(pb and len(pb[1]) == 1 and abs(pb[1][0][2] - 0.8) < 1e-9 and pb[1][0][3],
          "照它的写法拼一条条目头：本插件认得出（重要性、写入时间）", pb)
    check(lf["profile_updates"], "它的总结 metadata 里有 profile_updates（假插件也带，写入前过滤也洗用户档案的更新）")
    attrs = lf["cls_attrs"].get(lf["init_cls"]) or set()
    check(lf["init_cls"] and {"memory_processor", "memory_engine"} <= attrs,
          f"插件实例上的 self.initializer（main.py：{lf['init_cls'] or '?'}）有 memory_processor、memory_engine 两个属性 ——"
          "本插件顺着 star_cls.initializer.memory_processor 找处理器挂写入前过滤（假插件照这个写）",
          (lf["init_cls"], sorted(a for a in attrs if a.startswith("memory_"))))
    lp, ap = lf["list_page"] or {}, lf["archive"] or {}
    by_name = set(lp.get("pos") or ()) | set(lp.get("kw") or ())
    check(lp.get("async") and set(lmhook.LIST_PARAMS) <= by_name and ap.get("async") and (ap.get("pos") or [""])[0] == "memory_ids"
          and "audit" in set(ap.get("pos") or ()) | set(ap.get("kw") or ()),
          "记忆引擎的 list_memories_page（协程，session_id / status / page / page_size 能按名字传）、archive_memories（协程，"
          "先是 memory_ids、再是 audit）跟本插件 lmhook.engine_ok 核对的一样（私聊记忆那块；2.15.0 没实测过，先不开）", (lp, ap))
    check(lf["scope_keys"] == {"memory_scope_mode", "use_session_filtering"},
          "它的配置表里有 filtering_settings.memory_scope_mode / use_session_filtering（本插件读这两项判断私聊记忆分不分得出会话）",
          sorted(lf["scope_keys"]))


async def main():
    if LM_READ:
        lm_read_round(LM_READ)
    else:
        print("  （没给 --lm-read <LivingMemory 源码目录>：这一次不对照真 LivingMemory 的源码）")
    llm = fb.FakeLLM()
    llm.extract_rules = rules()
    await llm.start()
    bot = fb.Bot(PLUGIN_SRC, "peers", llm.port, admins=[LW], self_id=SELF)
    bot.setup(plugin_cfg={"extract": {"every_rounds": 3, "daily_max": 50, "idle_min": 600.0}})
    print(f"AstrBot {AB_VER or '?'}，插件 {VER}，E2E_SLOW={SLOW:g}")
    qq = None
    replies = {}

    async def boot(n_before):
        """起 AstrBot、连上假 QQ（撞端口了换一组重来：fb.Bot.launch），等这一次启动的开机日志（撞端口那次的不算）"""
        nonlocal qq
        start_mid = qq.mid + 500 if qq is not None else 1000
        qq = await bot.launch(lambda port: fb.FakeQQ(port, SELF, cards=CARDS, nicks=CARDS))
        qq.mid = start_mid
        ok = await fb.wait_for(lambda: BOOT in bot.since_start() and bot.log_text().count(BOOT) > n_before, 120, 0.5)
        await asyncio.sleep(1.5)
        return ok

    async def restart():
        await qq.close()
        bot.stop()
        return bot.log_text().count(BOOT)

    P = lambda uid: ("p", uid)   # noqa: E731
    lm_db = bot.root / "data" / "plugin_data" / LM_NAME / "fake_lm_db.json"

    def db():
        try:
            return json.loads(lm_db.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def put_db(d):
        lm_db.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        ok = await boot(0)
        check(ok and f"{BOOT}：单独用" in bot.log_text(), f"插件加载了（{BOOT}：单独用）")

        # ═════════ 第一轮：单独用 ═════════
        print("\n[第一轮：单独用 —— 提炼出钉住的称呼，他只说「早」也带「## 说话的这个人」]")
        i0 = len(llm.extract_calls)
        for s_ in ("以后叫我小鱼就行", "我住在杭州", "好的"):
            await qq.ask(P(AMU), qq.private(AMU, s_))
        ok = await fb.wait_for(lambda: any("小鱼" in f.get("text", "") for f in bot.facts("active")), 40)
        check(ok and len(llm.extract_calls) > i0, "攒够 3 轮提炼了一次：存下了「阿木 希望别人叫他小鱼」（钉住）")
        await qq.ask(P(AMU), qq.private(AMU, "以后别叫我木头了"))
        n0 = len(llm.chat_calls)
        await qq.ask(P(AMU), qq.private(AMU, "早"))
        req = llm.last_chat(n0)
        check("## 说话的这个人" in req and "小鱼" in req and "别叫他「木头」" in req, "他只说「早」：请求里带「## 说话的这个人」（小鱼）和禁忌", req[-500:])

        # ═════════ 第二轮：Mnemosyne 空壳，只提醒 ═════════
        print("\n[第二轮：装了别的长期记忆插件（Mnemosyne 空壳），默认只提醒]")
        n_boot = await restart()
        bot.add_plugin_dir(MN_NAME, FAKE_MN_FILES)
        ok = await boot(n_boot)
        check(ok, "重启起来了（装着 Mnemosyne 空壳）")
        print("  （等 35 秒：至少过一次 30 秒的轮询，看日志是不是只说一次）")
        await asyncio.sleep(35 + 3 * SLOW)
        hits = [ln for ln in bot.our_lines() if "检测到别的长期记忆插件：Mnemosyne 长期记忆" in ln]
        check(len(hits) == 1 and "两套长期记忆会一起注入" in hits[0] and "本插件不会去关、去改它" in hits[0],
              "日志只说了一次（检测到别的长期记忆插件：两套会一起注入、一起花钱；去哪关；本插件不去改它）", hits)
        _s, d = await bot.panel("doctor", params={"force": "1"})
        it = next((x for x in ((d or {}).get("data") or {}).get("items") or [] if x.get("id") == "peer.others"), {})
        check(it.get("status") == "warn" and "Mnemosyne" in it.get("title", ""), "体检出警告（装着别的长期记忆插件）", it)
        _s, d = await bot.panel("state")
        al = ((d or {}).get("data") or {}).get("alerts") or []
        check(any(a.get("level") == "warn" and "检测到别的长期记忆插件" in a.get("text", "") for a in al), "面板顶上有一条提示", al)
        n0 = len(llm.chat_calls)
        await qq.ask(P(AMU), qq.private(AMU, "杭州最近冷不冷"))
        req = llm.last_chat(n0)
        check("## 记得的事" in req and "杭州" in req.split("## 记得的事", 1)[-1] and "## 说话的这个人" in req,
              "只提醒：本插件照常想起来、注入（两套一起用）", req[-500:])

        # ═════════ 第三轮：guard_only ═════════
        print("\n[第三轮：other_memory = guard_only —— 不提炼、不注入事实，禁忌照样带]")
        n_boot = await restart()
        bot.set_plugin("livingmemory", other_memory="guard_only")
        ok = await boot(n_boot)
        check(ok, "重启起来了（设成只留禁忌、防冒充和用户自助）")
        await fb.wait_for(lambda: any("按配置让路" in ln for ln in bot.our_lines()), 20)
        ylog = [ln for ln in bot.our_lines() if "按配置让路" in ln]
        check(len(ylog) == 1 and "只留禁忌、防冒充和用户自助" in ylog[0], "日志：检测到别的长期记忆插件，按配置让路（说一次）", ylog)
        i0 = len(llm.extract_calls)
        n0 = len(llm.chat_calls)
        await qq.ask(P(AMU), qq.private(AMU, "杭州最近冷不冷"))
        req = llm.last_chat(n0)
        check(req and "## 记得的事" not in req and "## 说话的这个人" not in req and "别叫他「木头」" in req,
              "让路时：不注入记得的事实、不带「说话的这个人」，禁忌照样带", req[-500:])
        for s_ in ("嗯", "好的吧", "那先这样"):
            await qq.ask(P(AMU), qq.private(AMU, s_))
        await asyncio.sleep(7 * SLOW)
        pl = [x.get("text") for x in bot.pend_lines(f"napcat:FriendMessage:{AMU}")]
        check(len(llm.extract_calls) == i0 and "好的吧" not in pl and "那先这样" not in pl,
              "让路时：攒够轮数也不提炼、攒着的聊天也不记", (len(llm.extract_calls) - i0, pl[-4:]))
        _s, d = await bot.panel("doctor", params={"force": "1"})
        items = ((d or {}).get("data") or {}).get("items") or []
        it = next((x for x in items if x.get("id") == "peer.others"), {})
        mi = next((x for x in items if x.get("id") == "model.extract"), {})
        check(it.get("status") == "info" and "停用了重叠的那块" in it.get("title", "") and "用不着" in mi.get("title", ""),
              "体检：装着别的长期记忆插件、停用了重叠的那块（提示）；整理记忆用的模型现在用不着", (it.get("title"), mi.get("title")))

        # ═════════ 第四轮：假 LivingMemory 2.15.0 ═════════
        print(f"\n[第四轮：换成假 LivingMemory {LM_VER}（召回后按遗忘曲线开着）]")
        n_boot = await restart()
        bot.remove_plugin_dir(MN_NAME)
        bot.set_plugin("livingmemory", other_memory="remind", recall_fade=True)
        bot.add_plugin_dir(LM_NAME, FAKE_LM_FILES)
        ok = await boot(n_boot)
        check(ok, "重启起来了（装着假 LivingMemory）")
        head = f"检测到 LivingMemory {LM_VER}：当它的卫生层 —— 写入前过滤：挂上了；召回后按遗忘曲线：开"
        got = await fb.wait_for(lambda: [ln for ln in bot.our_lines() if head in ln], 60, 0.5)
        check(got, f"认出 LivingMemory {LM_VER}、核对过版本和签名：写入前过滤挂上了、召回后按遗忘曲线开着", bot.our_lines()[-6:])
        check(got and "没实测过" in got[-1], "能挂但没实测过的版本：日志里带标注", got[-1:] if got else "")
        _s, d = await bot.panel("state")
        st = (d or {}).get("data") or {}
        lm = st.get("lm") or {}
        check(lm.get("found") and lm.get("version") == LM_VER and lm.get("tier") == "untested" and lm.get("write") and lm.get("recall")
              and st.get("mode") == "lm", "面板 state：当它的卫生层，版本、档位（能挂、没测过）、两样都开着", {k: lm.get(k) for k in ("found", "version", "tier", "write", "recall")})
        check(any(a.get("level") == "tip" and "没测过的版本" in a.get("text", "") for a in st.get("alerts") or []), "面板顶上标了「能挂、没测过的版本」", st.get("alerts"))
        _s, d = await bot.panel("doctor", params={"force": "1"})
        it = next((x for x in ((d or {}).get("data") or {}).get("items") or [] if x.get("id") == "peer.lm"), {})
        check(it.get("status") == "info" and "没实测过" in it.get("now", ""), "体检里也标了（能挂，但没实测过：提示）", it)
        i0 = len(llm.extract_calls)
        n0 = len(llm.chat_calls)
        await qq.ask(P(AMU), qq.private(AMU, "早"))
        req = llm.last_chat(n0)
        check(req and "## 说话的这个人" not in req and "别叫他「木头」" in req, "LM 模式下：不带「## 说话的这个人」（禁忌照样带）", req[-400:])

        print("\n[写入前过滤：它库里存的已经洗干净]")
        r1 = await qq.ask(P(LW), qq.private(LW, "明天要去医院体检"), timeout=40)
        r2 = await qq.ask(P(LW), qq.private(LW, "嗯嗯就这样"), timeout=40)
        got = await fb.wait_for(lambda: (db().get("docs") or [None])[0], 60, 0.5)
        check(r1 and r2 and got, "聊满两轮：它总结了一次、写进了它的库", db())
        doc = got or {}
        md = doc.get("metadata") or {}
        tm = md_of(dt.datetime.now(TZ8).date() + dt.timedelta(days=1))
        txt = str(doc.get("text") or "") + json.dumps(md.get("key_facts") or [], ensure_ascii=False) + str(md.get("summary") or "")
        check(doc and "10009" not in txt and "ID:" not in txt, "总结和关键事实：ID 号洗掉了", txt)
        check(doc and "不喜欢我" not in txt and "冷淡" not in txt, "总结和关键事实：对人的判断拿掉了", txt)
        check(doc and "明天" not in txt and tm in txt, f"总结和关键事实：「明天」换成了日期（{tm}）", txt)
        pu = md.get("profile_updates") or []
        fields = {u.get("field"): u for u in pu if isinstance(u, dict)}
        check("性格" not in fields and "QQ号" not in fields and "10009" not in json.dumps(pu, ensure_ascii=False),
              "用户档案的更新：判断（性格：很小气）和号码（QQ号）整条拿掉", pu)
        check(tm in str((fields.get("近况") or {}).get("value")) and (fields.get("称呼") or {}).get("value") == "老王"
              and (fields.get("近况") or {}).get("section") == "status",
              "用户档案的更新：近况里的「明天」换成日期，别的原样（section / operation 不动）", pu)
        fm = md.get("fatfish_memhyg") or {}
        check(fm.get("profile_dropped") == 2 and md.get("topics") == ["体检"] and md.get("importance") == 0.8,
              "metadata 里有我们的小统计（档案拦下 2 条）；它自己的字段原样", fm)
        check(len(llm.extract_calls) == i0, "本插件自己的提炼暂停了（不跟它抢着记）", len(llm.extract_calls) - i0)
        wl = next((ln for ln in bot.our_lines() if "LivingMemory 写入前洗了一道" in ln), "")
        check("用户档案的更新拦下 2 条" in wl, "日志写了洗了什么（含用户档案的更新拦下 2 条）", wl)

        print("\n[召回后按遗忘曲线：认得 2.10 以后的条目头]")
        n0 = len(llm.chat_calls)
        await qq.ask(P(LW), qq.private(LW, "体检要空腹吗"), timeout=40)
        req = llm.last_chat(n0)
        check("<RAG-Faiss-Memory>" in req and "体检" in req.split("<RAG-Faiss-Memory>")[-1] and "记得不太清" not in req and "话题 体检" in req,
              "刚写的那条：它照常注入，我们不动（清楚）", req[-500:])
        d0 = db()
        for x in d0.get("docs") or []:
            x["create_time"] = time.time() - 20 * 86400
            x["importance"] = 0.1
        put_db(d0)
        n0 = len(llm.chat_calls)
        await qq.ask(P(LW), qq.private(LW, "医院那边体检报告出来没"), timeout=40)
        req = llm.last_chat(n0)
        check(req and "<RAG-Faiss-Memory>" not in req, "改成 20 天前写的、不重要（想不起来）：它注入的那段被拿掉", req[-500:])
        n0 = len(llm.chat_calls)
        await qq.ask(P(LW), qq.private(LW, "还记得我体检的事吗"), timeout=40)
        req = llm.last_chat(n0)
        check("<RAG-Faiss-Memory>" in req and "很模糊、只记得个大概" in req and "</RAG-Faiss-Memory>" in req,
              "明着问「还记得吗」：留着、标很模糊（头尾原样）", req[-600:])

        print("\n[它换了认不出来的条目头：原样不动，面板和体检写「格式变了，没在做」]")
        d0 = db()
        d0["format"] = "v3"
        put_db(d0)
        n0 = len(llm.chat_calls)
        await qq.ask(P(LW), qq.private(LW, "体检那天要带什么"), timeout=40)
        req = llm.last_chat(n0)
        check("<RAG-Faiss-Memory>" in req and "记忆 #1 | 重要性=" in req, "认不出的条目头：它注入的那段原样不动（不乱删）", req[-400:])
        await fb.wait_for(lambda: any(FMT_CHANGED in ln for ln in bot.our_lines()), 10)
        check(any(FMT_CHANGED in ln for ln in bot.our_lines()), "日志说了一次「它带给模型的那段格式变了，没在做」")
        _s, d = await bot.panel("state")
        st = (d or {}).get("data") or {}
        lm = st.get("lm") or {}
        check(lm.get("recall") is False and lm.get("recall_why") == FMT_CHANGED
              and any(a.get("level") == "error" and "格式变了" in a.get("text", "") for a in st.get("alerts") or []),
              "面板：召回后那部分写「格式变了，没在做」（不再是「开」），顶上红条", ({k: lm.get(k) for k in ("recall", "recall_why")}, st.get("alerts")))
        _s, d = await bot.panel("doctor", params={"force": "1"})
        items = ((d or {}).get("data") or {}).get("items") or []
        it = next((x for x in items if x.get("id") == "peer.lm.recall"), {})
        check(it.get("status") == "warn" and FMT_CHANGED in it.get("now", "") and not any("召回后按遗忘曲线开着" in x.get("title", "") for x in items),
              "体检：召回后按遗忘曲线没在做（它带给模型的那段格式变了）", it)
        doc_lw = await qq.ask(P(LW), qq.private(LW, "/记忆 体检"), timeout=30)
        replies["体检（AstrBot 管理员私聊）"] = doc_lw
        check("【建议】" in doc_lw and "召回后按遗忘曲线没在做" in doc_lw and "带给模型的那段原样不动" in doc_lw,
              "/记忆 体检 的回复里也写了（十.1 的聊天格式：标题、影响、改；「现在」那半句在面板体检明细里）", doc_lw[:600])

        print("\n[后台接口停用 / 启用它：on_plugin_unloaded / on_plugin_loaded 一来就重新看]")
        s_, d = await bot.api("PATCH", f"/api/v1/plugins/{LM_NAME}/enabled", json_body={"enabled": False})
        gone = await fb.wait_for(lambda: any("LivingMemory 没在用了" in ln for ln in bot.our_lines()), 10, 0.2)
        check(s_ == 200 and gone, "停用它：马上卸下我们那一层（日志：LivingMemory 没在用了）", (s_, str(d)[:200]))
        await asyncio.sleep(2)
        n_det = len([ln for ln in bot.our_lines() if "检测到 LivingMemory" in ln])
        mark = len(bot.log_text())
        t_on = fb.now()   # 只量用了几秒（fb.now 不跟着墙上的钟往回拨）
        s_, d = await bot.api("PATCH", f"/api/v1/plugins/{LM_NAME}/enabled", json_body={"enabled": True})
        back = await fb.wait_for(lambda: len([ln for ln in bot.our_lines() if "检测到 LivingMemory" in ln]) > n_det, 10, 0.2)
        took = fb.now() - t_on
        seg = bot.log_text()[mark:]
        hook_at = seg.find("hook(on_plugin_loaded) -> astrbot_plugin_fatfish_memhyg")
        det_at = seg.find("检测到 LivingMemory")
        check(s_ == 200 and back and 0 <= hook_at < det_at and "写入前过滤：挂上了" in seg[det_at:det_at + 120],
              f"启用它：on_plugin_loaded 一来就重新挂上（{took:.1f} 秒，不用等 30 秒的轮询）", (s_, str(d)[:200], seg[-600:]))

        # ═════════ 最后：Traceback、隐私守护 ═════════
        print("\n[最后：日志里没有本插件的 Traceback；隐私守护]")
        await asyncio.sleep(2)
        t = bot.log_text()
        check(not fb.our_tracebacks(t), "日志里没有本插件的 Traceback", fb.our_tracebacks(t)[:1])
        leak = {}
        h = fb.leaks("\n".join(bot.our_lines(t)), NUMS, NAMES)
        if h:
            leak["日志"] = (h, [ln for ln in bot.our_lines(t) if fb.leaks(ln, NUMS, NAMES)][:3])
        for ep, params in (("state", None), ("list", {"status": "all"}), ("doctor", None), ("spend", None)):
            _s, d = await bot.panel(ep, params=params)
            h = fb.leaks(json.dumps(fb.strip_keys((d or {}).get("data")), ensure_ascii=False), NUMS, NAMES)
            if h:
                leak[ep] = h
        for k, v in replies.items():
            h = fb.leaks(v, NUMS, NAMES)
            if h:
                leak[k] = h
        check(not leak, "隐私守护：本插件的日志行、面板默认返回、/记忆 体检 的回复里没有测试号码和名字", leak)
        strays = bot.plugin_data_strays()
        check(not strays and (bot.data_dir() / "fishkit_mask_salt.txt").is_file(),
              "只写自己的目录（插件市场规则）：data/plugin_data 下除了本插件和测试里装的别的插件（假 LivingMemory、Mnemosyne 空壳）的目录，"
              "没有别的（不建 fatfish_common）；打码的盐在本插件自己的目录里", strays)
    finally:
        try:
            if qq is not None:
                await qq.close()
        except Exception:  # noqa: BLE001
            pass
        bot.close()
        await llm.stop()

    good = R.summary(f"AstrBot {AB_VER}" + ("" if LM_READ else "；没给 --lm-read：没对照真 LivingMemory 的源码"))
    if KEEP or not good:
        print("AstrBot 目录留着：", bot.root)
    else:
        shutil.rmtree(bot.root, ignore_errors=True)
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    asyncio.run(main())
