# -*- coding: utf-8 -*-
"""体检（第 8 批，统一做法三；v0.3.0 起照十.1 分四级）：纯函数，不 import astrbot、也不 import fishkit —— 单测直接喂「事实」。

modules/checkup_mod.py 收集事实（facts）→ run_all(事实) → 三.2 的结构（面板 doctor 接口、/记忆 体检、开机日志用同一份）：
  {"plugin", "name", "version", "astrbot", "at", "summary": {"error", "warn", "info", "ok", "skip"}, "items": [...],
   "peers": {"known": [认得的同类插件], "installed": [装了的]}}
每一项：{"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"}，error / warn 能对上常见问题的另带
  "faq": {"q": README「常见问题」里那一条的症状（一字不差）, "a": 一两句怎么办}
  status（十.1）：error 要处理（功能不工作、会出错）/ warn 建议（能用，但会多花钱、会重复、会被别的盖住，而且是用户自己改出来的）/
    info 提示（AstrBot 的出厂设置、没另选便宜模型、AstrBot 太老缺接口、已经交给别的插件了……知道一下就行，不亮状态条）/
    ok 正常 / skip 查不了（灰，不算问题）
  scope：global 或 group:群#xxxx（群里发指令只给 global 和本群的：checkup_mod 按 _g 过滤）
  可选字段：short —— 一句话状态里「→」后面那截（不给就取 fix 的第一句）；refs —— 这一条提到的所有配置项（单测拿去对中文名）；
  first —— 「新手先做」（全新安装最该做的 1～2 条提示：群里的体检多列的提示先挑它，面板标一下，十一.2）；
  _g —— 按群的那几条记着群的键（masker.key，12 个字母），给外面看之前 public() 去掉。item(..., tip=True) 是老写法，现在直接出 info。
  ref（v0.3.0 起每一项都给，十一.2）：plugin:分组.键 / astrbot:键或地方 / card:reload / outside:一句话 —— where 那句话、
    面板的「去改」（go：白名单里的项就地改，别的复制直达地址 + 点法）都从 ref 推，用 fishkit 1.3.0 的位置表
    （9 个插件同一张表、同一种写法：「插件卡片上的齿轮 →「在哪儿用」→「…」」「配置文件 → AI → 通用设置 → 消息处理 →「流式输出」」，
    v0.3.0 起本插件不再自己抄一份）：where_of(ref) 交给 WHERE（main.py 导入时挂上 fk.where_text；core 不 import fishkit ——
    单测把 core 当顶层包导入，测试自己挂）。不在配置页显示的（invisible：价格、时区）体检不叫人改（时区指 AstrBot 的「系统设置」）。
run_all：一项一项跑，单项抛异常 → skip「这一项查不了：原因」，不影响别的项；要处理 / 建议的项挂上 faq；peers 放同类插件。
一句话状态、聊天里的体检、开机日志：checkup_mod / web_mod 交给 fishkit 1.2.0 的 check_headline / check_chat / check_log
（9 个插件同一套写法），这里不再自己拼。
FAQ（症状 → 先看什么 → 改哪项）：README「常见问题」那张表、体检里每一项下面那条常见问题用这一份；第一行「装了没反应」，最后一行指向体检。

事实（f）的键 —— checkup_mod 填；某一样读不出来就给 Err(原因)，用到它的那几项变 skip：
  plugin / name / version / astrbot / at；booting（开机那一次：平台、模型可能还没加载，查不到的那几样变 skip）
  config（本插件配置，分组的 dict）/ schema（_conf_schema.json）/ mode（standalone 单独用 / lm 当 LivingMemory 的卫生层 / yield 停用了一部分 / off）
  platforms {"configured": [{"type", "enable"}] 或 None（读不到）, "qq": [{"connected": True / False / None（看不出）, "n": 连着几个号}]}
  session   None（4.29：没有会话覆盖）/ {"checked": 查了几个会话, "hits": [{"show", "g", "private", "plugin_off", "llm_off", "blacklisted"}]}
  caps      {"temp_part", "web", "steering", "steer_key", "run_end_reason", "plugin_hooks", "hook_filter", "stream_seen"（最近一次流式记话多少秒前 / None）}
  not_applicable [(键, 为什么)]（统一做法一.5 里本插件用不到的几条：v0.3.0 起不再列出来）
  model     {"provider_id", "exists"（True / False / None 没填或查不了）, "providers_loaded", "last_model", "chat_model", "how", "missing"}
  spend     MemoryMod.spend_info() 的那份；store {"readonly", "health", "broken", "writable", "last_write_ago", "last_write_hm", "backup", "pending_health"}
  tz        MemoryMod.tz_info()（source / name / label / ok / warn）
  tz_profiles [{"name", "tz", "same"}]（每份配置文件的 timezone、现在的 UTC 偏移跟本插件的钟一样不一样；4.30 才看）
  profiles  [{"name", "cfg"}]（AstrBot 的每一份配置文件；4.29 和 4.30 的上下文压缩键名不一样，按 astrbot 的版本取）
  lm        {"installed", "found", "mode", "version", "tier", "tier_why", "write", "write_why", "recall", "recall_why", "recall_on", "write_on"}
  others / other_mode（别的长期记忆插件：lm_mod.others、livingmemory.other_memory）；aiguard {"installed", "api"}
  progress  [{"show", "g", "text", "rounds"}]（攒着还没整理的群：跟 /记忆 我的 为空时同一句）；here（发指令的那个群的 g，没有 = ""）
  pending   {"scopes", "lines"}；lm_today（今天 LivingMemory 写入前洗了几次 …）；react_today {"correct", "deny", "never", "avoid"}
  holds     [{"what", "where", "until_text"}]（面板「这一阵」设的临时设置：先别记 N 小时，fishkit Holds.view() 的行）
"""

import re

from . import yields as Y

STATUS = ("error", "warn", "info", "ok", "skip")  # 跟 fishkit.CHECK_LEVELS 一样（十.1）
STATUS_NAME = {"error": "要处理", "warn": "建议", "info": "提示", "ok": "正常", "skip": "查不了"}
TESTED = ("4.29.4", "4.30.0b2")
ADV = "（先打开这一组的「显示高级项」）"
SECTION = "还要调别的"     # 最外层的下拉框（show_section，十.3）：选哪组就只显示哪组
HIDDEN = "（这一项不在配置页显示了，改过的照样生效）"
CMD = "/记忆 体检"
PRIVATE_MAX = 12         # 私聊里给 AstrBot 管理员多列几条（群里 6 条：fishkit.CHECK_CHAT_MAX）
LM_NAME = "LivingMemory"  # 同类插件里认得的第一个（装了它本插件当它的卫生层；别的在 core/yields.py）
# 跟北京时间一样的时区名：机器上没装 tzdata、认不出时按北京时间算，结果一样 → 只提示一句（跟群管说了算一样）
SAME_AS_BEIJING = ("asia/shanghai", "asia/chongqing", "asia/chungking", "asia/harbin", "prc", "asia/hong_kong", "asia/macau",
                   "asia/taipei", "asia/singapore")

G_VER, G_PLAT, G_SW, G_CAP = "版本", "平台", "开关", "能力"
G_MODEL, G_COST, G_STORE, G_TZ = "模型", "花费", "存档", "时区"
G_ASTR, G_PEER, G_OWN = "AstrBot 设置", "和别的插件", "本插件"

COMPRESS_KEY = {"4.29": "agent_runner.config.compression.overflow_strategy", "4.30": "agent.config.compression.overflow_strategy"}
# 去哪改：fishkit 1.3.0 的位置表（astr_where / plugin_where，两版 WebUI 上真有的叫法、一字不差）。main.py 导入时挂上：
#   CK.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema, plugin=…, name=…, astrbot=astrbot)
WHERE = None
UPGRADE = "astrbot:update"        # 升级 AstrBot：右上角「⋮ 选项」→「更新 AstrBot」
LOGS = "astrbot:logs"             # 看日志：WebUI 左侧「数据与日志」→「日志」
TZ_REF = "astrbot:timezone"       # 时区：系统设置（左侧栏最底下）→ 常规 → 基础运行 →「时区」
COMPRESS_REF = "astrbot:" + COMPRESS_KEY["4.29"]   # 两版的键名 fishkit 都认（4.30 的 agent.config.… 是别名）
RELOAD = "card:reload"            # 插件卡片底部的刷新图标（重载插件）
STORE_WHERE = ("outside:AstrBot 的 data 目录下 plugin_data/astrbot_plugin_fatfish_memhyg/"
               "（桌面版在用户目录的 .astrbot/data 里，Docker 在容器里）")
