#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置契约 + 时区 + 「还没到的事先不忘」的单测（不用装 AstrBot：跟 test_modules 一样用假的 astrbot 包顶上，几秒钟）：
python tests/test_config.py [插件目录 默认上一层]

1 配置契约（统一做法二、九；v0.3.0 照十.3）：v0.1.0 的 28 个键都还在、类型没变、没挪组（老清单写死在下面）；每个键都归了类（常用 / 高级 / 界面）；
  照 AstrBot 的规则数新手默认能看到的项（condition 只在同一层找，没写 default 的按类型补）= 正好 5 项（「开启」收进「在哪儿用」的「显示高级项」）；
  ‼️ 不超过 3 处、都配了 hint；hint 不超过 120 字、不写版本号；labels 写短名、说明放 subtitles；
  最外层的「还要调别的」（show_section）下拉框：选哪组就只显示哪组，每组都选一遍、组里的「显示高级项」都打开 → 每一项都看得到（不显示的价格、时区除外）
2 每个键代码里都读到了（show_advanced 这种只管界面的开关除外）：配置换成会记账的字典，把各个入口走一遍，看哪个键没人读
3 版本一致：metadata.yaml 的 version 跟 main.py 的 VERSION 一样（读文件比，不写死版本号）
4 时区（统一做法一.5）：extract.tz 填了用它；留空、tz_hours 不是 8 用 tz_hours；留空、tz_hours 是 8 跟 AstrBot（改了 AstrBot 的时区，
  不重启也跟着变）；认不出退回 +8；存档的日界、给 core 的小时数、以后账本用的钟是同一个时区
5 还没到的事先不忘（forget.hold_future，memhyg-07）：日子还没到的不低于「清楚」的门槛，「约」的不低于「模糊」的门槛；过了那天从那天起
  按原曲线走；钉住的不受影响；400 天以外的不保；关掉开关跟原来一模一样；「还能记清几天」算对了；面板 / 列表写「到 12-15 之前不会淡」
都带回退检查（把被测的那条规矩去掉，对应的测试会失败）。

后面各批加配置键的规矩（照这个文件改）：
  - 只加不删：不改名、不挪组；新键一律挂高级 —— extract / main 组里的写 "condition": {"show_advanced": true}，
    别的组整组已经收在「还要调别的」里（分组上挂 "condition": {"show_section": "组的键"}）；
  - 在下面 TIER 里归好类（ADVANCED 里加一行），在 NEW_KEYS 里写上类型；
  - 代码里要真读它：第 2 节会报「没人读」；读它的入口要是不在 exercise() 里，往 exercise() 里加一步。
