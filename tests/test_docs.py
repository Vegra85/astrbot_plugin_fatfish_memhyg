#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档和发版材料的单测（统一做法六、七、五.1；不用装 AstrBot，也不用 PyYAML）：python tests/test_docs.py [插件目录 默认上一层]

  A 版本号三处一致：metadata.yaml 的 version = main.py 的 VERSION = CHANGELOG 第一节（读文件，不 import main）；
    写法 vX.Y.Z；README 里不写本插件的版本号、不写「试用版」；体检单测的版本照 main.py 读（不写死）
  B metadata.yaml：必填项、category 是分类 ID（ai_context）、tags 3～6 个且第一个是「鱼力max」、short_desc 不超过 30 字、
    desc 第一句讲效果、写了一起装自动让路、不写「细节和配置见 README」、astrbot_version 不带 v、只支持 aiocqhttp、没声明 views / pages
  C README 第一屏四块：一句话（40 字以内）→ 效果对比（没装 / 装了）→ 3 步上手 → 常见问题；第一屏不写版本号、系列介绍；
    后面的章节顺序照模板；每个「## 」「### 」标题前一行是 <a id>
  D README 跟代码同一份：常见问题那张表 = core/checkup.py 的 faq_markdown()（4～8 行，第一行「装了没反应」、最后一行指向体检，
    面板多出来的那几行在表前写明）；「别的长期记忆插件」那张表 = core/yields.py 的 markdown()；配置表里每个配置项
    （中文名 + 键 + 默认值）都在、常用 / 高级照 AstrBot 的显示规则分；main.py 注册的指令都写了；注入段的例子 = core/recall.py 现在渲染出来的；
    代码里说「README 写明」「照 README「存档坏了」一节」的那几处 README 真写了；「测试」一节写的单测文件数对得上
  E 号码、链接、图：README 里 6 位以上的数字只在「反馈」一节（作者定的公开反馈群号），别的文档一个都没有；外链只有作者自己的 GitHub；
    效果示意图用 https://github.com/<作者>/<仓库>/raw/main/docs/… 完整地址、docs/ 里真有这张、PNG、不超过 300KB；没有相对路径的图
  F CHANGELOG 第一节：「## vX.Y.Z（YYYY-MM-DD）」、一句话 → 升级须知 → 各块、有「测试」；没有 5 位以上的数字。
    v0.2.0 那一节（这一轮大改的那一版；按节名找，不写死「第一节」，统一做法六.5）：升级须知（默认行为变了的、要你动手的放最前）→ 各块、
    「修了」写了差距编号；时区那条升级须知在。v0.2.1 那一节：升级须知写了盐改存本插件目录、编号变一次、按人的计数、fatfish_common 可以自己删
  G i18n：zh-CN / en-US / ja-JP / ru-RU 四个文件、合法 JSON、嵌套写法（没有点号键）；views / pages 两套面板标题都在、一样；
    zh-CN、ja-JP、ru-RU 只写面板标题；en-US 的 metadata 三项都在、是英文；config 只有默认露出来的几项 + 两个 show_advanced（高级项先不翻），
    每项都有 description 和 hint，键都在 _conf_schema.json 里
  H 发版材料：.gitattributes 的 tests/ .github/ docs/ export-ignore（老的 text=auto 还在）；.github/workflows/test.yml 在，
    旁边有主副本（astrbot_plugins/_fishkit/ci_test.yml）时逐字节一样；logo.png、LICENSE 还在