DOC_URL = "https://github.com/Vegra85/astrbot_plugin_fatfish_memhyg/blob/main/docs/详细说明.md"   # WebUI 里看不到 docs/（不进下载包）
LM_NOT_READY = "它还没初始化好"   # 跟 core/lmhook.NOT_READY 一样（单测对一遍；这里不 import lmhook，保持纯数据）
LM_TESTED = "2.9.1"               # 跟 core/lmhook.TESTED_TEXT 一样（实测过的 LivingMemory 版本；单测对一遍）
# 数字配置的范围（跟 modules/memory_mod.py 里 num(值, 默认, 最小, 最大) 夹的一样）：超出的按最近的上 / 下限算，写坏的按默认
NUMS = (
    ("extract.daily_max", 0, 10000, 20),
    ("extract.every_rounds", 1, 500, 10),
    ("extract.min_rounds", 1, 500, 3),
    ("extract.idle_min", 0.05, 1440, 10.0),
    ("extract.max_facts", 1, 30, 8),
    ("extract.timeout_sec", 5, 600, 90.0),
    ("extract.explicit_idle_sec", 1, 3600, 60.0),
    ("extract.price_miss", 0, 1000, 0.15),
    ("extract.price_hit", 0, 1000, 0.003),
    ("extract.price_out", 0, 1000, 0.6),
    ("forget.half_life_1", 0.1, 3650, 2.0),
    ("forget.half_life_2", 0.1, 3650, 5.0),
    ("forget.half_life_3", 0.1, 3650, 14.0),
    ("forget.half_life_4", 0.1, 3650, 45.0),
    ("forget.half_life_5", 0.1, 3650, 120.0),
    ("forget.fuzzy", 0.01, 0.99, 0.5),
    ("forget.faint", 0, 0.99, 0.2),
    ("recall.max_inject", 0, 20, 5),
    ("recall.max_chars", 50, 4000, 600),
    ("recall.speaker_card_chars", 0, 600, 120),
)


class Err:
    """收集事实时这一样读不出来：用到它的那几项变 skip（原因写进「现在」）"""

    def __init__(self, why=""):
        self.why = str(why or "读不出")

    def __repr__(self):
        return f"Err({self.why})"


def need(f, key):
    """取一样事实；是 Err → 抛 LookupError（run_all 把这一项变成 skip）"""
    v = (f or {}).get(key)
    if isinstance(v, Err):
        raise LookupError(f"{key} 读不出（{v.why}）")
    return v


_LONG = re.compile(r"\d{5,}")


def scrub(s):
    """5 位以上的数字 →「[号]」（模型名、报错里可能带着号码；跟日志兜底的写法一样）"""
    return _LONG.sub("[号]", str(s if s is not None else ""))


def clip(s, n=40):
    s = re.sub(r"\s+", " ", str(s if s is not None else "")).strip()
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def truthy(v, default=True):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def get(cfg, path, default=None):
    """「分组.键」/「a.b.c」往下取；中间哪一层不是 dict / 没有 → default"""
    cur = cfg
    for p in str(path).split("."):
        try:
            cur = cur.get(p) if callable(getattr(cur, "get", None)) else None
        except Exception:  # noqa: BLE001  配置不是 dict / 读出错：当没有
            cur = None
        if cur is None:
            return default
    return cur


def fmt_num(x):
    """数字 → 字（1 万以上写成「1.2万」，不出现 5 位以上的数字）"""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if abs(x) >= 10000:
        return f"{x / 10000:.3g}万"
    return f"{x:g}"


def ago_text(sec):
    try:
        s = max(0, int(sec))
    except (TypeError, ValueError):
        return ""
    if s < 60:
        return "刚刚"
    if s < 3600:
        return f"{s // 60} 分钟前"
    if s < 86400:
        return f"{s // 3600} 小时前"
    return f"{s // 86400} 天前"


def norm_version(v):
    """「4.30.0-beta.2」→「4.30.0b2」（PyPI 的写法），「v4.29.4」→「4.29.4」"""
    s = str(v or "").strip().lower()
    s = re.sub(r"^v", "", s)
    s = re.sub(r"[-_.]?beta[-_.]?", "b", s)
    s = re.sub(r"[-_.]?alpha[-_.]?", "a", s)
    return re.sub(r"[-_.]?rc[-_.]?", "rc", s)


def version_tuple(v):
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", norm_version(v))
    return tuple(int(x or 0) for x in m.groups()) if m else ()


# ───────── 配置项的中文名、在哪改（十.3）─────────
def node_of(key, schema=None):
    """「分组.键」→ (分组那一项, 键那一项)；没有 → (None, None)"""
    g, _, k = str(key or "").partition(".")
    grp = (schema or {}).get(g)
    if not isinstance(grp, dict):
        return None, None
    if not k:
        return grp, None
    item = (grp.get("items") or {}).get(k)
    return grp, item if isinstance(item, dict) else None


def in_section(key, schema=None):
    """这一项所在的分组整组收在「还要调别的」下拉框里（分组挂着 show_section）→ 分组键；不是 → "" """
    grp, _item = node_of(key, schema)
    if not isinstance(grp, dict):
        return ""
    return str((grp.get("condition") or {}).get("show_section") or "")


def is_adv(key, schema=None):
    """这一项要先打开组里的「显示高级项」才看得到（组里挂着 show_advanced 的：整理记忆的细项、在哪儿用里的「开启」）"""
    _grp, item = node_of(key, schema)
    return isinstance(item, dict) and "show_advanced" in (item.get("condition") or {})


def is_hidden(key, schema=None):
    """这一项不在配置页显示（invisible：价格、时区，改过的照样生效）"""
    grp, item = node_of(key, schema)
    return bool((isinstance(grp, dict) and grp.get("invisible")) or (isinstance(item, dict) and item.get("invisible")))


def not_default(key, schema=None):
    """新手打开配置默认看不到（收在组里的「显示高级项」、「还要调别的」、或者不显示）"""
    return is_adv(key, schema) or bool(in_section(key, schema)) or is_hidden(key, schema)


def name_of(key, schema=None):
    """配置项的中文名（_conf_schema.json 的 description，一字不差）；没有 → 键名"""
    _g, item = node_of(key, schema)
    return str(item.get("description") or key) if isinstance(item, dict) else str(key)


def group_name(key, schema=None):
    """分组的中文名（description 里「（」前面那段：「整理记忆（每隔几轮…）」→「整理记忆」）"""
    grp, _i = node_of(key, schema)
    if not isinstance(grp, dict):
        return str(key).partition(".")[0]
    return str(grp.get("description") or "").split("（", 1)[0].strip() or str(key).partition(".")[0]


def where_of(ref, schema=None, astrbot=""):
    """ref → 去哪改那一句：交给 WHERE（fishkit 1.3.0 的 where_text：plugin:组.键 →「插件卡片上的齿轮 →「在哪儿用」→「中文名」
    （先打开这一组的「显示高级项」）」/「插件卡片上的齿轮 →「还要调别的」选「想起来」→「中文名」」；astrbot:键 →「配置文件 → AI → 通用设置 →
    消息处理 →「流式输出」」这种两版 WebUI 上真有的点法；astrbot 给了版本就只写那一版的，空 = 两版不一样时两版都写）。
    没挂 WHERE（只有不经过 main.py 的单测）→ 退回只写名字"""
    if callable(WHERE):
        return WHERE(ref, schema, astrbot)
    kind, _, key = str(ref or "").partition(":")
    if kind == "plugin":
        sec = in_section(key, schema)
        head = f"插件卡片上的齿轮 →「{SECTION}」选「{group_name(key, schema)}」→" if sec else f"插件卡片上的齿轮 →「{group_name(key, schema)}」→"
        return head + f"「{name_of(key, schema)}」" + (ADV if is_adv(key, schema) else "") + (HIDDEN if is_hidden(key, schema) else "")
    if kind == "outside":
        return f"在 WebUI 外面：{key}" if key else "在 WebUI 外面"
    return key


def where_many(keys, schema=None, astrbot=""):
    """同一组的几项一起：「插件卡片上的齿轮 →「在哪儿用」→「A」「B」」（第一项那句话里的项名换成几项连写；有高级项就带一句先打开）"""
    keys = list(keys)
    if not keys:
        return ""
    w0 = where_of(f"plugin:{keys[0]}", schema, astrbot)
    n0 = f"「{name_of(keys[0], schema)}」"
    names = "".join(f"「{name_of(k, schema)}」" for k in keys)
    out = w0[::-1].replace(n0[::-1], names[::-1], 1)[::-1] if n0 in w0 else w0
    if any(is_adv(k, schema) for k in keys) and ADV not in out and not is_adv(keys[0], schema):
        out += ADV
    return out


def ver_of(f):
    """事实里的 AstrBot 版本（where 只写这一版的点法）；读不到 → ''（两版都写）"""
    v = (f or {}).get("astrbot")
    return "" if isinstance(v, Err) else str(v or "")


def W(f, ref):
    """检查函数里用：ref → 这一版 AstrBot 的去哪改"""
    return where_of(ref, (f or {}).get("schema"), ver_of(f))


def item(id_, group, status, title, *, now="", why="", fix="", where="", ref="", refs=None, scope="global", tip=False, g="",
         short="", first=False):
    """一项体检。short：一句话状态里「→」后面那截（不给就用 fix 的第一句，fishkit.check_headline 取）；
    first：「新手先做」（全新安装最该做的 1～2 条提示：群里的体检多列的提示先挑它，面板标一下）"""
    if tip:  # 老写法（v0.2.x 的「提示」= ok + tip）：现在直接出 info
        status = "info"
    d = {"id": id_, "group": group, "status": status, "title": title, "now": now, "why": why, "fix": fix,
         "where": where, "ref": ref, "scope": scope}
    if short:
        d["short"] = short
    if first:
        d["first"] = True
    rs = list(refs or ())
    if ref and ref.startswith("plugin:") and ref not in rs:
        rs.insert(0, ref)
    if rs:
        d["refs"] = rs
    if g:
        d["_g"] = str(g)
    return d


def _pitem(id_, group, status, title, key, f, **kw):
    """指向本插件一项配置的那种（where / ref 自己填）"""
    ref = f"plugin:{key}"
    return item(id_, group, status, title, where=W(f, ref), ref=ref, **kw)


