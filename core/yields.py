# -*- coding: utf-8 -*-
"""让路表（统一做法一.6，memhyg-16）：别的长期记忆插件 → 我们哪部分让路 → 为什么 → 去对方哪一项关。

这是数据：体检、README「和别的插件一起装」那张表、单测（tests/test_yields.py）用的是同一份（README 那张表文档阶段照这里写）。
怎么用（modules/lm_mod.py）：
  - 只认「装了并启用」的：fishkit.find_installed（context.get_all_stars() 里 activated 的；名字 / 目录名 / 显示名含 key，
    忽略大小写、下划线、横线；鱼力max 自家的不算）；开机、所有插件加载完、on_plugin_loaded / on_plugin_unloaded、30 秒一次的轮询时重新算；
  - 配置 livingmemory.other_memory：remind「只提醒」（默认：日志说一次、面板写上，两套照常一起用）/
    guard_only「只留禁忌、防冒充和用户自助」（真检测到时才生效：本插件不提炼、不记攒着的聊天、不注入记得的事实，
    禁忌、防冒充、/记忆 照常；对方停用 / 卸载以后自动恢复 —— 跟装了 LivingMemory 时一样）；
  - 只提醒、只让路，绝不去关、去改别的插件（off 只是写给人看的「去它那边哪一项关」）。
LivingMemory 不在这张表里：装了它时本插件当它的卫生层（core/lmhook.py、modules/lm_mod.py）。
纯数据 + 纯函数：不 import fishkit（tests 会把 core/ 当顶层包单独加载）。"""

# 让路时我们停掉的那几样（guard_only 档）；KEEP 是照常做的
PARTS = {"extract": "整理记忆", "recall": "想起事实"}
KEEP = "禁忌、防冒充和用户自助（/记忆 我的、删、全删）"
MODES = ("remind", "guard_only")
MODE_NAME = {"remind": "只提醒", "guard_only": "只留禁忌、防冒充和用户自助"}
# 配置里写中文的也认（以后改了显示的字、老用户手填的）
_MODE_ALIAS = {"只提醒": "remind", "提醒": "remind", "只留禁忌、防冒充和用户自助": "guard_only", "只留禁忌、防冒充、自助": "guard_only",
               "guard": "guard_only", "yield": "guard_only"}

# key：拿去 fishkit.find_installed 认的关键字（插件名里的那一段）；name：给人看的名字（它 metadata 里的 display_name）；
# parts：guard_only 档时我们让出的部分；why：为什么要让；off：不想要两套时去它那边关哪一项（它的配置键 / 做法）
TABLE = (
    {"key": "mnemosyne", "name": "Mnemosyne 长期记忆", "parts": ("extract", "recall"),
     "why": "它也会总结聊天写进长期记忆、每轮把记忆带给模型：两套一起带给模型、一起花钱",
     "off": "它没有总开关：不想要两套就关掉它（左侧「插件」页它卡片右上的开关）"},
    {"key": "memory_companion", "name": "我会牢牢记住你（记忆伴侣）", "parts": ("extract", "recall"),
     "why": "它也记聊天、整理事实、每轮把记忆带给模型：两套一起带给模型、一起花钱",
     "off": "它的 memory_capture.enabled（启用记忆捕获）和 memory_injection.enabled（启用记忆注入）"},
    {"key": "angel_memory", "name": "天使之魂", "parts": ("extract", "recall"),
     "why": "它也会反思聊天写记忆、回答前查出来带给模型：两套一起带给模型、一起花钱",
     "off": "它没有总开关：不想要两套就关掉它（左侧「插件」页它卡片右上的开关）"},
    {"key": "iris_chat_memory", "name": "Iris 聊天陪伴记忆", "parts": ("extract", "recall"),
     "why": "它有自己的记忆库和画像、每轮自动带给模型：两套一起带给模型、一起花钱",
     "off": "它的 l2_memory.enable（L2 记忆库）和 profile.enable_auto_injection（画像自动带给模型）"},
    {"key": "hindsight_memory", "name": "Hindsight Memory", "parts": ("extract", "recall"),
     "why": "它也自动保存新记忆、私聊群聊里都用：两套一起带给模型、一起花钱",
     "off": "它的 enabled（启用长期记忆）"},
    {"key": "memory_diary", "name": "记忆日记", "parts": ("extract", "recall"),
     "why": "它把聊天写成日记、新会话自动读进来：两套一起带给模型、一起花钱",
     "off": "它的 enable_auto_inject（新会话自动读取日记）"},
    {"key": "local_reminiscence", "name": "本地回忆", "parts": ("extract", "recall"),
     "why": "它按天总结聊天、按概率自动回忆、带给模型：两套一起带给模型、一起花钱",
     "off": "它的 auto_recall_probability（自动触发记忆检索概率）填 0"},
    {"key": "self_evolution", "name": "自我进化", "parts": ("extract", "recall"),
     "why": "它有自己的长期记忆和用户画像、回复时查出来带给模型：两套一起带给模型、一起花钱",
     "off": "它的 memory_summary.memory_enabled（启用长期记忆）和 profile.enable_profile_injection（注入画像摘要）"},
    {"key": "private_companion", "name": "我会永远陪着你（陪伴小屋）", "parts": ("extract", "recall"),
     "why": "它有自己的陪伴记忆，也会带给模型：两套一起带给模型、一起花钱",
     "off": "它的记忆在它自己的面板（陪伴小屋）里管：在那里关，或者关掉它卡片右上的开关"},
    {"key": "self_learning", "name": "self-learning", "parts": ("extract", "recall"),
     "why": "它自己也记长期记忆；装着 LivingMemory 时它把记忆交给 LivingMemory，它的 /remember 直接写进 LivingMemory 的库，不经过本插件的写入前过滤",
     "off": "它的 Integration_Settings.delegate_memory_to_livingmemory（记忆委托给 LivingMemory）、不用它的 /remember，或者关掉它卡片右上的开关"},
)


def mode_of(v):
    """配置 livingmemory.other_memory 的值 → remind / guard_only（认不出 → remind：最不打扰的那档）"""
    s = str(v or "").strip()
    if s in MODES:
        return s
    return _MODE_ALIAS.get(s, "remind")


def entries():
    """整张表（拷一份：调用方改了不影响这里）"""
    return [dict(e) for e in TABLE]


def by_key(key):
    for e in TABLE:
        if e["key"] == key:
            return dict(e)
    return None


def parts_text(e):
    """「提炼、想起事实」"""
    return "、".join(PARTS.get(p, p) for p in (e or {}).get("parts") or ())


def names_text(found, limit=4):
    """检测到的几个 → 「Mnemosyne 长期记忆、天使之魂」（太多了写「等 N 个」）"""
    names = [str(e.get("name") or e.get("key")) for e in found or ()]
    if len(names) > limit:
        return "、".join(names[:limit]) + f" 等 {len(names)} 个"
    return "、".join(names)


def markdown():
    """README「和别的插件一起装」里「别的长期记忆插件」那张表（README 里原样放着这张：跟体检、日志、面板说的是同一份，
    tests/test_docs.py 对一字不差）：插件 | 两套一起会怎样 | 不想要两套：去它那边关（一行一个，照表的顺序）"""
    lines = ["| 别的长期记忆插件 | 两套一起会怎样 | 不想要两套：去它那边关 |", "|---|---|---|"]
    for e in TABLE:
        cells = [str(e.get(k) or "").replace("|", "\\|").replace("\n", " ") for k in ("name", "why", "off")]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