测试里的号码都是编的 5 位以内的数（这个文件里没有 6 位以上的数字）。
"""

import datetime as dt
import importlib
import json
import re
import sys
from pathlib import Path


class _HideAstrBot:
    """没造的 astrbot.* 一律当没装（机器上装了也藏起来：真 AstrBot 一导入就建 data/）"""

    def find_spec(self, name, path=None, target=None):
        if name == "astrbot" or name.startswith("astrbot."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


sys.meta_path.insert(0, _HideAstrBot())
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
sys.path.insert(0, str(ROOT))
CK = importlib.import_module("core.checkup")
Y = importlib.import_module("core.yields")
R = importlib.import_module("core.recall")
RES = []
AUTHOR_GH = "https://github.com/Vegra85"
REPO = "astrbot_plugin_fatfish_memhyg"
CMD = "/记忆"
CATS = {"utility", "ai_context", "entertainment", "game", "media", "productivity", "integration", "platform_adapter", "provider_adapter", "other"}
CJK = re.compile("[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]")
LONG = re.compile(r"(?<![\d.])\d{6,}(?![\d.])")
TYPE_DEFAULT = {"int": 0, "float": 0.0, "bool": False, "string": "", "text": "", "list": [], "file": [], "object": {}, "template_list": [], "dict": {}}


def check(cond, msg, why=""):
    RES.append((bool(cond), msg))
    print(("  [过]   " if cond else "  [没过] ") + msg + ("" if cond or not why else f"\n           {str(why)[:700]}"))
    return bool(cond)


def read(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8-sig") if p.is_file() else ""


def load_meta(text):
    """metadata.yaml 的简易读法（单测不装 PyYAML：只认「键: 值」和「  - 项」，跟契约检查没装 PyYAML 时一样）"""
    d, key = {}, None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", raw)
        if m:
            key, val = m.group(1), m.group(2)
            d[key] = val.strip("\"'") if val else []
            continue
        m = re.match(r"^\s+-\s*(.*?)\s*$", raw)
        if m and key and isinstance(d.get(key), list):
            d[key].append(m.group(1).strip("\"'"))
    return d


def fenced(md):
    """README 每一行在不在 ``` 代码块里（注入段的例子里有「## 记得的事…」这种行：那不是 README 的标题）"""
    out, inside = [], False
    for ln in md.splitlines():
        if ln.startswith("```"):
            out.append(True)
            inside = not inside
            continue
        out.append(inside)
    return out


def sections(md):
    """README →「## 标题」和那一节的字（到下一个「## 」为止，「### 」算在里面；代码块里的不算标题），按顺序"""
    out, cur, buf = [], None, []
    for ln, code in zip(md.splitlines(), fenced(md)):
        if ln.startswith("## ") and not code:
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = ln[3:].strip(), []
        elif cur is not None:
            buf.append(ln)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


def sec(secs, head):
    return next((body for h, body in secs if h.startswith(head)), "")


def table_rows(text, header):
    """text 里从 header 那一行开始的表：→ 数据行（不含表头、分隔行）"""
    lines = text.splitlines()
    try:
        i = lines.index(header)
    except ValueError:
        return []
    out = []
    for ln in lines[i + 2:]:
        if not ln.startswith("| "):
            break
        out.append(ln)
    return out


def same(a, b):
    """照 WebUI 的 !== 比：true 不等于 1，也不等于 "true" """
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return type(a) is type(b) and a == b


def leaves(items, path="", vis=True):
    """schema 里每一个配置项 → (「分组.键」, 新手默认看不看得到)：condition 只在同一层找、没写 default 按类型补（跟 AstrBot 一样）"""
    for k, v in items.items():
        cond = v.get("condition") or {}
        ok = vis and not v.get("invisible")
        for ck, cv in cond.items():
            node = items.get(ck) or {}
            dv = node.get("default", TYPE_DEFAULT.get(node.get("type")))
            ok = ok and same(dv, cv)
        if v.get("type") == "object":
            yield from leaves(v.get("items") or {}, f"{path}{k}.", ok)
        else:
            yield f"{path}{k}", ok, v


def shown(node):
    """配置表「默认」那一列的写法：开 / 关、空、选项写显示的字（labels）、数字（整数不带 .0）"""
    v = node.get("default", TYPE_DEFAULT.get(node.get("type")))
    if node.get("options") and node.get("labels") and v in node["options"]:
        return node["labels"][node["options"].index(v)]
    if isinstance(v, bool):
        return "开" if v else "关"
    if v in ("", [], {}):
        return "空"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


META_TXT = read("metadata.yaml")
META = load_meta(META_TXT)
README = read("README.md")
CHANGELOG = read("CHANGELOG.md")
MAIN = read("main.py")
SCHEMA = json.loads(read("_conf_schema.json") or "{}")
VER = str(META.get("version") or "")
SECS = sections(README)