def _aitem(id_, group, status, title, ref, f, **kw):
    """指向 AstrBot 那边（astrbot:键 / card:reload / outside:…）的那种：where 照这一版 AstrBot 的点法写"""
    return item(id_, group, status, title, where=W(f, ref), ref=ref, **kw)


# ════════════════════════════ 通用项（三.4）════════════════════════════
def chk_version(f):
    plugin = str(f.get("version") or "")
    v = norm_version(need(f, "astrbot"))
    if not v:
        return item("core.version", G_VER, "skip", "AstrBot 版本读不到", now=f"插件 {plugin}", why="测过的是 4.29.4 和 4.30.0b2。")
    now = f"插件 {plugin} · AstrBot {v}"
    if v in TESTED:
        return item("core.version", G_VER, "ok", f"AstrBot {v}（测过）", now=now)
    # 没测过的版本只提示（十.1：用户装的是哪版 AstrBot 不是他配错了；4.30 正式版一出来新装的人都会是这样）
    return _aitem("core.version", G_VER, "info", f"AstrBot {v} 没测过", UPGRADE, f, now=now,
                  why="测过的是 4.29.4 和 4.30.0b2；别的版本多半也能用，遇到问题先看日志（" + W(f, LOGS) + "）、再发 /记忆 体检。",
                  fix="遇到问题时换回测过的版本。")


def chk_platform(f):
    p = need(f, "platforms") or {}
    qq = [x for x in (p.get("qq") or []) if isinstance(x, dict)]
    pref = "astrbot:platforms"
    why = "本插件按 QQ（aiocqhttp）的群身份防冒充、认群主，靠它的撤回通知忘掉撤回的话：没有 QQ 平台就记不了群里的事。"
    if qq:
        on = [x for x in qq if x.get("connected")]
        if on:
            n = sum(max(1, int(x.get("n") or 0)) for x in on)
            return item("core.platform", G_PLAT, "ok", "QQ（aiocqhttp）已连上", now=f"{len(qq)} 个 QQ 平台，连着 {n} 个号")
        if all(x.get("connected") is None for x in qq):
            return item("core.platform", G_PLAT, "ok", "QQ（aiocqhttp）平台在", now="连没连上看不出（不发请求去问）")
        return _aitem("core.platform", G_PLAT, "warn", "QQ 还没连上", pref, f,
                      now=f"{len(qq)} 个 QQ 平台，协议端（NapCat）没连上来（刚开机的话再等一会儿）",
                      why="连上之前收不到消息，什么都记不上。",
                      fix="在 WebUI 外面看协议端（NapCat）反向 WebSocket 的地址、端口、token，跟这里那个机器人填的一不一样。")
    conf = p.get("configured")
    cq = [c for c in conf if isinstance(c, dict) and str(c.get("type") or "") == "aiocqhttp"] if isinstance(conf, list) else None
    if cq is not None and not cq:
        return _aitem("core.platform", G_PLAT, "error", "没有 QQ（aiocqhttp）平台", pref, f, now="AstrBot 里没配 QQ 平台", why=why,
                      fix="点「创建机器人」，加一个 OneBot v11（aiocqhttp），再让协议端（NapCat）连上来。")
    if cq and not any(truthy(c.get("enable"), True) for c in cq):
        return _aitem("core.platform", G_PLAT, "error", "QQ（aiocqhttp）平台关着", pref, f, now="配了，但没启用", why=why, fix="把它打开。")
    if f.get("booting"):
        return item("core.platform", G_PLAT, "skip", "QQ（aiocqhttp）平台", now="开机时平台还没加载完：加载完会再查一遍")
    if cq:
        return _aitem("core.platform", G_PLAT, "error", "QQ（aiocqhttp）平台没跑起来", LOGS, f, now="配了、也启用了，但没加载起来", why=why,
                      fix="看日志里这个平台为什么没起来（多半是端口被占了）。", refs=[LOGS, pref])
    return _aitem("core.platform", G_PLAT, "error", "没有 QQ（aiocqhttp）平台", pref, f, now="没找到加载着的 QQ 平台", why=why,
                  fix="点「创建机器人」，加一个 OneBot v11（aiocqhttp），再让协议端（NapCat）连上来。")


def chk_enabled(f):
    cfg = need(f, "config") or {}
    sch = f.get("schema")
    if not truthy(get(cfg, "main.enabled"), True):
        # 用户自己关的（十.1：用户自己改出来的归「建议」，9 个插件统一）
        return _pitem("core.enabled", G_SW, "warn", "「开启 鱼力max · 记忆卫生」关着：什么都不记", "main.enabled", f, now="关",
                      why="不记、不想起来、不带给模型（禁忌、防冒充也不管）；/记忆 我的、删照样能用。", fix="打开。")
    priv, grp = truthy(get(cfg, "main.private"), True), truthy(get(cfg, "main.group"), True)
    if not priv and not grp:
        return item("core.enabled", G_SW, "warn", "私聊、群里都关着：哪儿都不记", now="「开启」开着，「私聊里用」「群里用」两项都关",
                    why="哪儿都不记、不想起来。", fix="至少打开一项。", where=where_many(["main.private", "main.group"], sch, ver_of(f)),
                    ref="plugin:main.private", refs=["plugin:main.private", "plugin:main.group"])
    gs = [str(x).strip() for x in (get(cfg, "main.groups") or []) if str(x).strip()] if isinstance(get(cfg, "main.groups"), list) else []
    bits = ["私聊" if priv else "", ("群里（只在 " + str(len(gs)) + " 个群）" if gs else "群里") if grp else ""]
    return item("core.enabled", G_SW, "ok", "「开启 鱼力max · 记忆卫生」开着", now="在用：" + "、".join(b for b in bits if b))


def chk_session(f):
    """4.30 的会话覆盖（一.5 那三个键）：读得到才报，提示。私聊的只给一条总数（不列是谁）"""
    s = need(f, "session")
    if s is None:
        return []   # 4.29：没有会话覆盖
    hits = [h for h in (s.get("hits") or []) if isinstance(h, dict)]
    if not hits:
        return item("core.session", G_SW, "ok", "没有会话单独关了本插件或 AI", now=f"查了这次知道的 {int(s.get('checked') or 0)} 个会话")
    out, priv = [], 0
    for h in hits:
        if h.get("private"):
            priv += 1
            continue
        show = str(h.get("show") or "群#?")
        what = [x for x, y in (("关了本插件", h.get("plugin_off")), ("关了 AI", h.get("llm_off")), ("停用了这个会话", h.get("blacklisted"))) if y]
        why = "这个群里本插件不跑：不记、不想起来、禁忌也不管。" if h.get("plugin_off") else "这个群本来就不叫模型：记不上、也用不上。"
        # 「停用了这个会话」在 4.30 是「访问控制 → 黑名单」；关了本插件 / 关了 AI 在会话配置映射里（面板开「显示完整号码」能对上是哪个群）
        ref = "astrbot:platform_settings.id_blacklist" if h.get("blacklisted") and not (h.get("plugin_off") or h.get("llm_off")) else "astrbot:session"
        out.append(_aitem(f"core.session@{str(h.get('g') or '')[:6]}", G_SW, "info", f"{show} 单独{'、'.join(what) or '改了设置'}", ref, f,
                          now="4.30 的会话设置（会话配置映射 / 黑名单）", why=why, fix="是故意关的就不用管；不是就去改回来。",
                          scope=f"group:{show}", g=h.get("g")))
    if priv:
        out.append(_aitem("core.session.private", G_SW, "info", f"{priv} 个私聊单独关了本插件或 AI", "astrbot:session", f,
                          now="4.30 的会话设置（会话配置映射）", why="那几个私聊里不记、不想起来。", fix="是故意关的就不用管；不是就去改回来。"))
    return out


def _caps(f):
    return need(f, "caps") or {}


def chk_temp_part(f):
    if _caps(f).get("temp_part"):
        return item("cap.temp_part", G_CAP, "ok", "记得的事只告诉模型这一轮", now="不进对话记录、不改系统提示")
    # AstrBot 版本太老才会这样：不是用户改出来的 → 提示（十.1）
    return _aitem("cap.temp_part", G_CAP, "info", "这个 AstrBot 不能把记得的事带给模型", UPGRADE, f, now="这一版 AstrBot 没有「本轮临时段」",
                  why="照样记，但模型每轮看不到记得的事和群友明说过的禁忌（不会退回去改系统提示：那样会进对话记录）。",
                  fix="升级 AstrBot 到 4.29.4 或更新。")


def chk_web(f):
    if _caps(f).get("web"):
        return item("cap.web", G_CAP, "ok", "面板能用", now=W(f, "panel:"))
    return _aitem("cap.web", G_CAP, "info", "这个 AstrBot 上面板用不了", UPGRADE, f, now="这一版 AstrBot 没有插件页面的接口",
                  why="看不到面板（记了什么、拦下了什么、花了多少）；/记忆 指令照常能用。", fix="升级 AstrBot。")


def chk_steering(f):
    c = _caps(f)
    s = str(c.get("steering") or "")
    if s == "any_sender":
        if c.get("steer_key"):
            return item("cap.steering", G_CAP, "ok", "正在回时插进来的话：也记得上",
                        now="4.30：机器人正在回时又来的、找它的话先暂记，被并进那一轮的照样记上")
        return _aitem("cap.steering", G_CAP, "info", "正在回时插进来的话：也记得上（认法放宽了）", UPGRADE, f,
                      now="4.30：认不出这一版 AstrBot 用来标「没被并进去」的内部记号",
                      why="机器人正在回时又来的、找它的话，没定下来的一律当真记（宁可多记一句找它的话）。", fix="不用改；升级 AstrBot 后自动恢复。")
    if s == "same_sender":
        return item("cap.steering", G_CAP, "ok", "正在回时插进来的话：只并同一个人的", now="4.29：照旧在要叫模型的时候记这一句")
    return item("cap.steering", G_CAP, "skip", "正在回时插进来的话", now="认不出这一版的规则（照旧在要叫模型的时候记）")