号码都是编的 5 位数，名字都是编的。"""

import asyncio
import copy
import datetime as dt
import importlib
import json
import math
import random
import re
import shutil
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


def skip(m, why):
    print(f"  [没测] {m}（{why}）")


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

    def isEnabledFor(self, lv):
        return True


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
C = importlib.import_module("memhyg_plugin.core.conf")
F = importlib.import_module("memhyg_plugin.core.forget")
D = importlib.import_module("memhyg_plugin.core.dates")
S = importlib.import_module("memhyg_plugin.core.store")
fk = importlib.import_module("memhyg_plugin.fishkit")

AMU, XC, WANG = "10001", "20002", "10009"
G1 = "7001"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-cfg-"))


class Ctx:
    """假的 AstrBot context：timezone 可以改（看「跟 AstrBot」是不是现取）"""

    def __init__(self, tz="Asia/Shanghai", admins=(WANG,)):
        self.tz, self.admins, self.lm = tz, list(admins), None
        self.registered_web_apis = []

    def get_registered_star(self, name):
        return None

    def get_config(self):
        cfg = {"admins_id": self.admins}
        if self.tz is not None:
            cfg["timezone"] = self.tz
        return cfg

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id, prompt, system_prompt):
        return types.SimpleNamespace(completion_text=json.dumps({"facts": []}))


class Plugin:
    def __init__(self, data_dir, config=None, ctx=None):
        self.config = config if config is not None else {}
        self.data_dir = Path(data_dir)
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
    def __init__(self, uid, text, gid="", card="", role="member", mid="1", wake=True):
        self.uid, self.gid, self.card = str(uid), str(gid), card
        self.message_str, self.is_at_or_wake_command = text, wake
        self._extra, self.result = {}, None
        self.message_obj = types.SimpleNamespace(
            message_id=mid, raw_message={"sender": {"card": card, "nickname": card, "role": role}, "message": [{"type": "text", "data": {"text": text}}]}
        )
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


def req(text):
    return types.SimpleNamespace(prompt=text, extra_user_content_parts=[])


_n = [0]


def plugin(cfg=None, tz="Asia/Shanghai"):
    _n[0] += 1
    return Plugin(TMP / f"p{_n[0]}", cfg if cfg is not None else {}, Ctx(tz=tz))


def at(y, mo, da, h=20, mi=0, tzh=8):
    return dt.datetime(y, mo, da, h, mi, tzinfo=D.tz(tzh)).timestamp()


# ═════════ 1 配置契约 ═════════
print("[1 配置契约：老键都在、分好类、新手默认只看见 5 项]")
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8-sig"))

# v0.1.0 的 28 个键（写死：哪一组、什么类型）—— 一个都不能少、类型不能变、不能挪到别的组（老用户的值会丢）
OLD_V010 = {
    "main.enabled": "bool", "main.private": "bool", "main.group": "bool", "main.groups": "list",
    "extract.provider_id": "string", "extract.every_rounds": "int", "extract.idle_min": "float", "extract.min_rounds": "int",
    "extract.daily_max": "int", "extract.group_record": "string", "extract.max_facts": "int", "extract.timeout_sec": "float",
    "extract.tz_hours": "float",
    "forget.half_life_1": "float", "forget.half_life_2": "float", "forget.half_life_3": "float", "forget.half_life_4": "float",
    "forget.half_life_5": "float", "forget.fuzzy": "float", "forget.faint": "float",
    "recall.max_inject": "int", "recall.max_chars": "int",
    "guard.impostor": "bool", "guard.protect_ids": "list", "guard.taboo": "bool",
    "livingmemory.mode": "string", "livingmemory.write_filter": "bool", "livingmemory.recall_fade": "bool",
}
OLD_GROUPS = ("main", "extract", "forget", "recall", "guard", "livingmemory")
# v0.1.0 以后加的键（只增不减）：哪一批加的写在后面
NEW_KEYS = {
    "guard.group_admin_manage": "bool",   # 第 1 批：群主 / 群管理员能管本群的记忆
    "show_advanced": "bool",              # 第 2 批：显示全部分组（只管界面）
    "extract.show_advanced": "bool",      # 第 2 批：显示这一组的高级项（只管界面）
    "extract.tz": "string",               # 第 2 批：时区（留空 = 跟 AstrBot）
    "forget.hold_future": "bool",         # 第 2 批：还没到的事先不忘
    "extract.daily_token_max": "int",     # 第 3 批：每天提炼最多用多少 token（0 = 不限）
    "extract.price_miss": "float",        # 第 3 批：价格三项（跟活人感同名同默认，只用来在面板折算钱）
    "extract.price_hit": "float",
    "extract.price_out": "float",
    "guard.recall_forget": "bool",        # 第 4 批：撤回的话不记、记下的也忘掉（memhyg-06）
    "guard.bot_ids": "list",              # 第 4 批：别家机器人的号（memhyg-24）
    "extract.explicit": "bool",           # 第 6 批：明说「记住 / 你记错了」时早点提炼（memhyg-02）
    "extract.explicit_idle_sec": "float",  # 第 6 批：明说以后停几秒提炼
    "livingmemory.other_memory": "string",  # 第 7 批：装了别的长期记忆插件时（只提醒 / 只留禁忌、防冒充和用户自助，memhyg-16）
    "recall.speaker_card": "bool",        # 第 8 批：每轮带上「说话的这个人」（memhyg-04）
    "recall.speaker_card_chars": "int",   # 第 8 批：那一节最多多少字（0 = 不带）
    "recall.reaction": "bool",            # 第 8 批：他说「你记错了」「别提了」时管用（memhyg-C2）
    "main.show_advanced": "bool",         # v0.3.0：「在哪儿用」组里的「显示高级项」（只管界面：收着「开启」总开关，统一做法十.3）
    "show_section": "string",             # v0.3.0：最外层的「还要调别的」下拉框（只管界面，换掉了「显示全部分组」）
}
# 分类：常用 = 新手默认看得到；高级 = 收在「显示高级项」后面；界面 = 只管显示的开关（代码不读）
COMMON = ["main.private", "main.group", "main.groups", "extract.provider_id", "extract.daily_max"]
UI = ["show_advanced", "extract.show_advanced", "main.show_advanced", "show_section"]
UI_KEYS = ("show_advanced", "show_section")   # 只管显示什么的开关（照契约检查：不算「新手默认能看到的」）
HIDDEN = ["extract.tz", "extract.tz_hours", "extract.price_miss", "extract.price_hit", "extract.price_out"]   # 十.3：不在配置页显示（invisible）
ADVANCED = [
    "main.enabled",
    "extract.every_rounds", "extract.idle_min", "extract.min_rounds", "extract.group_record", "extract.max_facts",
    "extract.timeout_sec", "extract.tz", "extract.tz_hours",
    "extract.daily_token_max", "extract.price_miss", "extract.price_hit", "extract.price_out",
    "extract.explicit", "extract.explicit_idle_sec",
    "forget.half_life_1", "forget.half_life_2", "forget.half_life_3", "forget.half_life_4", "forget.half_life_5",
    "forget.fuzzy", "forget.faint", "forget.hold_future",
    "recall.max_inject", "recall.max_chars", "recall.speaker_card", "recall.speaker_card_chars", "recall.reaction",
    "guard.impostor", "guard.protect_ids", "guard.taboo", "guard.group_admin_manage", "guard.recall_forget", "guard.bot_ids",
    "livingmemory.mode", "livingmemory.write_filter", "livingmemory.recall_fade", "livingmemory.other_memory",
]
TIER = {**{k: "常用" for k in COMMON}, **{k: "界面" for k in UI}, **{k: "高级" for k in ADVANCED}}
ADV_GROUPS = ("forget", "recall", "guard", "livingmemory")   # 整组收在最外层的「还要调别的」（show_section）里
TYPES = {"int", "float", "bool", "string", "text", "list", "file", "object", "template_list", "dict"}
TYPE_DEFAULT = {"int": 0, "float": 0.0, "bool": False, "string": "", "text": "", "list": [], "file": [],
                "object": {}, "template_list": [], "dict": {}}
PYT = {"int": (int,), "float": (int, float), "bool": (bool,), "string": (str,), "text": (str,), "list": (list,),
       "file": (list,), "object": (dict,), "template_list": (list,), "dict": (dict,)}
MISSING = object()


def leaves(items, path=""):
    """schema 里的每一项 → {「组.键」: 那一项}（分组本身不算）"""
    out = {}
    for k, v in items.items():
        if isinstance(v, dict) and v.get("type") == "object":
            out.update(leaves(v.get("items") or {}, path + k + "."))
        else:
            out[path + k] = v
    return out


def nodes(items, path=""):
    """每一项和每个分组 → {路径: 那一项}"""
    out = {}
    for k, v in items.items():
        out[path + k] = v
        if isinstance(v, dict) and v.get("type") == "object":
            out.update(nodes(v.get("items") or {}, path + k + "."))
    return out


def defaults(items):
    """AstrBot 加载时补出来的那份配置：写了 default 用 default，没写按类型补（config/default.py 的 DEFAULT_VALUE_MAP）"""
    out = {}
    for k, v in items.items():
        if v.get("type") == "object":
            out[k] = defaults(v.get("items") or {})
        else:
            out[k] = copy.deepcopy(v["default"]) if "default" in v else copy.deepcopy(TYPE_DEFAULT.get(v.get("type")))
    return out


def by_sel(vals, sel):
    """照 WebUI 的 getValueBySelector：「键.子键」往下找，找不到 = undefined"""
    cur = vals
    for part in str(sel).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return MISSING
    return cur


def same(a, b):
    """照 WebUI 的 !==：true 不等于 1、不等于 "true"；undefined 跟什么都不等"""
    if a is MISSING or b is MISSING:
        return False
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (list, dict)) or isinstance(b, (list, dict)):
        return False
    return type(a) is type(b) and a == b


def visible(items, vals, path="", on=True, shown=None, obvious=None):
    """照 AstrBot 的渲染规则数「能看到的项」：condition 只拿同一层的值比（组里的看同组，分组本身和最外层的看最外层）；
    invisible 不显示；分组藏了，组里的全藏。show_advanced 不算数。→ (能看到的项, 能看到的 ‼️)"""
    shown = [] if shown is None else shown
    obvious = [] if obvious is None else obvious
    for k, v in items.items():
        p = path + k
        vis = on and not v.get("invisible") and all(same(by_sel(vals, ck), cv) for ck, cv in (v.get("condition") or {}).items())
        if vis and v.get("obvious_hint") and v.get("hint"):
            obvious.append(p)
        if v.get("type") == "object":
            visible(v.get("items") or {}, vals.get(k) if isinstance(vals.get(k), dict) else {}, p + ".", vis, shown, obvious)
        elif vis and k not in UI_KEYS:
            shown.append(p)
    return shown, obvious


def open_all(vals, section="none"):
    """把每一层的 show_advanced 都打开（用户点了「显示高级项」），最外层的「还要调别的」选 section"""
    vals = copy.deepcopy(vals)

    def go(x):
        if isinstance(x, dict):
            if "show_advanced" in x:
                x["show_advanced"] = True
            for v in x.values():
                go(v)
    go(vals)
    if "show_section" in vals:
        vals["show_section"] = section
    return vals


def opened_all(schema):
    """「还要调别的」每个选项都选一遍（组里的「显示高级项」都打开），合起来能看到哪些项"""
    out = set()
    for sec in (schema.get("show_section") or {}).get("options") or ["none"]:
        got, _o = visible(schema, open_all(defaults(schema), sec))
        out |= set(got)
    return out


LEAVES = leaves(SCHEMA)
NODES = nodes(SCHEMA)
gone = [k for k in OLD_V010 if k not in LEAVES]
check(not gone, f"v0.1.0 的 {len(OLD_V010)} 个键全都还在（同一个组、同一个名字）", gone)
check(len(OLD_V010) == 28, "老清单就是 28 个键", len(OLD_V010))
changed = {k: (OLD_V010[k], LEAVES[k].get("type")) for k in OLD_V010 if k in LEAVES and LEAVES[k].get("type") != OLD_V010[k]}
check(not changed, "老键的类型一个都没变（要换类型就新加一个键，老键留着：比如 extract.tz）", changed)
check(all(isinstance(SCHEMA.get(g), dict) and SCHEMA[g].get("type") == "object" for g in OLD_GROUPS), "六个老分组都还在、还是分组")
extra = sorted(set(LEAVES) - set(OLD_V010) - set(NEW_KEYS))
check(not extra, "v0.1.0 以后加的键都登记在 NEW_KEYS 里（后面各批加键照这个来）", extra)
check(all(k in LEAVES and LEAVES[k].get("type") == t for k, t in NEW_KEYS.items()), "登记的新键都在、类型对得上",
      {k: LEAVES.get(k, {}).get("type") for k in NEW_KEYS})
check(set(TIER) == set(LEAVES) and len(TIER) == len(COMMON) + len(UI) + len(ADVANCED),
      "每个键都归了类（常用 / 高级 / 界面），没有重复、没有对不上的", (sorted(set(LEAVES) - set(TIER)), sorted(set(TIER) - set(LEAVES))))
check(all(k.split(".")[-1] in UI_KEYS for k in UI), "「界面」类只有 show_advanced / show_section（只管显示，代码不读）")

bad = []
for p, v in NODES.items():
    k = p.split(".")[-1]
    t = v.get("type")
    if t not in TYPES:
        bad.append(f"{p}: type {t}")
    if t == "object" and not isinstance(v.get("items"), dict):
        bad.append(f"{p}: 分组没有 items")
    if k == "hint":
        bad.append(f"{p}: 配置项不能叫 hint")
    if "default" in v and t in PYT and (not isinstance(v["default"], PYT[t]) or (t in ("int", "float") and isinstance(v["default"], bool))):
        bad.append(f"{p}: default 跟 type 对不上")
    if t != "object" and not v.get("description"):
        bad.append(f"{p}: 没有 description")
    if v.get("collapsed") and t != "object":
        bad.append(f"{p}: collapsed 只对分组有用")
check(not bad, "每一项的 type 是 AstrBot 认的、default 类型对、都有 description、没有叫 hint 的键", bad)

DEF = defaults(SCHEMA)
shown, obvious = visible(SCHEMA, DEF)
check(shown == COMMON, f"新手默认能看到的正好是这 {len(COMMON)} 项：私聊、群里、只在这些群 + 整理记忆用的模型 + 每天上限（「开启」收起来了）", shown)
check(len(shown) <= 8, "默认能看到的不超过 8 项（统一做法二.2）", len(shown))
check(set(shown) == {k for k, t in TIER.items() if t == "常用"} and not (set(shown) & set(ADVANCED)), "常用的都看得到、高级的一个都不露")
check(obvious == ["main", "extract.provider_id"] and len(obvious) <= 3,
      "‼️ 只给两处：main 分组（第一次用）、extract.provider_id（最该选）", obvious)
all_obv = [p for p, v in NODES.items() if v.get("obvious_hint")]
check(all(NODES[p].get("hint") for p in all_obv) and set(all_obv) == set(obvious), "写了 obvious_hint 的都配了 hint（没 hint 不显示 ‼️），藏起来的项里也没多写", all_obv)
mh, ph = SCHEMA["main"].get("hint", ""), SCHEMA["extract"]["items"]["provider_id"]
check(mh.startswith("管在哪儿记：") and "第一次用：" in mh and "便宜" in mh and "/记忆 体检" in mh and "「正常」" in mh and "LivingMemory" not in mh
      and len(mh) <= 80 and SCHEMA["main"].get("obvious_hint") and not NODES["main.enabled"].get("obvious_hint"),
      "「第一次用」那句（‼️，默认露出的第一块「在哪儿用」）：先说这一块管什么（十一.7），再说选便宜的模型、发 /记忆 体检、写着「正常」就好；"
      "不超过 80 字；第一屏不提 LivingMemory", mh)
check(ph.get("hint", "").startswith("最该选的一项：") and "留空 = 用对话模型（往往最贵）" in ph.get("hint", "")
      and "选个便宜的" in ph.get("description", "") and ph.get("_special") == "select_provider",
      "整理记忆用的模型：hint 开头「最该选的一项：」、写明留空 = 对话模型（往往最贵）、描述带「选个便宜的」、用 select_provider", ph)
opened = opened_all(SCHEMA)
check(opened == set(LEAVES) - set(UI) - set(HIDDEN),
      "「还要调别的」每一组都选一遍、组里的「显示高级项」都打开 → 每一项都看得到（不显示的价格、时区除外；condition 指的键都在同一层、值对得上）",
      (sorted(set(LEAVES) - set(UI) - set(HIDDEN) - opened), sorted(opened & set(HIDDEN))))
sa = [p for p in NODES if p.split(".")[-1] == "show_advanced"]
check(sorted(sa) == sorted(["show_advanced", "extract.show_advanced", "main.show_advanced"])
      and all(NODES[p].get("type") == "bool" and NODES[p].get("default") is False for p in sa)
      and SCHEMA["show_advanced"].get("invisible") is True
      and NODES["extract.show_advanced"].get("description") == NODES["main.show_advanced"].get("description") == "显示高级项",
      "三个 show_advanced：bool、默认关；最外层老的「显示全部分组」藏起来（键留着）；组里的统一叫「显示高级项」（十.3）")
check(all("照样生效" in NODES[p].get("hint", "") for p in ("extract.show_advanced", "main.show_advanced")),
      "「显示高级项」的 hint 说清「关着只是收起来、改过的照样生效」")
ss = SCHEMA.get("show_section") or {}
grp_names = [str(SCHEMA[g].get("description") or "").split("（", 1)[0].strip() for g in ADV_GROUPS]
check(ss.get("type") == "string" and ss.get("default") == "none" and ss.get("options") == ["none"] + list(ADV_GROUPS)
      and ss.get("labels") == ["不调"] + grp_names and ss.get("description") == "还要调别的"
      and ss.get("hint") == "选哪块就只显示哪块；不调 = 收起来，改过的照样生效。" and list(SCHEMA).index("show_section") == list(SCHEMA).index("show_advanced") + 1,
      "「还要调别的」：string、默认 \"none\"（不调）、选项是四个收起来的分组（labels 是分组的中文名）、description / hint 照十.3", ss)
check(all(SCHEMA[g].get("condition") == {"show_section": g} and not SCHEMA[g].get("collapsed") for g in ADV_GROUPS),
      "forget / recall / guard / livingmemory 整组挂「还要调别的」（选了就直接摊开：去掉 collapsed）")
check(NODES["main.enabled"].get("condition") == {"show_advanced": True} and list(SCHEMA["main"]["items"])[-2:] == ["show_advanced", "enabled"]
      and SCHEMA["main"].get("description") == "在哪儿用",
      "「开启」总开关收进「在哪儿用」组里的「显示高级项」（十.3），组名不再写「总开关」")
check(sorted(p for p, v in NODES.items() if v.get("invisible")) == sorted(HIDDEN + ["show_advanced"]),
      "不在配置页显示的（invisible）：价格三项、时区两项、老的「显示全部分组」；别的都看得见", sorted(p for p, v in NODES.items() if v.get("invisible")))
ext = SCHEMA["extract"]["items"]
check(all(ext[k.split(".", 1)[1]].get("condition") == {"show_advanced": True} for k in ADVANCED if k.startswith("extract.")),
      "extract 组里的高级项都挂组内的 show_advanced", [k for k in ADVANCED if k.startswith("extract.") and ext[k.split(".", 1)[1]].get("condition") != {"show_advanced": True}])
check(all(not ext[k.split(".", 1)[1]].get("condition") for k in COMMON if k.startswith("extract.")) and not SCHEMA["main"].get("condition"),
      "常用的项没挂 condition")
long_h = {p: len(v["hint"]) for p, v in NODES.items() if len(str(v.get("hint") or "")) > 120}
check(not long_h, "hint 都不超过 120 字（细节写 README）", long_h)
VER = re.compile(r"(?i)\bv\d+\.\d+|\d+\.\d+\.(?:\d+|x)\b|测过")
ver_h = {p: v.get("hint") for p, v in NODES.items() if VER.search(str(v.get("hint") or "")) or VER.search(str(v.get("description") or ""))}
check(not ver_h, "描述和 hint 里不写版本号（「测过 2.9.x」挪进 README）", ver_h)
opt_bad = []
for p, v in NODES.items():
    if "options" not in v:
        continue
    o = v["options"]
    if v.get("default") not in o:
        opt_bad.append(f"{p}: default 不在 options 里")
    for fld in ("labels", "subtitles") if p != "show_section" else ("labels",):   # 「还要调别的」只有短名，不要说明
        if not isinstance(v.get(fld), list) or len(v[fld]) != len(o):
            opt_bad.append(f"{p}: {fld} 跟 options 不一样多")
    if any(len(str(x)) > 12 for x in v.get("labels") or ()):
        opt_bad.append(f"{p}: labels 太长（说明放 subtitles）")
check(not opt_bad, "选项：labels 是短名（≤ 12 字）、说明放 subtitles、条数跟 options 一样、default 在 options 里", opt_bad)
check(ext["group_record"]["options"] == ["involved", "all"] and NODES["livingmemory.mode"]["options"] == ["auto", "ignore"],
      "选项存的值没变（involved / all、auto / ignore），只改了显示的字")
fz, ft = NODES["forget.fuzzy"], NODES["forget.faint"]
check(all(x.get("slider", {}).get("min") == 0 and x["slider"].get("max") == 1 and 0 <= x["default"] <= 1 for x in (fz, ft)),
      "fuzzy、faint 用 0~1 的滑块（代码里照样夹范围）", (fz.get("slider"), ft.get("slider")))
# 回退检查：数「能看到几项」的这段真数得出毛病 —— 去掉 forget 组的 condition，forget 的 8 项就露出来了
mut = copy.deepcopy(SCHEMA)
mut["forget"].pop("condition")
mshown, _ = visible(mut, defaults(mut))
mut2 = copy.deepcopy(SCHEMA)
mut2["extract"]["items"]["every_rounds"]["condition"] = {"show_advanced": "true"}   # 字符串 "true" 不等于 true（WebUI 用 !==）
m2open = opened_all(mut2)
mut3 = copy.deepcopy(SCHEMA)
mut3["recall"]["condition"] = {"advanced": True}   # 分组本身只看最外层：最外层没有这个键 → 永远不显示
m3open = opened_all(mut3)
check(len(mshown) == len(COMMON) + 8 and "extract.every_rounds" not in m2open and not any(p.startswith("recall.") for p in m3open),
      "回退检查：去掉一组的 condition → 多露 8 项；condition 写成字符串 \"true\"、指向同一层没有的键 → 永远看不到（上面几条测得出这些毛病）",
      (len(mshown), "extract.every_rounds" in m2open, [p for p in m3open if p.startswith("recall.")]))
mut4 = copy.deepcopy(SCHEMA)
mut4["extract"]["items"]["max_facts"]["obvious_hint"] = True
mut4["extract"]["items"]["max_facts"].pop("condition")
mut4["forget"]["obvious_hint"] = True
_s4, o4 = visible(mut4, defaults(mut4))
check(o4 == ["main", "extract.provider_id", "extract.max_facts"], "回退检查：露出来的项多写一处 ‼️ 数得到；藏起来的分组（没 hint）不算", o4)

# ═════════ 2 每个键代码里都读到了 ═════════
print("\n[2 每个键代码里都读到了（show_advanced 只管界面，不算）]")


class Track(dict):
    """配置的一个分组：谁读了哪个键记下来"""

    def __init__(self, group, data, seen):
        super().__init__(data)
        self.group, self.seen = group, seen

    def get(self, k, default=None):
        self.seen.add(f"{self.group}.{k}")
        return super().get(k, default)

    def __getitem__(self, k):
        self.seen.add(f"{self.group}.{k}")
        return super().__getitem__(k)

    def __contains__(self, k):
        self.seen.add(f"{self.group}.{k}")
        return super().__contains__(k)


def tracked_config(seen):
    cfg = {}
    for k, v in DEF.items():
        cfg[k] = Track(k, v, seen) if isinstance(v, dict) else v
    return cfg


async def exercise(p):
    """把读配置的入口都走一遍（后面各批加了键、读它的地方不在这里 → 往这里加一步）"""
    mem, lm = p.mem, p.lm
    priv = Ev(AMU, "我住在杭州，养了一只橘猫", card="阿木")
    grp = Ev(XC, "以后别叫我木头了", gid=G1, card="小橙")
    mem.on()
    mem.allowed(priv)
    mem.allowed(grp)
    mem.scope_on(grp.unified_msg_origin)
    mem.tz()
    mem.tz_info()
    mem.curve()
    mem.protected_ids(G1)
    mem.on_message(grp)                   # 防冒充、禁忌、群里记哪些话
    mem.manage_role(grp)                  # 群主 / 群管理员能不能管
    mem._no_view_right(grp)
    now = time.time()
    mem.store.add({"id": "fcfg1", "text": "阿木 养了一只橘猫", "uid": AMU, "who": "阿木", "scope": priv.unified_msg_origin,
                   "ts": now, "said": now, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": now})
    await mem.on_llm_request(priv, req("我家橘猫最近怎么样"))   # 想起几条：每轮最多带几条、多少字
    mem.progress(priv.unified_msg_origin, AMU)
    mem.progress_text(priv.unified_msg_origin, AMU)
    await mem._extract(priv.unified_msg_origin)               # 提炼：用哪个模型、一次最多几条、最多等几秒
    mem.snapshot()
    lm.check()
    lm.snapshot()
    mem.cmd_mine(priv)
    xp = Ev(AMU, "记住我对花生过敏", card="阿木", mid="2")   # 明说「记住」（第 6 批：extract.explicit、explicit_idle_sec）
    mem.on_message(xp)
    await mem.on_llm_request(xp, req("记住我对花生过敏"))
    mem._maybe_extract(xp.unified_msg_origin, time.time() + 3600, idle=True)
    for t in list(mem.tasks):
        await t
    rc = Ev(AMU, "", card="阿木")                       # 撤回通知（第 4 批：guard.recall_forget）
    rc.message_obj.raw_message = {"post_type": "notice", "notice_type": "friend_recall", "user_id": AMU, "message_id": 7, "time": int(now)}
    mem.on_message(rc)


seen = set()
pr = Plugin(TMP / "reads", tracked_config(seen), Ctx())
asyncio.run(exercise(pr))
need = {k for k, t in TIER.items() if t != "界面"}
unread = sorted(need - seen)
check(not unread, f"配置里的 {len(need)} 个键（不算 show_advanced）代码里都读到了", unread)
check(not (set(UI) & seen), "show_advanced / show_section 只管界面：代码里不读（收起来的项照样生效）", sorted(seen & set(UI)))
check("extract.tz" in seen and "forget.hold_future" in seen, "这一批新加的 extract.tz、forget.hold_future 都有人读")
check(sorted((need | {"extract.nobody_reads_me"}) - seen) == ["extract.nobody_reads_me"],
      "回退检查：schema 里多一个没人读的键 → 这一条会报出来（上面那条测得出「加了键忘了接」）")

# ═════════ 3 版本一致 ═════════
print("\n[3 版本一致：metadata.yaml 的 version 跟 main.py 的 VERSION]")
meta = (d / "metadata.yaml").read_text(encoding="utf-8-sig")
mv = re.search(r"(?m)^version:\s*[\"']?([^\s\"'#]+)", meta)
pv = re.search(r"(?m)^VERSION\s*=\s*[\"']([^\"']+)[\"']", (d / "main.py").read_text(encoding="utf-8"))
check(mv and pv and mv.group(1).lstrip("vV") == pv.group(1).lstrip("vV"), "metadata.yaml 的 version 和 main.py 的 VERSION 一样（读文件比，不写死）",
      (mv.group(1) if mv else None, pv.group(1) if pv else None))
check(mv and re.fullmatch(r"v\d+\.\d+\.\d+", mv.group(1)), "metadata.yaml 的 version 写成 vX.Y.Z", mv.group(1) if mv else None)
check(not re.search(r"(?m)^\s*(views|pages)\s*:", meta), "metadata.yaml 里没声明 views / pages（页面靠目录自动发现，4.30 严格校验）")

# ═════════ 4 时区 ═════════
print("\n[4 时区：extract.tz → tz_hours 改过 → 跟 AstrBot → 认不出按 +8]")
try:
    from zoneinfo import ZoneInfo

    ZoneInfo("America/New_York")
    ZoneInfo("Asia/Kolkata")
    HAVE_TZDATA = True
except Exception:  # noqa: BLE001  Windows 上常常没装 tzdata
    HAVE_TZDATA = False

check(C.hours_label(8) == "UTC+8" and C.hours_label(5.5) == "UTC+5:30" and C.hours_label(-3.5) == "UTC-3:30"
      and C.hours_label(5.75) == "UTC+5:45" and C.hours_label(0) == "UTC+0" and C.hours_label(-12) == "UTC-12",
      "小时数 → 「UTC+8」「UTC+5:30」「UTC-3:30」这种写法（给 fishkit 的 Clock 当 override）",
      [C.hours_label(x) for x in (8, 5.5, -3.5, 5.75, 0, -12)])
check(C.hours_label(3.2) == "UTC+3" and C.hours_label(99) == "UTC+14" and C.hours_label("x") == "UTC+8" and C.hours_label(-0.1) == "UTC+0",
      "怪值：分钟按 00 / 30 / 45 里最近的算、夹在 -12 ~ +14、填坏了当 8", [C.hours_label(x) for x in (3.2, 99, "x", -0.1)])
okl = all(fk.resolve_tz(C.hours_label(h)).ok and abs(dt.datetime.now(fk.resolve_tz(C.hours_label(h)).tz).utcoffset().total_seconds() / 3600 - h) < 1e-9
          for h in (8, 9, 0, -5, 5.5, 5.75, -3.5, 14, -12))
check(okl, "这些写法 fishkit 都认得、偏移对得上（账本、备份文件名以后用同一个钟）")
check(C.tz_override("", 8.0) == ("", "astrbot") and C.tz_override(None, None) == ("", "astrbot") and C.tz_override("", "8") == ("", "astrbot")
      and C.tz_override("", "坏了") == ("", "astrbot"), "extract.tz 留空、tz_hours 是 8（或没填、填坏了）→ 跟 AstrBot")
check(C.tz_override("Asia/Tokyo", 5.5) == ("Asia/Tokyo", "tz") and C.tz_override("  UTC+9 ", 8) == ("UTC+9", "tz"),
      "extract.tz 填了 → 用它（tz_hours 填了什么都不看）")
check(C.tz_override("", 5.5) == ("UTC+5:30", "tz_hours") and C.tz_override(" ", -3) == ("UTC-3", "tz_hours"),
      "extract.tz 留空、tz_hours 不是 8 → 用 tz_hours（老用户改过的照旧）")

p1 = plugin({"extract": {"tz": "Asia/Tokyo", "tz_hours": 5.5}}, tz="Asia/Shanghai")
p2 = plugin({"extract": {"tz": "UTC+5:30"}})
check(p1.mem.tz() == 9.0 and p1.mem.tz_info()["source"] == "tz" and p2.mem.tz() == 5.5, "extract.tz 填了用它：Asia/Tokyo → +9、UTC+5:30 → +5.5",
      (p1.mem.tz(), p1.mem.tz_info(), p2.mem.tz()))
p3 = plugin({"extract": {"tz": "", "tz_hours": 5.5}}, tz="Asia/Tokyo")
p4 = plugin({"extract": {"tz_hours": -3.5}}, tz="Asia/Tokyo")
check(p3.mem.tz() == 5.5 and p3.mem.tz_info()["source"] == "tz_hours" and p3.mem.clock().override == "UTC+5:30" and p4.mem.tz() == -3.5,
      "留空、tz_hours 不是 8：用 tz_hours（AstrBot 是 +9 也不看）；Clock 拿到的是「UTC+5:30」这种写法", (p3.mem.tz(), p3.mem.tz_info(), p4.mem.tz()))
ctx5 = Ctx(tz="Asia/Tokyo")
p5 = Plugin(TMP / "tz5", {"extract": {"tz": "", "tz_hours": 8.0}}, ctx5)
h_tokyo = p5.mem.tz()
ctx5.tz = "UTC"
h_utc = p5.mem.tz()
ctx5.tz = "Asia/Shanghai"
h_bj = p5.mem.tz()
check(h_tokyo == 9.0 and h_utc == 0.0 and h_bj == 8.0 and p5.mem.tz_info()["source"] == "astrbot",
      "留空、tz_hours 是 8：跟 AstrBot（假 context 的 timezone 换成 Asia/Tokyo / UTC，偏移跟着变，不用重启）", (h_tokyo, h_utc, h_bj))
p6 = plugin({}, tz="Asia/Tokyo")
check(p6.mem.tz() == 9.0, "配置里根本没有 extract 组（刚装好）：跟 AstrBot", p6.mem.tz())
p7 = plugin({"extract": {"tz": "Mars/Olympus"}})
i7 = p7.mem.tz_info()
p8 = plugin({}, tz="Not/AZone")
p9 = plugin({}, tz=None)
check(p7.mem.tz() == 8.0 and not i7["ok"] and i7["warn"] and i7["label"] == "北京时间" and p8.mem.tz() == 8.0 and not p8.mem.tz_info()["ok"]
      and p9.mem.tz() == 8.0, "认不出的时区（extract.tz 写错 / AstrBot 的写错 / AstrBot 没配）：退回 +8，tz_info 标出来（体检标黄用）", (i7, p8.mem.tz_info()))
# 存档的日界：跟着同一个时区现取（以前开机时定死）
ts = dt.datetime(2026, 11, 26, 20, 0, tzinfo=dt.timezone.utc).timestamp()   # 东京 11-27 05:00、UTC 11-26 20:00
ctx10 = Ctx(tz="Asia/Tokyo")
p10 = Plugin(TMP / "tz10", {}, ctx10)
day_tokyo = p10.mem.store.today(ts)["day"]
ctx10.tz = "UTC"
day_utc = p10.mem.store.today(ts)["day"]
check(day_tokyo == "2026-11-27" and day_utc == "2026-11-26", "存档里「今天」的日界按跟 AstrBot 的时区现取：AstrBot 改了时区，不重启也跟着变", (day_tokyo, day_utc))
ctx10.tz = "Asia/Tokyo"
check(p10.mem.clock().day(ts) == p10.mem.store.today(ts)["day"] == D.day_of(ts, p10.mem.tz()).isoformat()
      and p10.mem.curve().tz == p10.mem.tz() == p10.mem.store.tz_hours() == 9.0,
      "同一个钟：Clock（以后的账本、备份文件名）、存档日界、给 core 的小时数、遗忘曲线的「今天」一样")
s_fixed = S.Store(TMP / "sfix.json", tz_hours=9)
s_box = {"h": 9.0}
s_call = S.Store(TMP / "scall.json", tz_hours=lambda: s_box["h"])
a1 = s_call.today(ts)["day"]
s_box["h"] = 0.0
a2 = s_call.today(ts)["day"]


def boom():
    raise RuntimeError("读不到")


s_bad = S.Store(TMP / "sbad.json", tz_hours=boom)
check(s_fixed.today(ts)["day"] == "2026-11-27" and a1 == "2026-11-27" and a2 == "2026-11-26" and s_bad.tz_hours() == 8.0
      and S.Store(TMP / "sdef.json").tz_hours() == 8.0,
      "Store 的时区：给数照旧；给函数每次现取；函数出错按 +8；不给 = +8（老用法不变）", (a1, a2, s_bad.tz_hours()))
# 回退检查：开机时定死（以前的写法）的话，改了 AstrBot 的时区日界不变 —— 上面那条测得出
frozen = S.Store(TMP / "sfrozen.json", tz_hours=p10.mem.tz())
ctx10.tz = "UTC"
check(frozen.today(ts)["day"] == "2026-11-27" and p10.mem.store.today(ts)["day"] == "2026-11-26",
      "回退检查：开机时定死的 Store 跟不上 AstrBot 改时区（老写法），现取的跟得上")
if HAVE_TZDATA:
    p11 = plugin({}, tz="America/New_York")
    winter = dt.datetime(2026, 1, 15, 12, 0, tzinfo=dt.timezone.utc).timestamp()
    summer = dt.datetime(2026, 7, 15, 12, 0, tzinfo=dt.timezone.utc).timestamp()
    p12 = plugin({}, tz="Asia/Kolkata")
    check(p11.mem.tz(winter) == -5.0 and p11.mem.tz(summer) == -4.0 and p12.mem.tz() == 5.5,
          "按那一刻取偏移：纽约冬天 -5、夏天 -4（夏令时）；加尔各答 +5.5", (p11.mem.tz(winter), p11.mem.tz(summer), p12.mem.tz()))
else:
    skip("夏令时、半小时时区（America/New_York、Asia/Kolkata）", "这台机器没装 tzdata")
LOG.lines.clear()

# ═════════ 5 还没到的事先不忘 ═════════
print("\n[5 还没到的事先不忘（hold_future）：日子没到不变淡，过了那天从那天起照常淡]")
NOW = at(2026, 11, 26, 20)   # 北京时间 11-26 晚上 8 点
DAY = 86400.0
cv = F.Curve()
cv_off = F.Curve(hold_future=False)


_fid = [0]


def fact(text, lvl=2, lr=NOW, date="", approx=False, **kw):
    _fid[0] += 1
    f = {"id": f"fh{_fid[0]}", "text": text, "uid": AMU, "who": "阿木", "scope": "napcat:FriendMessage:10001",
         "ts": lr, "said": lr, "status": "active", "kind": "fact", "imp": 3, "lvl": lvl, "g": 1.0, "lr": lr}
    if date:
        f["date"] = date
        if approx:
            f["date_approx"] = True
    f.update(kw)
    return f


exam = fact("阿木 12-15 考研", lvl=2, lr=NOW - 20 * DAY, date="2026-12-15")              # 2 级（半衰期 5 天）20 天前说的
trip = fact("阿木 约 12-15 出差", lvl=2, lr=NOW - 20 * DAY, date="2026-12-15", approx=True)


def hold_checks(c):
    """保底那几条（给回退检查复用：把保底去掉，这几条要失败）"""
    return [
        c.clarity(exam, NOW) >= c.fuzzy and c.state(exam, NOW) == "clear",
        c.clarity(trip, NOW) >= c.faint and c.state(trip, NOW) == "fuzzy",
        c.state(exam, at(2026, 12, 15, 23, 50)) == "clear",
    ]


check(cv_off.state(exam, NOW) == "faint" and cv_off.state(trip, NOW) == "faint",
      "（准备）这两条按原曲线早就「想不起来」了：2 级、20 天没被聊到，R = 0.5^(20/5) ≈ 0.06", (cv_off.clarity(exam, NOW)))
hc = hold_checks(cv)
check(hc[0], "日子确定、还没到（12-15 考研）：清晰度不低于「清楚」的门槛 → 清楚", (cv.clarity(exam, NOW), cv.state(exam, NOW)))
check(hc[1], "日子是「约」的：不低于「模糊」的门槛 → 记得不太清（不会想不起来）", (cv.clarity(trip, NOW), cv.state(trip, NOW)))
check(hc[2], "当天晚上 23:50 还算没过：照样清楚")
fresh = fact("阿木 12-15 考研", lvl=2, lr=NOW, date="2026-12-15")
check(cv.clarity(fresh, NOW) == 1.0 and cv.clarity(fresh, NOW + 3 * DAY) == cv_off.clarity(fresh, NOW + 3 * DAY),
      "本来就清楚的不会被保底拉低：照原曲线（保底只往上托）")
nohold = F.Curve()
nohold.hold = lambda f, now: None   # 把保底去掉
check(not any(hold_checks(nohold)), "回退检查：去掉保底，上面三条都会失败", hold_checks(nohold))
A = at(2026, 12, 15, 0)   # 那天 0 点
after = at(2026, 12, 16, 12)
r_after = cv.clarity(exam, after)
check(cv.hold(exam, after) is None and abs(r_after - 0.5 ** ((after - A) / DAY / 5)) < 1e-9 and cv.state(exam, after) == "clear",
      "过了那天：不再保底，从那天 0 点起按原曲线算（12-16 中午 = 那天起 1.5 天，R ≈ 0.81，事后问「考得怎么样」还记得）", r_after)
check(cv.state(exam, at(2026, 12, 25, 12)) == "fuzzy" and cv.state(exam, at(2026, 12, 30, 12)) == "faint"
      and abs(cv.clarity(exam, at(2026, 12, 30, 12)) - 0.5 ** (15.5 / 5)) < 1e-9,
      "之后照常变淡：10 天后模糊、15 天后想不起来（半衰期 5 天）")
check(cv_off.state(exam, after) == "faint", "回退检查：不从那天起算（老算法）的话，过了那天马上就想不起来")
pin = fact("阿木 生日 12-15", lvl=0, lr=NOW - 400 * DAY, date="2026-12-15")
check(cv.state(pin, NOW) == "pinned" and cv.clarity(pin, NOW) == 1.0 and cv.hold(pin, NOW) is None and cv.days_left(pin, NOW) == (None, None),
      "钉住的不受影响（本来就不会忘，不算「保着」）")
far = fact("阿木 后年考博", lvl=2, lr=NOW - 20 * DAY, date=(D.day_of(NOW, 8) + dt.timedelta(days=500)).isoformat())
edge = fact("阿木 明年这时候毕业", lvl=2, lr=NOW - 20 * DAY, date=(D.day_of(NOW, 8) + dt.timedelta(days=400)).isoformat())
edge2 = fact("阿木 明年这时候毕业", lvl=2, lr=NOW - 20 * DAY, date=(D.day_of(NOW, 8) + dt.timedelta(days=401)).isoformat())
check(cv.hold(far, NOW) is None and cv.state(far, NOW) == "faint" and cv.hold(edge, NOW) and cv.state(edge, NOW) == "clear"
      and cv.hold(edge2, NOW) is None, "400 天以外的不保（500 天后的照原曲线淡）；正好 400 天的保、401 天的不保")
today = fact("阿木 今天体检", lvl=1, lr=NOW - 6 * DAY, date="2026-11-26")
check(cv.state(today, NOW) == "clear" and cv_off.state(today, NOW) == "faint", "日子就是今天：今天还没过完，照样保")
bad_date = fact("阿木 某天考试", lvl=2, lr=NOW - 20 * DAY, date="2026-13-45")
check(cv.hold(bad_date, NOW) is None and cv.state(bad_date, NOW) == "faint", "日子写坏了：当没有日子，照原曲线")
past = fact("阿木 11-01 去了北京", lvl=3, lr=NOW, date="2026-11-01")
check(cv.clarity(past, NOW + 5 * DAY) == cv_off.clarity(past, NOW + 5 * DAY), "说的时候那天已经过了：从上次想起算，跟原来一样（那天 0 点比 lr 早）")
# 东京时间已经是 12-16、北京还是 12-15：「过没过」按传进来的时区算
tk = F.Curve(tz_hours=9)
late = at(2026, 12, 15, 23, 30)   # 北京 23:30 = 东京 12-16 00:30
check(cv.hold(exam, late) and tk.hold(exam, late) is None, "那天过没过按 tz_hours 的时区算：北京 12-15 23:30 还保、东京已经 12-16 了不保")

# 关掉开关 = 原来的样子（跟 v0.1.0 的公式逐条比）


def old_clarity(c, f, now):
    if c.pinned(f):
        return 1.0
    last = float(f.get("lr") or f.get("ts") or now)
    days = max(0.0, (float(now) - last) / DAY)
    return 0.5 ** (days / max(0.05, c.half_life(f)))


def old_state(c, f, now):
    if c.pinned(f):
        return "pinned"
    r = old_clarity(c, f, now)
    return "clear" if r >= c.fuzzy else "fuzzy" if r >= c.faint else "faint"


def old_days_left(c, f, now):
    if c.pinned(f):
        return None, None
    S_ = c.half_life(f)
    age = max(0.0, (float(now) - float(f.get("lr") or f.get("ts") or now)) / DAY)
    to_fz = S_ * math.log2(1 / c.fuzzy) - age
    to_ft = S_ * math.log2(1 / c.faint) - age if c.faint > 0 else float("inf")
    return max(0.0, to_fz), max(0.0, to_ft)


rng = random.Random(7)
pool = []
for i in range(300):
    lr = NOW - rng.uniform(0, 90) * DAY
    off = rng.randint(-60, 500)
    pool.append(fact(f"事{i}", lvl=rng.choice([0, 1, 2, 3, 4, 5]), lr=lr, g=rng.choice([1.0, 1.7, 3.2]),
                     date=(D.day_of(NOW, 8) + dt.timedelta(days=off)).isoformat() if rng.random() < 0.8 else "", approx=rng.random() < 0.3))
same_all = all(
    cv_off.clarity(f, t) == old_clarity(cv_off, f, t) and cv_off.state(f, t) == old_state(cv_off, f, t) and cv_off.days_left(f, t) == old_days_left(cv_off, f, t)
    for f in pool for t in (NOW, NOW + 7 * DAY, NOW + 40 * DAY))
check(same_all, "关掉开关（forget.hold_future = false）：300 条随机记忆在几个时刻的清晰度、状态、还能记清几天，跟原来的公式一模一样")
diff_on = sum(1 for f in pool if cv.state(f, NOW) != old_state(cv, f, NOW))
check(diff_on > 0 and all(cv.state(f, NOW) == old_state(cv, f, NOW) for f in pool if not f.get("date") or cv.pinned(f)),
      "开着：只有带日子的才可能不一样，没日子的、钉住的照旧", diff_on)
# 想起来一次加多少：按原曲线算，开不开开关存下来的一样（只在计算时生效，不改存档）
g_same = True
for f in pool[:120]:
    a_, b_ = copy.deepcopy(f), copy.deepcopy(f)
    t = NOW + rng.uniform(0, 30) * DAY
    ra, rb = cv.reinforce(a_, t), cv_off.reinforce(b_, t)
    g_same = g_same and ra == rb and a_ == b_
check(g_same, "想起来一次（reinforce）：开着、关着加的倍数一样、写进存档的字段一样（保底只管算出来的清晰度）")

# 还能记清几天：跟逐小时扫出来的对得上；面板能写「到 12-15 之前不会淡」


def first_cross(c, f, now, worse, horizon=120):
    t = now
    while t < now + horizon * DAY:
        if c.state(f, t) in worse:
            return (t - now) / DAY
        t += 600
    return float("inf")


cases = {"日子确定": exam, "日子是约": trip, "本来就清楚": fresh, "今天": today, "超过 400 天": far,
         "约、到那天也还清楚": fact("阿木 约 12-03 搬家", lvl=3, lr=NOW, date="2026-12-03", approx=True),
         "约、保着时先变模糊": fact("阿木 约 12-03 搬家", lvl=2, lr=NOW - 3 * DAY, date="2026-12-03", approx=True),
         "约、已经模糊了": fact("阿木 约 12-03 搬家", lvl=3, lr=NOW - 20 * DAY, date="2026-12-03", approx=True),
         "半衰期很短": fact("阿木 12-01 交作业", lvl=1, lr=NOW - 9 * DAY, date="2026-12-01", g=0.2),
         "已经过了的日子": fact("阿木 11-20 考完了", lvl=2, lr=NOW - 10 * DAY, date="2026-11-20")}
bad_dl = {}
for nm, f in cases.items():
    a_, b_ = cv.days_left(f, NOW)
    sa_, sb_ = first_cross(cv, f, NOW, ("fuzzy", "faint")), first_cross(cv, f, NOW, ("faint",))
    if abs(a_ - sa_) > 600 / DAY + 1e-9 or abs(b_ - sb_) > 600 / DAY + 1e-9:
        bad_dl[nm] = ((round(a_, 3), round(sa_, 3)), (round(b_, 3), round(sb_, 3)))
check(not bad_dl, "还能记清几天（days_left）：保着的、过了那天从那天起算的，跟逐 10 分钟扫出来的第一次变模糊 / 想不起来对得上", bad_dl)
a_, b_ = cv.days_left(exam, NOW)
check(cv.hold_until(exam, NOW) == "2026-12-15" and a_ > (at(2026, 12, 16, 0) - NOW) / DAY and abs(a_ - (A + 5 * DAY - NOW) / DAY) < 1e-9,
      "12-15 考研：保到 12-15，那天过完以后再过 5 天（一个半衰期）才模糊 —— 面板写「到 12-15 之前不会淡 · N 天后模糊」", (cv.hold_until(exam, NOW), a_))
check(cv.hold_until(fresh, NOW) == "2026-12-15" and cv.hold_until(far, NOW) == "" and cv.hold_until(exam, after) == "" and cv.hold_until(pin, NOW) == "",
      "hold_until：保着的给日子；不保的（400 天以外、已经过了、钉住的）给空")

# 插件那一层：配置读到、列表和面板写出来
real_now = time.time()
day0 = D.day_of(real_now, 8)
soon = (day0 + dt.timedelta(days=19)).isoformat()
soon_md = D.md(day0 + dt.timedelta(days=19), day0.year)
pm = plugin({})
pm.mem.store.add(fact("阿木 要考研", lvl=2, lr=real_now - 30 * DAY, date=soon, scope="napcat:FriendMessage:10001"))
pm.mem.store.add(fact("阿木 要出差", lvl=2, lr=real_now - 30 * DAY, date=soon, approx=True, scope="napcat:FriendMessage:10001"))
mine = pm.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
snap = pm.mem.snapshot()
rows = {r["text"]: r for r in snap["facts"]}
check(f"（到 {soon_md} 之前不会淡）" in mine and f"（到约 {soon_md} 之前不会忘）" in mine and "想不起来" not in mine,
      "/记忆 我的：保着的写「到 MM-DD 之前不会淡」，日子是「约」的写「到约 MM-DD 之前不会忘」", mine)
r1, r2 = rows.get("阿* 要考研") or rows.get("阿木 要考研") or {}, rows.get("阿* 要出差") or rows.get("阿木 要出差") or {}
check(r1.get("hold") == f"到 {soon_md} 之前不会淡" and r1.get("state") == "clear" and r2.get("hold") == f"到约 {soon_md} 之前不会忘"
      and r2.get("state") == "fuzzy" and snap.get("hold_future") is True and snap["counts"]["faint"] == 0,
      "面板：每条带 hold（「到 12-15 之前不会淡」那句），状态按保底算", (r1, r2))
check(snap.get("tz", {}).get("source") == "astrbot" and snap["tz"].get("label") == "北京时间" and snap["tz"].get("hours") == 8.0,
      "面板数据里带着按哪个时区算（体检、面板用）", snap.get("tz"))
po = plugin({"forget": {"hold_future": False}})
po.mem.store.add(fact("阿木 要考研", lvl=2, lr=real_now - 30 * DAY, date=soon, scope="napcat:FriendMessage:10001"))
mine_o = po.mem.cmd_mine(Ev(AMU, "/记忆 我的", card="阿木"))
snap_o = po.mem.snapshot()
check(po.mem.curve().hold_future is False and pm.mem.curve().hold_future is True and "不会淡" not in mine_o and "想不起来" in mine_o
      and all(not r.get("hold") for r in snap_o["facts"]) and snap_o["counts"]["faint"] == 1,
      "配置 forget.hold_future 关掉：回到老行为（30 天没聊到的 2 级 = 想不起来，不写「不会淡」）", (mine_o, snap_o["counts"]))
pt = plugin({"extract": {"tz": "Asia/Tokyo"}})
check(pt.mem.curve().tz == 9.0 and pm.mem.curve().tz == 8.0, "遗忘曲线的「今天」用的是插件解析出来的时区")

shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