# ═════════ A 版本号 ═════════
print("\n[A 版本号三处一致]")
mv = re.search(r"(?m)^VERSION\s*=\s*[\"']([^\"']+)[\"']", MAIN)
cl = re.search(r"(?m)^##\s+(v?\d+\.\d+\.\d+)\s*（(\d{4}-\d{2}-\d{2})）\s*$", CHANGELOG)
check(re.fullmatch(r"v\d+\.\d+\.\d+", VER), "metadata.yaml 的 version 写成 vX.Y.Z（鱼力max 统一写法）", VER)
check(mv and mv.group(1).lstrip("v") == VER.lstrip("v"), "main.py 的 VERSION = metadata.yaml 的 version（VERSION 不带 v：日志、体检、面板自己加）",
      (mv and mv.group(1), VER))
first_h2 = next((ln for ln in CHANGELOG.splitlines() if ln.startswith("## ")), "")
check(cl and first_h2.startswith(f"## {cl.group(1)}") and cl.group(1) == VER, "CHANGELOG 第一节是「## 这个版本（YYYY-MM-DD）」", first_h2)
check(VER and VER not in README and not re.search(rf"(?<![\d.]){re.escape(VER.lstrip('v'))}(?![\d.])", README) and "试用版" not in README,
      "README 里不写本插件的版本号、不写「试用版」（版本号只在 metadata / main.py / CHANGELOG 三处）")
tck = read("tests/test_checkup.py")
check("MAIN.VERSION" in tck and not re.search(r"[\"']version[\"']\s*:\s*[\"']v\d", tck),
      "体检单测里的版本照 main.py 的 VERSION 读，不写死（统一做法六.5）")

# ═════════ B metadata.yaml ═════════
print("\n[B metadata.yaml]")
check(META.get("name") == REPO and META.get("display_name") == "鱼力max · 记忆卫生" and META.get("author") == "Vegra85"
      and META.get("desc") and META.get("repo") == f"{AUTHOR_GH}/{REPO}", "必填项：name、display_name、desc、version、author、repo",
      {k: META.get(k) for k in ("name", "display_name", "author", "repo")})
cat = str(META.get("category") or "")
check(re.fullmatch(r"[a-z0-9][a-z0-9_]*", cat) and cat in CATS and cat == "ai_context",
      "category 是分类 ID：ai_context（改对话的插件；中文分类 4.30 的市场认不出）", cat)
tags = META.get("tags") or []
check(isinstance(tags, list) and 3 <= len(tags) <= 6 and tags[0] == "鱼力max" and {"长期记忆", "LivingMemory"} <= set(tags)
      and not ({"插件", "AI", "机器人", "记忆卫生"} & set(tags)), "tags 3～6 个：第一个「鱼力max」，有用户会搜的功能词（长期记忆、LivingMemory），没有空词", tags)
sd = str(META.get("short_desc") or "")
check(sd and len(sd) <= 30 and not re.search(r"\d+\.\d+", sd) and "大肥鱼" not in sd and "记" in sd,
      "short_desc：一句效果、30 字以内、不写版本和老名字", (sd, len(sd)))
desc = str(META.get("desc") or "")
first = desc.split("。")[0]
check("细节和配置见 README" not in desc and "记" in first and "LivingMemory" in first and "让路" in desc
      and "便宜的模型" in desc and not re.search(r"v?\d+\.\d+\.\d+", desc),
      "desc：第一句讲效果、第二句怎么用（选个便宜的模型）、写了一起装自动让路、不写「细节和配置见 README」、不写版本号", desc[:120])
check(META.get("astrbot_version") == ">=4.29,<5" and META.get("support_platforms") == ["aiocqhttp"]
      and "views" not in META and "pages" not in META and META.get("license") == "MIT" and META.get("social_link") == AUTHOR_GH,
      "astrbot_version「>=4.29,<5」（不带 v、不收紧）、只支持 aiocqhttp、没声明 views / pages、license / social_link 照旧",
      {k: META.get(k) for k in ("astrbot_version", "support_platforms", "license", "social_link")})