def chk_errors(f):
    if _caps(f).get("run_end_reason"):
        return item("cap.errors", G_CAP, "ok", "认得出模型报错（4.30）：报错那句不记成机器人说的",
                    now="看报错码和结果类型；人格自定义的报错那句、报错开头也认")
    return item("cap.errors", G_CAP, "ok", "认得出模型报错（4.29.4）：报错那句不记成机器人说的",
                now="看报错开头（LLM 响应错误…）和人格自定义的报错那句；第三方 Agent 的报错也不算")


def chk_plugin_hooks(f):
    if _caps(f).get("plugin_hooks"):
        return item("cap.plugin_hooks", G_CAP, "ok", "有插件装上 / 卸下马上知道", now="装上 / 卸下 LivingMemory、别的记忆插件当场就跟着变")
    return item("cap.plugin_hooks", G_CAP, "info", "有插件装上 / 卸下：30 秒内知道", now="这一版 AstrBot 不通知插件装上 / 卸下",
                why="装上 / 卸下 LivingMemory、别的记忆插件以后，最多 30 秒才挂上 / 停用重叠的那块。", fix="不用改。")


def chk_na(f):
    """统一做法一.5 里本插件用不到的几条：v0.3.0 起不再列（「不适用」写成灰色一行只会让人以为哪里坏了）"""
    return []


def chk_model(f):
    if str(f.get("mode") or "") in ("lm", "yield", "off"):
        how = {"lm": "LivingMemory 在记，本插件不整理记忆", "yield": "装着别的长期记忆插件、按配置停用了这一块，本插件不整理记忆",
               "off": "本插件关着"}[f["mode"]]
        return item("model.extract", G_MODEL, "ok", "整理记忆用的模型：现在用不着", now=how)
    cfg = need(f, "config") or {}
    if int(_num(get(cfg, "extract.daily_max"), 20)) <= 0:
        return _pitem("model.extract", G_MODEL, "info", "整理记忆关着（每天最多 0 次）", "extract.daily_max", f,
                      now="只想起以前记的，不新记", why="不调模型、不花钱，也不会记新的事。", fix="想让它记：填一个大于 0 的数。")
    m = need(f, "model") or {}
    pid = str(m.get("provider_id") or "").strip()
    key = "extract.provider_id"
    if pid:
        if m.get("exists") is False:
            if f.get("booting") and m.get("providers_loaded") is False:
                return item("model.extract", G_MODEL, "skip", "整理记忆用的模型", now="开机时模型还没加载完：加载完会再查一遍")
            return _pitem("model.extract", G_MODEL, "warn", "选的整理记忆模型找不到了：在用对话模型", key, f,
                          now=f"填的是「{clip(scrub(pid), 30)}」", short="重新选一个",
                          why="对话模型往往最贵（常常还开着思考），每次整理记忆按它的价钱算。", fix="重新选一个还在的、便宜的模型。")
        return _pitem("model.extract", G_MODEL, "ok", "整理记忆用的模型选好了", key, f, now=clip(scrub(pid), 40))
    # 没另选便宜模型、退到对话模型：提示（十.1），不亮状态条；每天的上限照旧兜着。全新安装最该做的一件（新手先做，十一.2）
    last = str(m.get("last_model") or "")
    now = "留空：用这个会话的对话模型" + (f"（最近一次是「{clip(scrub(last), 30)}」）" if last else "")
    return _pitem("model.extract", G_MODEL, "info", "整理记忆用的是对话模型（往往最贵）", key, f, now=now, first=True,
                  why="整理一次几千 token 输入、几百 token 输出，按对话模型的价钱算；对话模型开着思考时还容易回错格式。",
                  fix="选一个便宜、快、不开思考的（手里没有就先去「模型提供商」加一个，或者在下拉最下面点「创建提供商」）。",
                  short="选一个便宜的模型", refs=[f"plugin:{key}", "astrbot:providers"])