# ═════════ C README 第一屏、章节顺序 ═════════
print("\n[C README 第一屏、章节顺序]")
lines = README.splitlines()
body = [ln for ln in lines if ln.strip()]
check(lines and lines[0] == "# 鱼力max · 记忆卫生", "第一行是标题「# 鱼力max · 记忆卫生」", lines[:1])
one = body[1] if len(body) > 1 else ""
inner = one.strip("*").strip()
check(one.startswith("**") and one.endswith("**") and 0 < len(inner) <= 40 and "记" in inner,
      "标题下面一句话（加粗、40 字以内、讲效果）", (inner, len(inner)))
rows = []
for b in body[4:]:
    if not b.startswith("| "):
        break
    rows.append(b)
check(len(body) > 4 and body[2] == "| 没装 | 装了 |" and body[3] == "|---|---|" and 2 <= len(rows) <= 3 and all(r.count(" | ") == 1 for r in rows),
      "接着是「没装 / 装了」的效果对比（2～3 行，每行两格）", body[2:8])
heads = [h for h, _ in SECS]
want = ["3 步上手", "常见问题", "它具体做什么", "花多少钱", "和别的插件一起装", "配置", "指令", "面板", "隐私", "已知限制", "测试",
        "鱼力max 系列", "反馈"]
check(len(heads) == len(want) and all(h.startswith(w) for h, w in zip(heads, want)),
      "章节顺序照模板：3 步上手 → 常见问题 → 它具体做什么 → 花多少钱 → 和别的插件一起装 → 配置 → 指令 → 面板 → 隐私 → 已知限制 → 测试 → 系列 → 反馈"
      "（没有给别的插件用的接口，那一节不写）", heads)
first_screen = README.split("\n## 它具体做什么", 1)[0]
check(not re.search(r"\bv?\d+\.\d+\.\d+\b", first_screen) and "试用版" not in first_screen and "系列" not in first_screen
      and "集齐" not in first_screen, "第一屏（到「常见问题」为止）不写版本号、「试用版」、系列介绍")
steps = sec(SECS, "3 步上手")
pid = SCHEMA["extract"]["items"]["provider_id"]["description"]
check(all(s in steps for s in ("1. **装**", "2. **填**", "3. **体检**", f"{CMD} 体检", f"{CMD} 我的", "显示高级项", "显示全部分组", "显示这一组的高级项",
                                f"「{pid}」", "记住"))
      and SCHEMA["show_advanced"]["description"] == "显示全部分组" and SCHEMA["extract"]["items"]["show_advanced"]["description"] == "显示这一组的高级项",
      "3 步上手：装 → 选「用哪个模型提炼」→ 发 /记忆 体检；当场看效果（私聊说「记住…」再看 /记忆 我的）；「显示高级项」说清是哪两个开关", steps[:200])
no_anchor = []
for i, (ln, code) in enumerate(zip(lines, fenced(README))):
    if (ln.startswith("## ") or ln.startswith("### ")) and not code:
        prev = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip()), "")
        if not re.fullmatch(r'<a id="[a-z0-9-]+"></a>', prev):
            no_anchor.append(ln)
check(not no_anchor, "每个「## 」「### 」标题前一行是 <a id=\"…\"></a>（市场页的标题没有锚点）", no_anchor)
ids = re.findall(r'<a id="([a-z0-9-]+)"></a>', README)
check(len(ids) == len(set(ids)), "锚点不重名", sorted({x for x in ids if ids.count(x) > 1}))

# ═════════ D README 跟代码同一份 ═════════
print("\n[D README 跟代码同一份]")
faq = sec(SECS, "常见问题")
fm = CK.faq_markdown(SCHEMA)
check(fm in faq, "「常见问题」那张表 = core/checkup.py 的 faq_markdown()（面板「哪里不对」、体检的「改：」同一份）", fm[:200])
frows = table_rows(faq, "| 症状 | 先看什么 | 改哪项 |")
syms = [r.split(" | ")[0].lstrip("| ").strip() for r in frows]
all_syms = [e["symptom"] for e in CK.FAQ]
check(4 <= len(frows) <= 8 and syms and syms[0].startswith("装了没反应") and "体检" in frows[-1] and all(s in all_syms for s in syms),
      "README 的表 4～8 行、每个症状都在「哪里不对」的数据里；第一行「装了没反应」、最后一行指向体检", syms)