def _num(v, d=0.0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return d
    return d if x != x else x


def chk_spend(f):
    if str(f.get("mode") or "") in ("lm", "yield", "off"):
        return item("spend.extract", G_COST, "ok", "整理记忆的花费：现在不整理", now="今天 0 次")
    s = need(f, "spend") or {}
    cap = int(_num(s.get("daily_max")))
    calls = int(_num(s.get("booked"), _num(s.get("calls"))))
    tk = s.get("tokens") or {}
    tok = int(_num(tk.get("in")) + _num(tk.get("hit")) + _num(tk.get("out")))
    now = f"今天 {fmt_num(calls)}/{fmt_num(cap)} 次 · 约 {fmt_num(tok)} token" + ("（有按字数估的）" if s.get("est") else "")
    tmax = int(_num(s.get("token_max")))
    min_est = int(_num(s.get("min_est")))
    if tmax and min_est and tmax < min_est:
        return _pitem("spend.extract", G_COST, "warn", "每天的 token 上限连整理一次都不够", "extract.daily_token_max", f,
                      now=f"上限约 {fmt_num(tmax)} token，整理一次最少约 {fmt_num(min_est)}", short="调大或者填 0",
                      why="每次都按估算先占名额：上限比整理一次还小，就一次都整理不了（明天也一样），攒满 80 行就开始扔。",
                      fix=f"调大（至少 {fmt_num(min_est * 2)} 左右），或者填 0（不限）。")
    sch = f.get("schema")
    pref = "plugin:extract.provider_id"
    fail_fix = ("看日志（" + W(f, LOGS) + "）里整理记忆失败的原因（超时 / 接口报错）；常超时就换个快的模型，或者调大「"
                + name_of("extract.timeout_sec", sch) + "」。")
    fail_refs = [pref, LOGS, "plugin:extract.timeout_sec"]
    if s.get("failed_out"):
        return _pitem("spend.extract", G_COST, "warn", "整理记忆今天失败太多次，先停到明天", "extract.provider_id", f,
                      now=now + f" · 今天失败 {int(_num(s.get('fail')))} 次",
                      why="失败不扣次数，可超时的那几次请求已经发出去了，服务商多半照样收钱：一天失败满「每天最多整理几次」那么多次就不再试，攒着的聊天留着。",
                      fix=fail_fix, short="看日志里为什么失败", refs=fail_refs)
    if s.get("breaker_open"):
        return _pitem("spend.extract", G_COST, "warn", "整理记忆用的模型连续失败，先停一会儿", "extract.provider_id", f,
                      now=now + f" · 连着失败 {int(_num(s.get('streak')))} 次",
                      why="停的这阵子谁都不整理（失败不扣次数，可超时的那次服务商多半照样收钱），攒着的聊天留着，到点先放一次试试；"
                          "试的又失败就停得更久（10 → 20 → 40 分钟…，最长 6 小时）。",
                      fix=fail_fix, short="看日志里为什么失败", refs=fail_refs)
    pf = int(_num(s.get("parse_fail")))
    if pf:
        return _pitem("spend.extract", G_COST, "warn", f"今天整理记忆用的模型 {pf} 次没按格式回", "extract.provider_id", f, now=now,
                      why="这次照样花了 token；同一段连着两次认不出就放弃。多半是开了思考、或者回到一半断了。",
                      fix="换一个便宜、不开思考的模型。")
    if cap > 0 and int(_num(s.get("left"), 1)) <= 0:   # 到上限是照设定在走、第二天自己清零：提示
        return _pitem("spend.extract", G_COST, "info", "今天整理记忆的次数用完了", "extract.daily_max", f, now=now,
                      why="今天不再整理（聊天、想起来照常），攒着的聊天留到明天。", fix="嫌少可以调大（每次几千 token）。")
    if tmax and tok >= tmax:
        return _pitem("spend.extract", G_COST, "info", "今天整理记忆用的 token 到上限了", "extract.daily_token_max", f, now=now,
                      why="今天不再整理，攒着的聊天留到明天。", fix="嫌少可以调大，或者填 0（不限）。")
    return item("spend.extract", G_COST, "ok", "整理记忆的花费在上限以内", now=now)


def chk_store(f):
    st = need(f, "store") or {}
    if st.get("readonly"):
        return _aitem("store", G_STORE, "error", "存档读不了：这次运行只读", RELOAD, f, now=clip(st.get("health") or "被别的程序占着", 60),
                      why="不写盘、不整理、不删（免得拿空的盖掉好存档）；占用解除后会自动再读。",
                      fix="把插件数据目录（" + W(f, STORE_WHERE) + "）从杀毒 / 同步盘 / 备份软件里排除，或者重载插件。",
                      refs=[RELOAD, STORE_WHERE])
    if st.get("writable") is False:
        return _aitem("store", G_STORE, "error", "存档写不进去", STORE_WHERE, f, now="插件数据目录没有写权限",
                      why="记下的、删掉的重启以后都会丢。", fix="给这个目录写权限。")
    bits = []
    if st.get("last_write_hm"):
        bits.append(f"最近一次写盘 {st['last_write_hm']}（{ago_text(st.get('last_write_ago'))}）")
    bits.append(f"最近一次备份 {st['backup']}" if st.get("backup") else "还没有每日备份（第二天第一次写盘时做）")
    now = " · ".join(bits)
    if st.get("health"):
        return _aitem("store", G_STORE, "warn", "存档坏过", STORE_WHERE, f, now=clip(st["health"], 80) + "；" + now,
                      why="坏的那份改名留着（memory.broken.<时间>.json），数据已经用备份恢复或者从空的开始了。",
                      fix="不用改；要找回坏之前的，照详细说明里「存档坏了」一节手动恢复（" + DOC_URL + "）。", short="要找回就手动恢复")
    if st.get("pending_health"):
        return item("store", G_STORE, "info", "攒着的聊天（pending.json）坏过", now=clip(st["pending_health"], 80),
                    why="坏的那份改名留着；重启前攒着的那几句可能没接上。", fix="不用改。")
    if int(_num(st.get("broken"))):
        return _aitem("store", G_STORE, "info", f"存档能读写（留着 {int(_num(st['broken']))} 份以前的坏档）", STORE_WHERE, f, now=now,
                      why="以前坏过的那几份改名留着，最多留 3 份。", fix="确认不用了可以删掉 memory.broken.*.json。")
    return item("store", G_STORE, "ok", "存档能读写", now=now)


def chk_tz(f):
    t = need(f, "tz") or {}
    src = str(t.get("source") or "")
    label = str(t.get("label") or "北京时间")
    name = str(t.get("name") or "").strip()
    how = {"tz": "本插件以前填的「按哪个时区换算「明天」」", "tz_hours": "本插件以前填的「时区（老写法）」", "astrbot": "跟 AstrBot 的时区"}.get(src, "跟 AstrBot 的时区")
    now = f"「明天」按{label}换成日期（{how}）"
    warn = str(t.get("warn") or "")
    if warn.startswith("AstrBot 没配时区"):   # AstrBot 的时区清空了：本插件按北京时间算（AstrBot 自己按服务器时间）
        return _aitem("tz", G_TZ, "info", f"时区：{label}（AstrBot 没配时区）", TZ_REF, f, now=now,
                      why="AstrBot 的时区清空了：本插件按北京时间换算「明天」，AstrBot 给模型的「现在」是服务器时间，服务器不在北京时间时两边会差几个小时。",
                      fix="填上时区（比如 Asia/Shanghai）。")
    if warn and name.lower() in SAME_AS_BEIJING:   # 认不出也是按北京时间算：结果一样（多半是机器上没装 tzdata）→ 提示
        return _aitem("tz", G_TZ, "info", f"时区「{clip(name, 30)}」按北京时间算", "astrbot:pip", f, now=clip(warn, 120),
                      why="按北京时间算跟这个时区一样，「明天」换成的日期不会错；只是换别的时区之前得先装上时区数据。",
                      fix="不用改；要换时区就先装上 tzdata（在「安装 Pip 库」里填 tzdata）。", refs=["astrbot:pip", TZ_REF])
    if warn and src in ("tz", "tz_hours"):
        # 本插件以前填的那一项（v0.3.0 起不在配置页显示了）认不出：配置页上改不了 —— 照实说只能手改配置文件、清空了就跟 AstrBot 走
        ref = f"plugin:extract.{src}"
        return item("tz", G_TZ, "warn", "时区没对上（本插件以前填的那一项认不出）", now=now, why=clip(warn, 100),
                    fix="把它清空（留空 = 跟 AstrBot「系统设置」里的时区），或者写成 IANA 时区名（比如 Asia/Shanghai）。",
                    where=W(f, ref), ref=ref, refs=[ref, TZ_REF])
    if warn:
        return _aitem("tz", G_TZ, "warn", "时区没对上", TZ_REF, f, now=now, why=clip(warn, 100),
                      fix="写成 IANA 时区名（比如 Asia/Shanghai）；Windows 上没装 tzdata 时，先在「安装 Pip 库」里装 tzdata。",
                      refs=[TZ_REF, "astrbot:pip"])
    return item("tz", G_TZ, "ok", f"时区：{label}", now=now)


def chk_tz_profiles(f):
    """4.30 给模型的「现在」按这个会话路由到的那份配置文件的 timezone 算（astr_agent_runtime/main_agent/config.py:141；4.29 一律默认配置），
    本插件换算「明天」用的是一个钟：有配置文件的时区（现在的 UTC 偏移）跟本插件的不一样 → 用那份配置的会话，半夜前后日期可能差一天。
    tz_profiles：[{"name", "tz", "same"}]（checkup_mod 按现在的偏移比好）；4.29、只有一份配置 → 不报"""
    v = version_tuple(f.get("astrbot"))
    if not v or v < (4, 30):
        return []
    rows = [p for p in (need(f, "tz_profiles") or []) if isinstance(p, dict)]
    if len(rows) < 2:
        return []
    t = need(f, "tz") or {}
    diff = [p for p in rows if str(p.get("tz") or "").strip() and p.get("same") is False]
    if not diff:
        return item("tz.profiles", G_TZ, "ok", f"{len(rows)} 份配置文件的时区跟本插件一样", now=f"都按{t.get('label') or '北京时间'}")
    shown = "；".join(f"「{clip(p.get('name'), 12)}」{clip(p.get('tz'), 24)}" for p in diff[:3]) + (f" 等 {len(diff)} 份" if len(diff) > 3 else "")
    return _aitem("tz.profiles", G_TZ, "warn", f"{len(diff)} 份配置文件的时区跟本插件不一样", TZ_REF, f, now=shown,
                  why=f"4.30 上给模型的「现在」按会话用的那份配置文件的时区算；本插件把「明天」「下周三」换成日期按的是{t.get('label') or '北京时间'}："
                      "用这几份配置的群 / 私聊，半夜前后换出来的日期可能跟模型理解的差一天。",
                  fix="把这几份配置文件的时区改成一样的。")


# ════════════════════════════ AstrBot 自带设置里会打架的（三.5）════════════════════════════
def _profiles(f):
    return [p for p in (need(f, "profiles") or []) if isinstance(p, dict)]


def compress_key(astrbot_version):
    """上下文压缩的键名：4.29 是 agent_runner.config.compression.overflow_strategy，4.30 改成 agent.config.…"""
    t = version_tuple(astrbot_version)
    return COMPRESS_KEY["4.30"] if t and t >= (4, 30) else COMPRESS_KEY["4.29"]


def chk_compress(f):
    """上下文压缩选了「由 LLM 压缩上下文」（两版默认都是它，AstrBot 的出厂设置）→ 提示：压缩出来的摘要会把推断压进对话记录"""
    key = compress_key(f.get("astrbot") if not isinstance(f.get("astrbot"), Err) else "")
    hit, seen = [], 0
    for p in _profiles(f):
        v = get(p.get("cfg"), key)
        if v is None:
            alt = COMPRESS_KEY["4.29"] if key == COMPRESS_KEY["4.30"] else COMPRESS_KEY["4.30"]
            v = get(p.get("cfg"), alt)
        if v is None:
            continue
        seen += 1
        if str(v) == "llm_compress":
            hit.append(str(p.get("name") or "默认"))
    if not seen:
        return item("astrbot.compress", G_ASTR, "skip", "上下文压缩", now="读不到压缩策略这一项")
    if hit:
        many = len(hit) > 1 or hit[0] != "默认"
        return _aitem("astrbot.compress", G_ASTR, "info", "上下文压缩选了「由 LLM 压缩上下文」", COMPRESS_REF, f,
                      now="配置文件：" + "、".join(clip(x, 12) for x in hit[:4]) + (" 等" if len(hit) > 4 else ""),
                      why="聊天很长时，AstrBot 让模型把旧对话压成一段摘要放回对话记录：摘要里可能带着对人的推断（本插件管不到那段）。",
                      fix="不在意就不用改；想干净一点选「按对话轮数截断」" + ("（先在页面上方切到上面写的那份配置文件）" if many else "") + "。")
    return item("astrbot.compress", G_ASTR, "ok", "上下文压缩：按对话轮数截断", now=f"查了 {seen} 份配置文件")


def chk_streaming(f):
    """流式输出开着 → 提示：机器人的话按模型原文记（发送后钩子可能不来）"""
    hit = []
    for p in _profiles(f):
        ps = get(p.get("cfg"), "provider_settings") or {}
        if not callable(getattr(ps, "get", None)):
            continue
        on = truthy(ps.get("streaming_response"), False)
        if on and str(ps.get("unsupported_streaming_strategy") or "realtime_segmenting") == "turn_off":
            on = False   # QQ 不支持流式、又选了「关闭流式回复」：照普通的一次发
        if on:
            hit.append(str(p.get("name") or "默认"))
    seen = _caps(f).get("stream_seen")
    if hit or seen is not None:
        now = ("配置文件：" + "、".join(clip(x, 12) for x in hit[:4])) if hit else "这一轮单独开了流式"
        if seen is not None:
            now += f" · 最近一次流式的一轮 {ago_text(seen)}"
        return _aitem("astrbot.streaming", G_ASTR, "info", "「流式输出」开着", "astrbot:provider_settings.streaming_response", f, now=now,
                      why="QQ 上按「实时分段回复」边生成边发，发送后的那一步可能不来：机器人那一行按模型原文记（报错、叫停的那句不算）。",
                      fix="不用改；想跟以前一样按发出去的那份记，就关掉。")
    return item("astrbot.streaming", G_ASTR, "ok", "「流式输出」关着", now="机器人那一行按真发出去的那份记")


def chk_admins(f):
    """admins_id 里没有数字 QQ（默认 ["astrbot"]，AstrBot 的出厂设置）→ 提示：防冒充这时只保护群主和另外填的号"""
    hit, seen = [], 0
    for p in _profiles(f):
        ids = get(p.get("cfg"), "admins_id")
        if ids is None:
            continue
        seen += 1
        if not any(re.fullmatch(r"\d{5,}", str(x).strip()) for x in (ids if isinstance(ids, (list, tuple)) else [ids])):
            hit.append(str(p.get("name") or "默认"))
    if not seen:
        return item("astrbot.admins", G_ASTR, "skip", "AstrBot 管理员", now="读不到管理员 ID 这一项")
    if hit:
        # AstrBot 的出厂设置（admins_id = ["astrbot"]）：全新安装最该做的另一件（新手先做，十一.2）
        return _aitem("astrbot.admins", G_ASTR, "info", "AstrBot 管理员里没有 QQ 号", "astrbot:admins_id", f, first=True,
                      now="配置文件：" + "、".join(clip(x, 12) for x in hit[:4]),
                      why="防冒充这时只保护各群群主和本插件里另外填的号；私聊里用不了 /记忆 体检、/记忆 看别人的。",
                      fix="把你的 QQ 号填进去（私聊机器人发 /sid 看）。", short="填上你的 QQ 号")
    return item("astrbot.admins", G_ASTR, "ok", "AstrBot 管理员填了 QQ 号", now="防冒充保护他们、各群群主和另外填的号")


# ════════════════════════════ 和别的插件（三.4 第 10 条；十.1：只列装了的）════════════════════════════
def chk_lm(f):
    lm = need(f, "lm") or {}
    if not lm.get("installed"):
        return []   # 没装：不写一条（体检明细最后那行「同类插件：认得 N 个，现在装了 M 个」里数）
    ver = str(lm.get("version") or "?")
    if str(lm.get("mode") or "auto") == "ignore":
        return _pitem("peer.lm", G_PEER, "warn", f"装着 LivingMemory {ver}，设成了「不管它」：两套一起记", "livingmemory.mode", f,
                      now="本插件自己整理、自己带给模型；它也照样记、照样带",
                      why="两套长期记忆一起带给模型、一起花钱，同一件事可能说两遍。", fix="想只留一套：改回「当它的卫生层」，或者在它那边关掉。")
    if not lm.get("found"):
        return item("peer.lm", G_PEER, "ok", f"装着 LivingMemory {ver}，没在用", now=clip(lm.get("why") or "本插件的「开启」关着", 40))
    out = []
    tier, twhy = str(lm.get("tier") or ""), str(lm.get("tier_why") or "")
    if not lm.get("write_on"):
        out.append(_pitem("peer.lm", G_PEER, "warn", "LivingMemory：写入前过滤关着", "livingmemory.write_filter", f, now=f"LivingMemory {ver}",
                          why="它写进库的总结不洗：对人的判断、号码、「明天」原样留着；本插件自己整理记忆照样先停着。", fix="打开。"))
    elif lm.get("write"):
        if tier == "untested":
            out.append(_aitem("peer.lm", G_PEER, "info", f"LivingMemory {ver}：写入前过滤挂上了", LOGS, f,
                              now="当它的卫生层：本插件自己整理记忆、想起事实先停着" + (f"（{clip(twhy, 50)}）" if twhy else ""),
                              why=f"能挂，但这一版没实测过（实测过的是 {LM_TESTED}）：遇到问题先看日志。", fix="不用改。"))
        else:
            out.append(item("peer.lm", G_PEER, "ok", f"LivingMemory {ver}：写入前过滤挂上了", now="当它的卫生层：本插件自己整理记忆、想起事实先停着"))
    elif str(lm.get("write_why") or "") == LM_NOT_READY:
        out.append(item("peer.lm", G_PEER, "skip", f"LivingMemory {ver}：写入前过滤", now="它还在后台初始化：好了就挂（最多 30 秒）"))
    else:
        out.append(_pitem("peer.lm", G_PEER, "warn", f"LivingMemory {ver}：写入前过滤没挂上", "livingmemory.mode", f,
                          now=clip(lm.get("write_why") or "", 60),
                          why="它写进库的总结不洗；本插件自己整理记忆照样先停着（不两套一起记）。",
                          fix=f"换成测过的版本（LivingMemory {LM_TESTED}）；或者想让本插件自己记：设成「不管它」。",
                          refs=["plugin:livingmemory.mode", "astrbot:plugins"]))
    if lm.get("recall_on"):
        if lm.get("recall"):
            out.append(item("peer.lm.recall", G_PEER, "ok", "LivingMemory：召回后按遗忘曲线开着", now="它带给模型的那段：模糊的标出来、想不起来的拿掉"))
        else:
            out.append(_pitem("peer.lm.recall", G_PEER, "warn", "LivingMemory：召回后按遗忘曲线没在做", "livingmemory.recall_fade", f,
                              now=clip(lm.get("recall_why") or "", 60),
                              why="它带给模型的那段原样不动（不影响写入前过滤、禁忌）。",
                              fix=f"换成测过的版本（LivingMemory {LM_TESTED}）；不想看到这条就关掉这一项。"))
    return out


def chk_others(f):
    others = [e for e in (need(f, "others") or []) if isinstance(e, dict)]
    if not others:
        return []   # 没装：不写一条（同类插件那行里数）
    names = "、".join(clip(e.get("name") or e.get("key"), 16) for e in others[:4]) + (f" 等 {len(others)} 个" if len(others) > 4 else "")
    if str(f.get("other_mode") or "remind") == "guard_only":
        return _pitem("peer.others", G_PEER, "info", f"装着别的长期记忆插件，停用了重叠的那块：{names}", "livingmemory.other_memory", f,
                      now="本插件不整理记忆、不把记得的事带给模型；禁忌、防冒充、/记忆 照常",
                      why="它停用 / 卸载以后本插件自动恢复。", fix="想两套一起用：改回「只提醒」。")
    offs = "；".join(f"{clip(e.get('name'), 16)}：{clip(e.get('off'), 40)}" for e in others[:2])
    return _pitem("peer.others", G_PEER, "warn", f"装着别的长期记忆插件：{names}", "livingmemory.other_memory", f,
                  now="两套一起记、一起带给模型", why="同一件事可能说两遍、花两份钱。", short="只留一套",
                  fix=f"想只留一套：去它那边关（{offs}），或者这一项设成「只留禁忌、防冒充、自助」。")


def chk_aiguard(f):
    a = need(f, "aiguard") or {}
    if a.get("installed") and a.get("api"):
        return item("peer.aiguard", G_PEER, "ok", "装着鱼力max · 认 AI：它认出来的别家机器人说的不记成事实")
    if a.get("installed"):
        return _aitem("peer.aiguard", G_PEER, "info", "装着鱼力max · 认 AI，但它版本太老", "astrbot:plugins", f,
                      now="它没有「是不是机器人」的接口", why="别家机器人只认平台标的和本插件里填的号。", fix="在插件页把认 AI 更新到最新版。")
    return _pitem("peer.aiguard", G_PEER, "info", "没装鱼力max · 认 AI", "guard.bot_ids", f,
                  now="别家机器人只认平台标的和本插件里填的号",
                  why="群里别的 QQ 机器人说的话可能被当成真人说的记下来。",
                  fix="把它们的号填进来，或者去插件市场搜「鱼力max」装上认 AI。", refs=["plugin:guard.bot_ids", "astrbot:market"])


def peers_of(f):
    """面板体检明细最后那行「同类插件：认得 N 个，现在装了 M 个」→ {"known": [显示名], "installed": [显示名]}；读不到 → None。
    认得的：LivingMemory（装了本插件当它的卫生层）+ core/yields.py 那张表里的别的长期记忆插件"""
    lm, others = (f or {}).get("lm"), (f or {}).get("others")
    if isinstance(lm, Err) or isinstance(others, Err):
        return None
    keys = {str(e.get("key") or "") for e in (others or []) if isinstance(e, dict)}
    installed = ([LM_NAME] if isinstance(lm, dict) and lm.get("installed") else []) + [e["name"] for e in Y.TABLE if e["key"] in keys]
    return {"known": [LM_NAME] + [e["name"] for e in Y.TABLE], "installed": installed}


# ════════════════════════════ 本插件自己的（三.6）════════════════════════════
def chk_progress(f):
    """攒了几句、还差几轮 / 几分钟整理（跟 /记忆 我的 为空时同一句）：全局一条总数 + 每个攒着的群一条（只给本群看）"""
    if str(f.get("mode") or "") in ("lm", "yield", "off"):
        return []
    pend = need(f, "pending") or {}
    out = [item("own.pending", G_OWN, "ok", "还没整理的聊天",
                now=f"{int(_num(pend.get('scopes')))} 个会话、共 {fmt_num(pend.get('lines'))} 句（重启不丢）")]
    for p in need(f, "progress") or ():
        if not isinstance(p, dict):
            continue
        show, g = str(p.get("show") or "群#?"), str(p.get("g") or "")
        out.append(item(f"own.progress@{g[:6]}", G_OWN, "ok", f"{show}：还没整理的 {int(_num(p.get('rounds')))} 轮",
                        now=clip(p.get("text"), 120), scope=f"group:{show}", g=g))
    return out


def chk_holds(f):
    """面板「这一阵」设的临时设置（先别记 N 小时，到点自己恢复）：有就出一条提示（十一.4；全新安装没有，体检不变）"""
    rows = [r for r in (f.get("holds") or []) if isinstance(r, dict)] if not isinstance(f.get("holds"), Err) else []
    if not rows:
        return []
    def to(t):   # 「到 21:00」/「到明天 08:00」（跟 fishkit 一个写法）
        t = str(t or "?")
        return "到" + (" " if t[:1].isascii() else "") + t

    shown = "；".join(f"{r.get('where') or ''}{'' if str(r.get('where') or '')[-1:] in ('', '群', '聊') else ' '}{r.get('what') or ''}"
                     f"（{to(r.get('until_text'))}）" for r in rows[:3]) + (f" 等 {len(rows)} 条" if len(rows) > 3 else "")
    return _aitem("own.holds", G_OWN, "info", "这一阵有临时设置（到点自己恢复）", "panel:", f, now=shown,
                  why="设了「先别记」的地方：这阵子的聊天不记、不整理（不花钱）；已经记下的照样想得起来。",
                  fix="不用管，到点自己恢复；要提前撤销：面板最上面「这一阵」里点「撤销」。")


def chk_lm_wash(f):
    """装着 LivingMemory、写入前过滤挂着：今天洗了几次、拿掉几句、档案拦下几条"""
    lm = need(f, "lm") or {}
    if not (lm.get("found") and lm.get("write")):
        return []
    d = need(f, "lm_today") or {}
    bits = [f"洗了 {fmt_num(d.get('cleaned', 0))} 次"]
    for k, name in (("dropped", "拿掉判断"), ("profile_dropped", "用户档案的更新拦下"), ("qq", "洗掉号码"), ("secret", "去掉密钥 / 证件号"),
                    ("taboo_hidden", "按禁忌拿掉")):
        if _num(d.get(k)):
            bits.append(f"{name} {fmt_num(d.get(k))}")
    return item("own.lm_wash", G_OWN, "ok", "今天 LivingMemory 写入前洗了一道", now="、".join(bits))


def chk_reaction(f):
    """群友说「你记错了 / 别提了」管不管用（memhyg-C2）：今天认了几次"""
    cfg = need(f, "config") or {}
    if not truthy(get(cfg, "recall.reaction"), True):
        return _pitem("own.reaction", G_OWN, "info", "群友说「你记错了」「别提了」不管用（关着）", "recall.reaction", f,
                      now="关", why="被他说不对的那条照样每次想起来都加强。", fix="想让它管用就打开。")
    r = need(f, "react_today") or {}
    n = {k: int(_num(r.get(k))) for k in ("correct", "deny", "never", "avoid")}
    if not any(n.values()):
        return item("own.reaction", G_OWN, "ok", "群友说「你记错了」「别提了」管用", now="今天还没人这么说过")
    return item("own.reaction", G_OWN, "ok", "群友说「你记错了」「别提了」管用",
                now=f"今天：说记错了 {n['correct']} 次、没这回事 {n['deny']} 次、没说过 {n['never']} 次、别提了 {n['avoid']} 次（面板能找回）")


def chk_numbers(f):
    """数字配置超出范围：照最近的上 / 下限算（保存时 AstrBot 不校验范围）→ 建议。
    不在配置页显示的（价格这种 invisible 的）不查：体检不叫人改配置页上没有的项（十一.1）；每一项都写范围和去哪改"""
    cfg = need(f, "config") or {}
    sch = f.get("schema")
    bad = []
    for key, lo, hi, dv in NUMS:
        if sch and is_hidden(key, sch):
            continue
        v = get(cfg, key)
        if v is None or v == "":
            continue
        rng = f"（范围 {fmt_num(lo)}～{fmt_num(hi)}）"
        try:
            x = float(v)
        except (TypeError, ValueError):
            bad.append((key, f"「{clip(v, 12)}」看不懂，按 {fmt_num(dv)} 算{rng}"))
            continue
        if x != x:
            bad.append((key, f"看不懂，按 {fmt_num(dv)} 算{rng}"))
        elif x < lo:
            bad.append((key, f"填的 {fmt_num(x)} 太小，按 {fmt_num(lo)} 算{rng}"))
        elif x > hi:
            bad.append((key, f"填的 {fmt_num(x)} 太大，按 {fmt_num(hi)} 算{rng}"))
    fz, ft = _num(get(cfg, "forget.fuzzy"), 0.5), _num(get(cfg, "forget.faint"), 0.2)
    if ft > fz:
        bad.append(("forget.faint", f"比「{name_of('forget.fuzzy', sch)}」（{fmt_num(fz)}）还大，按 {fmt_num(fz)} 算（要比它小）"))
    if not bad:
        return item("own.numbers", G_OWN, "ok", "数字配置都在范围里")
    keys = list(dict.fromkeys(k for k, _w in bad))
    refs = [f"plugin:{k}" for k in keys]
    return item("own.numbers", G_OWN, "warn", f"{len(keys)} 项数字超出范围", now="；".join(f"{name_of(k, sch)}：{w}" for k, w in bad[:3]),
                why="超出的按最近的上 / 下限算（不报错）。", fix="改成范围里的数。",
                where="；".join(W(f, r) for r in refs[:3]), ref=refs[0], refs=refs)


CHECKS = (
    ("core.version", G_VER, "版本", chk_version),
    ("core.platform", G_PLAT, "平台", chk_platform),
    ("core.enabled", G_SW, "开启", chk_enabled),
    ("core.session", G_SW, "会话覆盖", chk_session),
    ("cap.temp_part", G_CAP, "把记得的事带给模型", chk_temp_part),
    ("cap.web", G_CAP, "面板", chk_web),
    ("cap.steering", G_CAP, "正在回时插进来的话", chk_steering),
    ("cap.errors", G_CAP, "认得出模型报错", chk_errors),
    ("cap.plugin_hooks", G_CAP, "插件装上 / 卸下", chk_plugin_hooks),
    ("model.extract", G_MODEL, "整理记忆用的模型", chk_model),
    ("spend.extract", G_COST, "整理记忆的花费", chk_spend),
    ("store", G_STORE, "存档", chk_store),
    ("tz", G_TZ, "时区", chk_tz),
    ("tz.profiles", G_TZ, "各配置文件的时区", chk_tz_profiles),
    ("astrbot.compress", G_ASTR, "上下文压缩", chk_compress),
    ("astrbot.streaming", G_ASTR, "流式输出", chk_streaming),
    ("astrbot.admins", G_ASTR, "AstrBot 管理员", chk_admins),
    ("peer.lm", G_PEER, "LivingMemory", chk_lm),
    ("peer.others", G_PEER, "别的长期记忆插件", chk_others),
    ("peer.aiguard", G_PEER, "鱼力max · 认 AI", chk_aiguard),
    ("own.progress", G_OWN, "还没整理的聊天", chk_progress),
    ("own.holds", G_OWN, "这一阵的临时设置", chk_holds),
    ("own.lm_wash", G_OWN, "LivingMemory 写入前洗了几次", chk_lm_wash),
    ("own.reaction", G_OWN, "「你记错了」「别提了」", chk_reaction),
    ("own.numbers", G_OWN, "数字配置", chk_numbers),
)


# ════════════════════════════ 跑、汇总 ════════════════════════════
def _why(e):
    s = str(e or "").strip()
    return clip(scrub(s or type(e).__name__), 40)


def level(x):
    """一项的级别（跟 fishkit.check_level 一样：老写法 ok + tip 当 info）"""
    s = str((x or {}).get("status") or "")
    if s == "ok" and x.get("tip"):
        return "info"
    return s if s in STATUS else "skip"


def _rank(x):
    """要处理 → 建议 → 提示 → 正常 → 查不了（跟 fishkit.check_sort 一样）"""
    return STATUS.index(level(x))


def counts(items):
    """{"error", "warn", "info", "ok", "skip"} 各几项（跟 fishkit.check_counts 一样）"""
    c = {k: 0 for k in STATUS}
    for x in items:
        if isinstance(x, dict):
            c[level(x)] += 1
    return c


def run_all(f, checks=None):
    """跑全部 → 三.2 的结构（加十.1 的 info、faq、peers）。单项抛异常 → skip「这一项查不了：原因」；返回不是 dict / list 的当没这一项"""
    items = []
    for cid, group, title, fn in CHECKS if checks is None else checks:
        try:
            got = fn(f)
        except Exception as e:  # noqa: BLE001
            got = item(cid, group, "skip", title, now=f"这一项查不了：{_why(e)}")
        for x in got if isinstance(got, list) else [got]:
            if isinstance(x, dict) and x.get("status") in STATUS:
                items.append(x)
    items.sort(key=_rank)
    for x in items:
        q = faq_for(x)
        if q:
            x["faq"] = q
    av = f.get("astrbot")
    rep = {
        "plugin": str(f.get("plugin") or ""),
        "name": str(f.get("name") or ""),
        "version": str(f.get("version") or ""),
        "astrbot": "" if isinstance(av, Err) else norm_version(av),
        "at": int(_num(f.get("at"))),
        "summary": counts(items),
        "items": items,
    }
    try:
        pe = peers_of(f)
    except Exception:  # noqa: BLE001  读不出：不写这一行
        pe = None
    if pe is not None:
        rep["peers"] = pe
    return rep


def visible(items, g=None, all_=False):
    """这个人这次能看的那几项：all_（私聊里的 AstrBot 管理员、面板、开机日志）→ 全部；群里（g = 这个群的键）→ 全局项 + 本群的；
    私聊里别人（g 空）→ 只有全局项（三.2：群里发指令只给 global 和本群的）"""
    items = list(items or [])
    if all_:
        return items
    return [x for x in items if x.get("scope") == "global" or (g and x.get("_g") == g)]


def _clean(v):
    if isinstance(v, str):
        return scrub(v)
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if not str(k).startswith("_")}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def public(rep, items=None, **extra):
    """给面板 / 外面看的那一份：去掉 _ 开头的内部字段，字里 5 位以上的数字打掉；items 给了就只放这几项（汇总跟着重算）"""
    r = dict(rep or {})
    r["items"] = list(r.get("items") or []) if items is None else list(items)
    r["summary"] = counts(r["items"])
    r.update(extra)
    return _clean(r)