extra = [e["symptom"] for e in CK.FAQ if e["id"] not in CK.README_FAQ]
check(faq.lstrip().startswith(f"先发「{CMD} 体检」") and all(s in faq for s in extra) and set(CK.README_FAQ) <= {e["id"] for e in CK.FAQ},
      "表前一句叫先发体检；面板「哪里不对」多出来的那几行在表前写明", extra)
co = sec(SECS, "和别的插件一起装")
check(Y.markdown() in co and all(e["name"] in co for e in Y.TABLE) and "LivingMemory" in co,
      "「别的长期记忆插件」那张表 = core/yields.py 的 markdown()（体检、日志、面板说的是同一份）；LivingMemory 那一行也在", Y.markdown()[:200])
conf = sec(SECS, "配置")
common_txt = conf.split("### 高级", 1)[0]
adv_txt = conf.split("### 高级", 1)[1] if "### 高级" in conf else ""
allv = list(leaves(SCHEMA))
common = [p for p, ok, _n in allv if ok]
adv = [(p, n) for p, ok, n in allv if not ok]
check(len([p for p in common if not p.endswith("show_advanced")]) == 6 and {"show_advanced", "extract.show_advanced"} <= set(common),
      "照 AstrBot 的显示规则：新手默认看得到 6 项 + 两个「显示高级项」开关", common)


def gname(path):
    g = path.split(".", 1)[0]
    return str(SCHEMA[g].get("description") or g).split("（", 1)[0].strip()


bad_c = [p for p, ok, n in allv if ok and f"| {n['description']}（`{p}`） | {shown(n)} |" not in common_txt]
bad_a = [p for p, n in adv if f"| {gname(p)} | {n['description']}（`{p}`） | {shown(n)} |" not in adv_txt]
check(not bad_c and not bad_a, "配置表：每一项「中文名（`分组.键`）| 默认」都在，中文名跟 schema 一字不差，常用 / 高级分得对", (bad_c, bad_a))
n_rows = len([ln for ln in conf.splitlines() if re.match(r"^\|.*（`[a-z_.0-9]+`）", ln)])
check(n_rows == len(allv), "配置表不多不少：schema 有几项就几行", (n_rows, len(allv)))
cmds = re.findall(r'@memory_cmd\.command\("([^"]+)"\)', MAIN)
csec = sec(SECS, "指令")
check(set(cmds) == {"我的", "删", "全删", "看", "体检"} and all(f"`{CMD} {c}" in csec for c in cmds) and f"`{CMD} 删 L<编号>`" in csec
      and "lm_id(n)" in MAIN, "main.py 注册的指令（我的、删、全删、看、体检；删 L<编号> 走 LivingMemory）README 都写了", cmds)
# 注入段的例子：照现在的模板重新渲染一遍，跟 README 里那段一字不差（模板改了 README 也得跟着改）
TZ8 = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 11, 20, 14, 0, tzinfo=TZ8).timestamp()
DAY = 86400
AMU, XC = "10001", "10002"


def sfact(t, **kw):
    base = {"id": "d" + str(len(t)), "text": t, "uid": AMU, "who": "阿木", "scope": "napcat:GroupMessage:7001", "ts": NOW - 3 * DAY,
            "said": NOW - 3 * DAY, "status": "active", "kind": "fact", "imp": 3, "lvl": 3, "g": 1.0, "lr": NOW - 3 * DAY}
    base.update(kw)
    return base


want_inj = R.render([(sfact("阿木 11-22 要考高数", date="2026-11-22"), "clear", 2, True),
                     (sfact("阿木 喜欢橘猫", said=NOW - 8 * DAY), "fuzzy", 2, True),
                     (sfact("阿木 养了一只柯基", uid=XC, who="小橙", about=AMU), "clear", 2, True)],
                    [{"uid": AMU, "who": "阿木", "kind": "叫", "what": "木头"}], [], NOW,
                    card=[sfact("阿木 让大家叫他小鱼", key="阿木.称呼", lvl=0)])
how = sec(SECS, "它具体做什么")
blocks = re.findall(r"```\n(.*?)\n```", how, re.S)
got_inj = next((b for b in blocks if b.startswith(R.TITLE)), "")
check(got_inj and got_inj == want_inj and all(h in got_inj for h in (R.CARD_HEAD, R.HEAD, R.TABOO_HEAD, R.QUOTE_NOTE)),
      "「它具体做什么」里注入段的例子 = core/recall.py 现在渲染出来的（段头、小节头、标记一字不差）", (got_inj[:200], want_inj[:200]))
check(R.CHECK_HEAD.lstrip("# ") in how and "名片 / 昵称像「阿珍」，但 QQ 号不是阿珍本人" in how, "「系统核对」那一节也写了")
ck_src = read("core/checkup.py")
check(("README「存档坏了」" not in ck_src) or re.search(r"(?m)^### [^\n]*存档坏了", README),
      "体检里说「照 README「存档坏了」一节手动恢复」：README 真有这一节（手动恢复备份的步骤）")
restore = README.split("存档坏了", 1)[1].split("\n<a id=", 1)[0] if "存档坏了" in README else ""
check(all(s in restore for s in ("backups/", "memory.bak-", "memory.broken.", "停用", "memory.json")),
      "「存档坏了」一节写了：坏档怎么自动处理、备份在哪、停用 → 换文件 → 启用", restore[:200])
lm_src = read("modules/lm_mod.py") + read("modules/memory_mod.py")
check("README 写明" in lm_src and "改它的数据" in README and "它自己存的消息" in README,
      "代码里说「README 写明」的两处（归档 LivingMemory 的私聊记忆是在改它的数据、它自己存的消息撤回了管不到）README 真写了")
tests_n = len(list((ROOT / "tests").glob("test_*.py")))
m_rd = re.search(r"单测 `tests/test_\*\.py`（(\d+) 个文件", README)
m_cl = re.search(r"单测 (\d+) 个文件", CHANGELOG.split("\n## ", 2)[1] if CHANGELOG.count("\n## ") >= 1 else "")
check(m_rd and int(m_rd.group(1)) == tests_n and m_cl and int(m_cl.group(1)) == tests_n,
      f"README「测试」、CHANGELOG 第一节写的单测文件数 = tests/test_*.py 的个数（{tests_n}）", (m_rd and m_rd.group(1), m_cl and m_cl.group(1)))

# ═════════ E 号码、链接、图 ═════════
print("\n[E 号码、链接、图]")
outside = [(h, m.group(0)[:2] + "…") for h, b in SECS if "反馈" not in h for m in LONG.finditer(b)]
outside += [("开头", m.group(0)[:2] + "…") for m in LONG.finditer(README.split("\n## ", 1)[0])]
check(not outside, "README 里 6 位以上的数字只在「反馈」一节（作者定的公开反馈群号；别处一个都没有）", outside)
docs = {"metadata.yaml": META_TXT, "CHANGELOG.md": CHANGELOG, ".gitattributes": read(".gitattributes"), "tests/test_docs.py": read("tests/test_docs.py")}
for p in sorted((ROOT / ".astrbot-plugin" / "i18n").glob("*.json")):
    docs[f".astrbot-plugin/i18n/{p.name}"] = p.read_text(encoding="utf-8-sig")
check(not [f for f, t in docs.items() if LONG.search(t)], "metadata、CHANGELOG、i18n、.gitattributes、这个文件里都没有 6 位以上的数字",
      [f for f, t in docs.items() if LONG.search(t)])
urls = re.findall(r"https?://[^\s)>\]」，。；]+", README + CHANGELOG + META_TXT)
check(urls and all(u.startswith(AUTHOR_GH + "/") or u == AUTHOR_GH for u in urls), "外链只有作者自己的 GitHub",
      [u for u in urls if not u.startswith(AUTHOR_GH)][:5])
imgs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", README)
pre = f"{AUTHOR_GH}/{REPO}/raw/main/docs/"
bad_img = []
for u in imgs:
    f = ROOT / "docs" / u[len(pre):] if u.startswith(pre) else None
    if f is None or not f.is_file() or f.stat().st_size > 300 * 1024 or f.read_bytes()[:4] != b"\x89PNG":
        bad_img.append(u)