def problems(items):
    """要处理 → 建议（聊天、状态条只列这两级）"""
    return sorted([x for x in items if level(x) in ("error", "warn")], key=_rank)


def fix_text(x):
    """「改：」那一句：去哪改 → 怎么改（「…→「流式输出」→ 关掉」；跟 fishkit.check_fix_text 一样）"""
    where, fix = str(x.get("where") or "").strip(), str(x.get("fix") or "").strip()
    if where and fix:
        return where + ("→ " if where.endswith(("」", "）")) else " → ") + fix
    return where or fix


# ════════════════════════════ 常见问题：症状 → 先看什么 → 改哪项 ════════════════════════════
# README「常见问题」、体检里每一项下面那条（faq）用这一份。fix 里每一项：(配置项, 怎么改)；配置项写 plugin:分组.键 / astrbot:键，
# 不是配置的（跟它说一句、发哪条指令）写 ""；a 是体检里那条常见问题后面跟的一两句怎么办。
# 第一行「装了没反应」，最后一行指向体检（单测会对）；README 第一屏放得下：4～8 行（统一做法六.1）
FAQ = (
    {
        "id": "no_effect",
        "symptom": "装了没反应 / 没记住我说的",
        "look": "私聊机器人发 /记忆 我的：没记什么的时候会说攒了几轮、还差几轮整理、今天还能整理几次；群主、群管理员发 /记忆 体检",
        "fix": (("plugin:main.enabled", "确认开着"), ("plugin:extract.daily_max", "确认不是 0"),
                ("plugin:extract.every_rounds", "嫌整理得慢就调小（每次整理都调一次模型）")),
        "a": "私聊发 /记忆 我的 看攒了几轮、还差几轮整理；还是不行就按体检说的改（「开启」开没开、每天次数、整理用的模型连不上）。",
    },
    {
        "id": "cost",
        "symptom": "花钱太多",
        "look": "面板最上面那行「额外调模型 几次 / 上限」，点开「花了多少（细账）」：今天整理了几次、用了多少 token、用的哪个模型",
        "fix": (("plugin:extract.provider_id", "选一个便宜、快、不开思考的模型（留空 = 对话模型，往往最贵；面板「体检明细」里也能直接选）"),
                ("plugin:extract.daily_max", "调小"), ("plugin:extract.daily_token_max", "填一个每天的 token 上限")),
        "a": "给「整理记忆」选一个便宜、不开思考的模型；还嫌多就调小每天最多整理几次。装了两套长期记忆的只留一套。",
    },
    {
        "id": "wrong",
        "symptom": "记错了 / 记了不该记的",
        "look": "/记忆 我的 看是哪一条；面板「拦下的」页签有每次整理时拦下的句子和原因（打过码）",
        "fix": (("", "直接跟它说「你记错了」：刚提起的那条标「说过记错了」、不再加强；不想留就 /记忆 删 <编号>"),
                ("plugin:recall.reaction", "确认开着")),
        "a": "直接跟它说「你记错了」；不想留就 /记忆 删 <编号>。",
    },
    {
        "id": "taboo",
        "symptom": "老提我不想提的事",
        "look": "/记忆 我的 里有没有那条禁忌（「别提 X」）；只有明说「别提 X」「别叫我 X」才记，在哪说的在哪生效",
        "fix": (("", "跟它说「别提 X 了」：之后关于 X 的记忆不带给模型（你明着问的除外）"),
                ("plugin:guard.taboo", "确认开着"), ("plugin:recall.reaction", "确认开着：说「别提了」以后，刚提起的那条你不问就不提")),
        "a": "跟它明说「别提 X 了」，之后关于 X 的记忆不带给模型。",
    },
    {
        "id": "name",
        "symptom": "不记得怎么称呼我",
        "look": "/记忆 我的 里称呼那条是不是「钉住」；只有本人说的称呼、名字、生日才每轮都带",
        "fix": (("plugin:recall.speaker_card", "确认开着"), ("plugin:recall.speaker_card_chars", "别填 0")),
        "a": "跟它说一句「以后叫我 X」，整理以后会钉住、每轮都带。",
    },
    {
        "id": "lm",
        "symptom": "装了 LivingMemory 以后本插件不记了",
        "look": "这是故意的：两套一起记会一起带给模型、一起花钱，本插件改当它的卫生层（它写库之前洗一道）",
        "fix": (("plugin:livingmemory.mode", "想让本插件自己记：设成「不管它」"),),
        "a": "装了 LivingMemory 时本插件只替它把关，不另外记一套；它的写入前过滤没挂上时按体检说的换版本。",
    },
    {
        "id": "date",
        "symptom": "「明天」换成的日期不对",
        "look": "发 /记忆 体检，看「时区」那一条",
        "fix": (("astrbot:timezone", "写成 IANA 时区名，比如 Asia/Shanghai"),),
        "a": "「明天」按 AstrBot「系统设置」里的时区换成日期：写成 IANA 时区名（比如 Asia/Shanghai）。",
    },
    {
        "id": "other",
        "symptom": "别的不对劲 / 不知道哪里不对",
        "look": "群主、群管理员或 AstrBot 管理员发 /记忆 体检（只读，不改设置），按它说的改；面板最上面点开「体检明细」能看全部",
        "fix": (("", "照体检里的「改：」去改；还不行就把体检结果（已经打码）贴到 README「反馈」里说的地方"),),
        "a": "发 /记忆 体检，按它说的改。",
    },
)
README_FAQ = tuple(e["id"] for e in FAQ)   # README「常见问题」放整张表（v0.3.0 起没有面板「哪里不对」页签了）
# 体检哪一项（id 或 id 前缀）对上哪条常见问题：只给 error / warn 配（十.1）
FAQ_OF = (
    ("core.platform", "no_effect"), ("core.enabled", "no_effect"), ("spend.extract", "no_effect"),
    ("model.extract", "cost"), ("peer.others", "cost"),
    ("peer.lm", "lm"), ("peer.lm.recall", "lm"),
    ("tz", "date"), ("tz.profiles", "date"),
    ("store", "other"), ("own.numbers", "other"),
)