check(imgs and not bad_img, "效果示意图：https://github.com/<作者>/<仓库>/raw/main/docs/… 完整地址（WebUI 读本地 README，相对路径显示不出来）、"
      "docs/ 里真有、PNG、不超过 300KB", bad_img or imgs)
check(not re.search(r"!\[[^\]]*\]\((?!https?://)", README), "没有相对路径的图")

# ═════════ F CHANGELOG ═════════
print("\n[F CHANGELOG 第一节]")
parts = re.split(r"(?m)^## ", CHANGELOG)
top = parts[1] if len(parts) > 1 else ""
i_one, i_up = top.find("一句话："), top.find("**升级须知**")
i_first = top.find("- **")
check(0 < i_one < i_up < i_first and "- **测试**" in top, "第一节：一句话 → **升级须知** → 各块（有「测试」）", (i_one, i_up, i_first))


def section(ver):
    """CHANGELOG 里「## <ver>（日期）」那一节（按节名找，不写死第几节：以后再加小版本也照旧对得上）"""
    return next((p for p in parts[1:] if p.startswith(f"{ver}（")), "")


big = section("v0.2.0")   # 这一轮大改的那一版（统一做法七.2 的格式）
check(big, "有 v0.2.0 那一节")
i_def, i_do = big.find("**默认行为变了的**"), big.find("**要你动手的**")
blocks_at = [big.find(s) for s in ("**新手**", "**体检**", "**面板**", "**隐私**", "**花费**", "**AstrBot 4.30**", "**修了**", "**测试**")]
check(0 < i_def < i_do < min(blocks_at) and all(x > 0 for x in blocks_at),
      "v0.2.0 各块都在：默认行为变了的、要你动手的（放最前）→ 新手、体检、面板、隐私、花费、AstrBot 4.30、修了、测试", (i_def, i_do, blocks_at))
tz_note = big[i_def:i_do] if 0 < i_def < i_do else ""
tz_name = SCHEMA["extract"]["items"]["tz"]["description"]
check(f"「{tz_name}」" in tz_note and "跟 AstrBot" in tz_note and "UTC+8" in tz_note,
      "v0.2.0 升级须知最前面写了时区：AstrBot 时区不是北京时间、又没动过老的那一项的，「明天」改按 AstrBot 的时区算（想要老样子填 UTC+8）", tz_note[:200])
gap = set(re.findall(r"memhyg-(?:\d{2}|C\d)", big))
check(len(gap) >= 25 and {"memhyg-01", "memhyg-05", "memhyg-18", "memhyg-20", "memhyg-C2", "memhyg-C4"} <= gap,
      "v0.2.0「修了」带差距编号（memhyg-NN / memhyg-CN）", sorted(gap))
check("没做" in big and "memhyg-21" in big and "memhyg-C7" in big, "v0.2.0 暂缓 / 复核砍掉的写明了（memhyg-21、C5、C6 的另一半、C7…）")
s021 = section("v0.2.1")
up021 = s021[s021.find("**升级须知**"):s021.find("- **")] if "**升级须知**" in s021 else ""
check(up021 and all(k in up021 for k in ("本插件自己的数据目录", "插件市场", "群#", "人#", "fatfish_common", "可以自己删", "加急", "认反应")),
      "v0.2.1 升级须知：盐改存本插件自己的数据目录（插件市场规则）、「群# / 人#」编号变一次、按人的计数（加急、认反应）重新算、"
      "fatfish_common 可以自己删", up021[:300])
check(not re.search(r"\d{5,}", CHANGELOG), "CHANGELOG 里没有 5 位以上的数字（不贴号码）")

# ═════════ G i18n ═════════
print("\n[G i18n]")
idir = ROOT / ".astrbot-plugin" / "i18n"
loc = {}
for name in ("zh-CN", "en-US", "ja-JP", "ru-RU"):
    try:
        loc[name] = json.loads((idir / f"{name}.json").read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        loc[name] = e
check(all(isinstance(v, dict) for v in loc.values()), "zh-CN / en-US / ja-JP / ru-RU 四个文件都在、都是合法 JSON 对象",
      {k: repr(v)[:60] for k, v in loc.items() if not isinstance(v, dict)})


def dotted(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if "." in str(k):
                yield path + str(k)
            yield from dotted(v, f"{path}{k}.")


check(not [k for v in loc.values() if isinstance(v, dict) for k in dotted(v)], "嵌套写法：没有带点号的键（AstrBot 只认嵌套）")


def title(d, pre):
    return ((d.get(pre) or {}).get("panel") or {}).get("title") if isinstance(d, dict) else None


check(all(title(d, "views") and title(d, "views") == title(d, "pages") for d in loc.values()),
      "面板标题：views.panel.title 和 pages.panel.title 都写了、一样（4.29.4 的插件卡片读 pages.，4.30 先读 views.）",
      {k: (title(d, "views"), title(d, "pages")) for k, d in loc.items()})
zh, en = loc.get("zh-CN"), loc.get("en-US")
check(isinstance(zh, dict) and set(zh) == {"views", "pages"} and "记忆卫生" in str(title(zh, "views")),
      "zh-CN 只写面板标题（配置的中文以 _conf_schema.json 为准，不重复写）", zh)
check(all(isinstance(loc.get(k), dict) and set(loc[k]) == {"views", "pages"} and not CJK.search(str(title(loc[k], "views")))
          for k in ("ja-JP", "ru-RU")),
      "ja-JP / ru-RU 只写面板标题（英文；不然 4.29.4 的日语、俄语界面里显示成「panel」）")
em = ((en or {}).get("metadata") or {}) if isinstance(en, dict) else {}
check(str(em.get("display_name") or "").startswith("FatFish") and em.get("short_desc") and em.get("desc") and "LivingMemory" in str(em.get("desc"))
      and not CJK.search(str(em.get("display_name")) + str(em.get("short_desc")) + str(em.get("desc"))),
      "en-US 的 metadata：display_name「FatFish · …」、short_desc、desc 都在，是英文", em)
ec = ((en or {}).get("config") or {}) if isinstance(en, dict) else {}
flat = []
for g, v in ec.items():
    if isinstance(v, dict) and SCHEMA.get(g, {}).get("type") == "object":
        flat += [f"{g}.{k}" for k in v if k not in ("description", "hint")]
    else:
        flat.append(g)
leaf_ok = all(isinstance(x, dict) and x.get("description") and x.get("hint")
              for g, v in ec.items() for x in ([v] if g == "show_advanced" else [v.get(k) for k in v if k not in ("description", "hint")]))
check(set(flat) == set(common) and leaf_ok and all(isinstance(ec.get(g), dict) and ec[g].get("description") for g in ("main", "extract")),
      "en-US 的 config 正好是默认露出来的几项 + 两个 show_advanced（高级项先不翻），每项都有 description 和 hint", sorted(flat))

# ═════════ H 发版材料 ═════════
print("\n[H .gitattributes、CI]")
ga = read(".gitattributes")
check(all(re.search(rf"(?m)^{re.escape(x)}\s+export-ignore\s*$", ga) for x in ("tests/", ".github/", "docs/"))
      and re.search(r"(?m)^\*\s+text=auto\s*$", ga), "市场下载包不带 tests/、.github/、docs/（export-ignore）；老的 text=auto 还在", ga)
wf = ROOT / ".github" / "workflows" / "test.yml"
wft = wf.read_text(encoding="utf-8") if wf.is_file() else ""
check(wft and all(s in wft for s in ("name: test", "contract:", "unit:", "e2e:", "tests/test_*.py", "tests/e2e*.py")),
      ".github/workflows/test.yml 在：契约检查、单测、e2e 三个任务都有", wf)
master = ROOT.parent / "_fishkit" / "ci_test.yml"
if master.is_file():
    check(wf.is_file() and wf.read_bytes() == master.read_bytes(), "跟主副本 _fishkit/ci_test.yml 逐字节一样（9 个插件一字不改）")
else:
    print("  [没测] 旁边没有主副本 _fishkit/ci_test.yml（插件自己的仓库里）：不比逐字节")
check((ROOT / "logo.png").is_file() and (ROOT / "LICENSE").is_file(), "logo.png、LICENSE 还在")

ok = sum(1 for c, _ in RES if c)
bad = [m for c, m in RES if not c]
print("\n" + "=" * 60 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
print("=" * 60)
sys.exit(1 if bad else 0)