def faq_for(x):
    """这一项（error / warn）下面跟的那条常见问题 → {"q": 症状（README 里一字不差）, "a": 一两句怎么办}；没有 → None"""
    if level(x) not in ("error", "warn"):
        return None
    iid = str(x.get("id") or "")
    for pre, fid in FAQ_OF:
        if iid == pre or iid.startswith(pre + "@"):
            e = next((e for e in FAQ if e["id"] == fid), None)
            if e:
                return {"q": e["symptom"], "a": e["a"]}
    return None


def faq_refs():
    """表里提到的所有配置项（单测拿去对）"""
    return [r for e in FAQ for r, _ in e["fix"] if r]


def faq_rows(schema=None):
    """[{id, symptom, look, a, fix: [{ref, name, where, how}]}]。where 用 fishkit 的位置表、不知道用户是哪版 AstrBot（README）：
    两版不一样的地方两版都写（astrbot=""）"""
    out = []
    for e in FAQ:
        fx = []
        for ref, how in e["fix"]:
            where = where_of(ref, schema, "") if ref else ""
            if ref.startswith("plugin:"):
                name = name_of(ref.split(":", 1)[1], schema)
            elif ref.startswith("astrbot:"):
                m = re.findall(r"「([^「」]+)」", where)
                name = m[-1] if m else ref.split(":", 1)[1]
            else:
                name = ""
            fx.append({"ref": ref, "name": name, "where": where, "how": how})
        out.append({"id": e["id"], "symptom": e["symptom"], "look": e["look"], "a": e["a"], "fix": fx})
    return out


def faq_markdown(schema=None, ids=README_FAQ):
    """README「常见问题」那张表（README 里原样放着这张：跟体检里那条常见问题同一份数据，tests/test_docs.py 对一字不差）。
    一行 =「症状 | 先看什么 | 改哪项」；改哪项：fishkit 的位置表出的那句话（本插件的写「插件卡片上的齿轮 →「在哪儿用」→「中文名」
    （先打开这一组的「显示高级项」）」、收在「还要调别的」里的写「插件卡片上的齿轮 →「还要调别的」选「想起来」→「中文名」」，
    AstrBot 的写「系统设置（左侧栏最底下）→ 常规 → 基础运行 →「时区」」这种两版 WebUI 上真有的点法）+「：怎么改」，
    不是配置的（跟它说一句、发哪条指令）只写怎么做。ids 给了就只放这几行（照表的顺序）；None = 整张"""
    lines = ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"]
    for e in faq_rows(schema):
        if ids is not None and e["id"] not in ids:
            continue
        fixes = "；".join(f"{x['where']}：{x['how']}" if x["where"] else x["how"] for x in e["fix"]) or "—"
        cells = [str(c).replace("|", "\\|").replace("\n", " ") for c in (e["symptom"], e["look"], fixes)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
