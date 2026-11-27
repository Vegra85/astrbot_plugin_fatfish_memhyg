#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""写入卫生的金标准（memhyg-18②，第 5 批）：python tests/test_gold.py [插件目录 默认上一层]

1 拦不拦：tests/gold_hygiene.json 里标注过的句子（转述 / 推断 / 本人自述 / 玩笑 / 虚构假设 / 像指令），每句当成一行聊天 + 模型写的一条，
  走一遍真的提炼收结果（extract.apply）；算拦截的精确率、召回率、拦对了原因的比例、每一类的召回率和放行率，
  跟 tests/gold_baseline.json 的门槛比 —— 规则改坏了（变差了）就没过
2 相对日期：存下来的正文对不对  3 号码、证件、令牌：该洗的洗掉、校验不过的长数字（订单号）一个字不动
4 回退检查：关掉转述表 / 「X 说」那一条 / 玩笑表 / 出处分句复核 / 身份证校验，同一套句子就过不了门槛（证明这套测得出毛病）
5 任务里点名的样例逐条断言（转述、出处分句、玩笑和假设、证件和令牌）；不给名字表时 inferred() 跟以前一样
6 LivingMemory 卫生层：先去密钥、拿掉转述的判断  7 对不上原话：只计数不拦（test_memhyg §4、§9 那种故意对不上的照样记下）
证件号、银行卡、令牌在这里运行时用短片段拼出来、校验位现算（文件里不放 6 位以上的连续数字）；名字、号码全是编的。"""

import datetime as dt
import importlib
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
spec = importlib.util.spec_from_file_location("memhyg_core", d / "core" / "__init__.py", submodule_search_locations=[str(d / "core")])
pkg = importlib.util.module_from_spec(spec)
sys.modules["memhyg_core"] = pkg
spec.loader.exec_module(pkg)
D = importlib.import_module("memhyg_core.dates")
T = importlib.import_module("memhyg_core.text")
H = importlib.import_module("memhyg_core.hygiene")
F = importlib.import_module("memhyg_core.forget")
S = importlib.import_module("memhyg_core.store")
E = importlib.import_module("memhyg_core.extract")
L = importlib.import_module("memhyg_core.lmlayer")
RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


GOLD = json.loads((d / "tests" / "gold_hygiene.json").read_text(encoding="utf-8"))
BASE = json.loads((d / "tests" / "gold_baseline.json").read_text(encoding="utf-8"))
PEOPLE = GOLD["people"]
NAMES = list(PEOPLE)
NOW = dt.datetime.strptime(GOLD["now"], "%Y-%m-%d %H:%M").replace(tzinfo=D.tz(8)).timestamp()
SCOPE = "napcat:GroupMessage:7001"
TMP = Path(tempfile.mkdtemp(prefix="memhyg-gold-"))
NEVER = re.compile(r"(?!x)x")


# ───────── 运行时拼出来的号码（校验位现算，跟被测的代码分开写一遍）─────────
def id18_check(body17):
    w = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    r = (12 - sum(int(c) * k for c, k in zip(body17, w)) % 11) % 11
    return "X" if r == 10 else str(r)


def luhn_digit(payload):
    total = 0
    for i, ch in enumerate(reversed(payload)):
        v = int(ch)
        if i % 2 == 0:
            v = v * 2 - 9 if v > 4 else v * 2
        total += v
    return str((10 - total % 10) % 10)


def luhn_pass(num):
    return luhn_digit(num[:-1]) == num[-1]


REGION, BIRTH = "11" + "01" + "05", f"{1990}{3:02d}{7:02d}"
_body = REGION + BIRTH + "12" + "3"
ID18 = _body + id18_check(_body)
ID18X = next(REGION + BIRTH + str(q) + "X" for q in range(100, 1000) if id18_check(REGION + BIRTH + str(q)) == "X")
_good = id18_check(_body)
ID18BAD = _body + ("0" if _good == "X" else str((int(_good) + 1) % 10))
ID15 = "32" + "01" + "02" + "85" + "06" + "15" + "12" + "1"
ID15BAD = next(x for x in ("32" + "01" + "02" + "85" + "13" + "15" + "12" + str(k) for k in range(10)) if not luhn_pass(x))   # 13 月；也过不了 Luhn
_card = "6222" + "0212" + "3456" + "789"
CARD16 = _card + luhn_digit(_card)
ORDER16 = _card + str((int(luhn_digit(_card)) + 3) % 10)
_c19 = "6217" + "0012" + "3456" + "7890" + "12"
_c19 += luhn_digit(_c19)
CARD19S = " ".join(_c19[i:i + 4] for i in range(0, 19, 4))
ORDER18 = "2847" + "1936" + "5028" + "4719" + "36"
_ts = "1764" + "2016" + "0000"
TS13 = _ts + luhn_digit(_ts)   # 毫秒时间戳那样的 13 位，过得了 Luhn
QQ = PEOPLE["阿木"]
PHONE = "138" + "1234" + "5678"
JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiJ4In0" + "." + "c2lnbmF0dXJl" + "X0k"
BEARER = "abcdEFGH" + "ijklMNOP" + "1234"
PW = "pa55" + "word"
AKIA = "AKIA" + "IOSFODNN" + "7EXAMPLE"
XOXB = "xoxb-" + "12345" + "-" + "67890" + "-" + "abcdefghij" + "KLMNOP"
TG = "1234" + "5678" + "9" + ":" + "AAH" + "abcdefghij" + "KLMNOPQRST" + "uvwxyz" + "0123" + "45"
GH = "github_pat_" + "11ABCDEFG" + "0abcdefghijklmn"
CODE = "48" + "2913"
SK = "sk-" + "abcdefghijklmnop" + "qrst"
FILL = {"ID18": ID18, "ID18X": ID18X, "ID18BAD": ID18BAD, "ID15": ID15, "ID15BAD": ID15BAD, "CARD16": CARD16, "CARD19S": CARD19S,
        "ORDER16": ORDER16, "ORDER18": ORDER18, "TS13": TS13, "QQ": QQ, "PHONE": PHONE, "JWT": JWT, "BEARER": BEARER, "PW": PW, "AKIA": AKIA,
        "XOXB": XOXB, "TG": TG, "GH": GH, "CODE": CODE, "SK": SK}


def fill(s):
    return re.sub(r"\{([A-Z0-9]+)\}", lambda m: FILL[m.group(1)], str(s))


_n = [0]


def run(case, names=None):
    """一句走一遍 extract.apply：说话人说了 src 那一行，模型写了 text 那一条 → (拦下的原因 / ""（记下了）, 报告)"""
    _n[0] += 1
    who = case.get("who") or "老王"
    lines = [{"mid": str(900 + _n[0] % 90), "uid": PEOPLE.get(who, "10009"), "name": who, "role": "user",
              "text": fill(case.get("src", case["text"])), "ts": NOW - 60}]
    st = S.Store(TMP / f"g{_n[0]}.json", clock=lambda: NOW)
    rep = E.apply(st, F.Curve(), SCOPE, lines, [{"text": fill(case["text"]), "src": [1]}], {}, NOW, 8,
                  names=NAMES if names is None else names)
    if rep["added"]:
        return "", rep
    return next(iter(rep["blocked"]), "?"), rep


def score(cases):
    got = [(c, run(c)[0]) for c in cases]
    pos = [(c, g) for c, g in got if c["want"]]
    neg = [(c, g) for c, g in got if not c["want"]]
    tp = sum(1 for _, g in pos if g)
    fp = sum(1 for _, g in neg if g)
    m = {
        "precision": tp / (tp + fp) if tp + fp else 1.0,
        "recall": tp / len(pos) if pos else 1.0,
        "reason": sum(1 for c, g in pos if g == c["want"]) / tp if tp else 1.0,
        "keep": (len(neg) - fp) / len(neg) if neg else 1.0,
        "per_cat": {},
    }
    for cat in sorted({c["cat"] for c in cases}):
        p = [(c, g) for c, g in pos if c["cat"] == cat]
        n = [(c, g) for c, g in neg if c["cat"] == cat]
        m["per_cat"][cat] = {"recall": sum(1 for _, g in p if g) / len(p) if p else 1.0,
                             "keep": sum(1 for _, g in n if not g) / len(n) if n else 1.0}
    return m, got


def below(m, base):
    """跟门槛比：哪几项比门槛低 → [说明]"""
    out = [f"{k} {m[k]:.3f} < {base[k]}" for k in ("precision", "recall", "reason", "keep") if m[k] + 1e-9 < base[k]]
    for cat, lim in base.get("per_cat", {}).items():
        for k, v in lim.items():
            have = m["per_cat"].get(cat, {}).get(k, 0.0)
            if have + 1e-9 < v:
                out.append(f"{cat}.{k} {have:.3f} < {v}")
    return out


def wash_one(w):
    s = fill(w["text"])
    known = {u: n for n, u in PEOPLE.items()}
    out, _ = T.scrub_qq(T.redact_ex(s)[0], known)
    if w.get("same"):
        return out == s, out
    ok = all(fill(x) not in out for x in w.get("gone", ())) and all(fill(x) in out for x in w.get("has", ()))
    return ok, out


def wash_rate():
    rs = [wash_one(w) for w in GOLD["wash"]]
    return sum(1 for ok, _ in rs if ok) / len(rs), rs


# ═════════ 0 数据本身 ═════════
print("[0 金标准的数据]")
cases = GOLD["cases"]
cats = {c["cat"] for c in cases}
total = len(cases) + len(GOLD["dates"]) + len(GOLD["wash"])
check(len(cases) >= 90 and total >= 100 and {"转述", "推断", "本人自述", "玩笑", "虚构 / 假设", "像指令"} <= cats,
      f"标注的句子 {total} 句（拦不拦 {len(cases)}、日期 {len(GOLD['dates'])}、号码证件 {len(GOLD['wash'])}），九类都有", sorted(cats))
check(all(c["want"] in ("", "hearsay", "inferred", "joke", "directive") for c in cases), "每句都标了该怎样（空 = 照样记）")
raw_files = (d / "tests" / "gold_hygiene.json").read_text(encoding="utf-8") + (d / "tests" / "gold_baseline.json").read_text(encoding="utf-8")
check(not re.search(r"\d{6,}", raw_files), "金标准文件里没有 6 位以上的连续数字（证件号、银行卡只写占位符）")
check(id18_check(ID18[:17]) == ID18[-1] and ID18X.endswith("X") and ID18BAD[-1] != ID18[-1] and luhn_pass(CARD16) and luhn_pass(_c19)
      and not luhn_pass(ORDER16) and len(CARD19S.replace(" ", "")) == 19 and len(TG.split(":")[1]) == 35,
      "（准备）号码现拼对了：身份证校验位、末位 X 的、错一位的；Luhn 对的卡号、错的订单号")

# ═════════ 1 拦不拦：精确率、召回率 ═════════
print("\n[1 拦不拦：每句走一遍 extract.apply，跟门槛比]")
M, got = score(cases)
for c, g in got:
    if (g != "") != bool(c["want"]) or (g and g != c["want"]):
        tag = "已知" if c.get("known") else "新"
        print(f"    · {tag}：{c['cat']} 该{c['want'] or '记'}，实际{g or '记下了'} ——「{c.get('src', c['text'])}」→「{c['text']}」"
              + (f"（{c['known']}）" if c.get("known") else ""))
print("    指标：" + json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in M.items() if k != "per_cat"}, ensure_ascii=False))
print("    每一类：" + json.dumps({k: {a: round(b, 4) for a, b in v.items()} for k, v in M["per_cat"].items()}, ensure_ascii=False))
bad = below(M, BASE["block"])
check(not bad, f"拦截精确率 {M['precision']:.3f}、召回率 {M['recall']:.3f}、拦对原因 {M['reason']:.3f}、放行率 {M['keep']:.3f}，每一类都不低于门槛", bad)
unknown = [(c["text"], g) for c, g in got if ((g != "") != bool(c["want"]) or (g and g != c["want"])) and not c.get("known")]
check(not unknown, "错的只有标了 known 的那几句（规则改了、新错出来的会列在这儿）", unknown)

# ═════════ 2 相对日期 ═════════
print("\n[2 相对日期：存下来的正文]")
dok = []
for c in GOLD["dates"]:
    g, rep = run(dict(c, cat="日期", want=""))
    text = rep["added"][0]["text"] if rep["added"] else f"（没记：{g}）"
    dok.append((text == c["want"], c["text"], text))
rate_d = sum(1 for ok, _, _ in dok if ok) / len(dok)
check(rate_d + 1e-9 >= BASE["dates"], f"相对日期 {len(dok)} 句，对了 {rate_d:.3f}（门槛 {BASE['dates']}）", [x for x in dok if not x[0]])

# ═════════ 3 号码、证件、令牌 ═════════
print("\n[3 号码、证件、令牌：该洗的洗掉，校验不过的不动]")
rate_w, wr = wash_rate()
check(rate_w + 1e-9 >= BASE["wash"], f"号码证件 {len(wr)} 句，对了 {rate_w:.3f}（门槛 {BASE['wash']}）",
      [(w["text"], out) for w, (ok, out) in zip(GOLD["wash"], wr) if not ok])

# ═════════ 4 回退检查 ═════════
print("\n[4 回退检查：关掉一道，同一套句子就过不了门槛]")


def with_patch(mod, **kw):
    old = {k: getattr(mod, k) for k in kw}
    for k, v in kw.items():
        setattr(mod, k, v)
    try:
        return score(cases)[0]
    finally:
        for k, v in old.items():
            setattr(mod, k, v)


m1 = with_patch(H, _HEARSAY=NEVER)
check(below(m1, BASE["block"]) and m1["per_cat"]["转述"]["recall"] < BASE["block"]["per_cat"]["转述"]["recall"] and m1["reason"] < BASE["block"]["reason"],
      f"关掉转述表：「阿木说大家都说他很小气」这种漏了（转述召回 {m1['per_cat']['转述']['recall']:.3f}），别的拦下来也记成「推断」"
      f"（拦对原因 {m1['reason']:.3f}），过不了门槛", below(m1, BASE["block"]))
m2 = with_patch(H, _someone_else=lambda *a, **k: False)
check(below(m2, BASE["block"]), f"「X 说…」不看 X 是不是本人（「小橙说阿木很小气」当成本人说的）：过不了门槛（转述召回 {m2['per_cat']['转述']['recall']:.3f}）",
      below(m2, BASE["block"]))
m3 = with_patch(H, _JOKE=NEVER, _FICTION=NEVER, _HYPO=NEVER, _FRAME=NEVER, _COND=NEVER)
check(below(m3, BASE["block"]) and m3["per_cat"]["玩笑"]["recall"] < 0.5 and m3["per_cat"]["虚构 / 假设"]["recall"] < 0.5,
      f"关掉玩笑表：玩笑召回 {m3['per_cat']['玩笑']['recall']:.3f}、虚构 / 假设召回 {m3['per_cat']['虚构 / 假设']['recall']:.3f}，过不了门槛",
      below(m3, BASE["block"]))
m4 = with_patch(H, _clause_kinds=lambda *a, **k: [])
b4 = below(m4, BASE["block"])
check(b4 and m4["precision"] < BASE["block"]["precision"] and m4["recall"] < BASE["block"]["recall"],
      f"不看出处分句（只看模型写的那句）：自述被误伤、改写过的判断漏掉 —— 精确率 {m4['precision']:.3f}、召回率 {m4['recall']:.3f}，过不了门槛", b4)
old18 = T._ID18
T._ID18 = NEVER
try:
    r5 = wash_rate()[0]
finally:
    T._ID18 = old18
check(r5 < BASE["wash"], f"不洗 18 位身份证：号码证件那组只对 {r5:.3f}，过不了门槛")
oldl = T.luhn_ok
T.luhn_ok = lambda digits: True
try:
    r6 = wash_rate()[0]
finally:
    T.luhn_ok = oldl
check(r6 < BASE["wash"], f"银行卡不过 Luhn 就洗：订单号被误伤，号码证件那组只对 {r6:.3f}，过不了门槛")

# ═════════ 5 点名的样例 ═════════
print("\n[5 点名的样例：转述、出处分句、玩笑和假设、证件]")
for s in ("群友都说阿木很小气", "听说阿木脾气很差", "他们说老王人品不行", "小橙说阿木很小气"):
    check(H.judge(s, NAMES) == "hearsay", f"拦：「{s}」（转述）", H.judge(s, NAMES))
check(H.judge("小橙说阿木很小气") == "" and H.inferred("小橙说阿木很小气") is False and H.judge("群友都说阿木很小气") == "hearsay",
      "「小橙说阿木很小气」要名字表才查（不给名字表时跟以前一样放）；「群友都说」这种不用名字表也拦")
check(H.inferred("群友都说阿木很小气") is False and H.inferred("阿木说话阴阳怪气的") is False
      and H.inferred("群友都说阿木很小气", NAMES) and H.inferred("阿木说话阴阳怪气的", NAMES),
      "不给名字表的 inferred() 一个字没改（判断前面有个「说」就放）；提炼和 LivingMemory 那两条路都给了名字表，走新规则")
for s in ("阿木说大家都夸他高", "阿木说他讨厌我", "小橙说她是个急性子", "阿木说自己性格内向"):
    check(H.judge(s, NAMES) == "" and not H.inferred(s, NAMES), f"放：「{s}」（本人说的）", H.judge(s, NAMES))
OLD_BAD = ["阿木好像不喜欢我", "小橙在针对我", "老王是个暴躁的人", "阿珍性格很内向", "我觉得阿木在针对我", "阿木对我很冷淡",
           "小橙挺热心的人", "老王很靠谱", "阿珍是个老好人", "阿木看起来心情不好", "阿木好像有点不爽", "小橙是个社恐"]
OLD_GOOD = ["阿木说他讨厌香菜", "阿木说他讨厌我", "阿木说自己性格内向", "阿木那句话让我有点不爽", "阿木 11-09 要考高数",
            "小橙喜欢我做的蛋糕", "老王是程序员", "阿珍是上海人", "阿木很想找个会做饭的人", "阿木今天很累", "阿木懒得做饭",
            "小橙说她是个急性子", "阿木喜欢猫"]
check(all(H.inferred(s) for s in OLD_BAD) and not any(H.inferred(s) for s in OLD_GOOD),
      "不给名字表：inferred() 跟以前一模一样（test_memhyg §2 的 12 句拦、13 句放）")
check(all(H.inferred(s, NAMES) for s in OLD_BAD) and not any(H.inferred(s, NAMES) for s in OLD_GOOD),
      "给了名字表：那 25 句照样是 12 句拦、13 句放", ([s for s in OLD_BAD if not H.inferred(s, NAMES)], [s for s in OLD_GOOD if H.inferred(s, NAMES)]))
check(H.verdict("阿木小气", [("阿珍", "我觉得阿木挺小气的")], NAMES) == "inferred",
      "出处行「我觉得阿木挺小气的」、正文「阿木小气」→ 拦（模型改写过的判断）")
check(H.verdict("阿木性格内向", [("阿木", "我性格比较内向")], NAMES) == "",
      "出处行「我性格比较内向」、正文「阿木性格内向」→ 放（本人用第一人称说自己）")
check(H.verdict("阿木性格内向", [("小橙", "我性格比较内向")], NAMES) == "inferred" and H.verdict("阿木性格内向", [], NAMES) == "inferred",
      "同一句自述是小橙说的、正文却写阿木 → 拦；没有出处行 → 照旧按正文拦")
check(H.verdict("阿木很内向", [("阿木★", "阿木很内向的")], NAMES + ["阿木★"]) == "" and H.verdict("阿木很内向", [("小橙", "阿木很内向的")], NAMES) == "inferred",
      "用自己的名字说自己算自述（名片带符号「阿木★」也认得是同一个人）；别人这么说就拦")
check(H.verdict("老王的妈妈很温柔", [("老王", "我妈很温柔")], NAMES) == "inferred",
      "「我妈很温柔」不是说他自己（第一人称后面跟着的是别人）→ 正文「老王的妈妈很温柔」照旧拦")
check(H.judge("阿珍说" + "我觉得阿木挺小气的") == "" and H.verdict("阿木小气", [("阿珍", "我觉得阿木挺小气的")], NAMES) == "inferred",
      "回退检查：不是「原话前面补一句某某说、再按正文的规则看」的取巧写法 —— 那样「阿珍说我觉得阿木挺小气的」就放过去了")
check(H.verdict("阿木请小橙吃饭了", [("小橙", "阿木虽然挺小气的但是昨天请我吃饭了")], NAMES) == "",
      "出处分句是判断、正文没带着这个判断（只记了请吃饭）→ 放")
for src, t in (("我已经是富婆了（bushi）", "阿木是富婆"), ("昨晚梦到中彩票", "阿木中了彩票"), ("我在游戏里结婚了", "阿木结婚了"),
               ("如果我是秦始皇", "阿木是秦始皇")):
    g, _ = run({"who": "阿木", "src": src, "text": t})
    check(g == "joke", f"「{src}」改写成「{t}」→ 拦（玩笑 / 假设）", g)
for src, t in (("我在游戏公司上班", "阿木在游戏公司上班"), ("我的梦想是当老师", "阿木的梦想是当老师")):
    g, _ = run({"who": "阿木", "src": src, "text": t})
    check(g == "", f"「{src}」→ 照样记（标记是短语，不是一个「游戏」「梦」字）", g)
check(T.id18_ok(ID18) and T.id18_ok(ID18X) and T.id18_ok(ID18X.lower()) and not T.id18_ok(ID18BAD),
      "18 位身份证：校验位对的（含末位 X / x）认得，错一位的不认")
check(T.redact(f"身份证{ID18}") == "身份证[身份证号]" and T.redact(f"身份证{ID18BAD}") == f"身份证{ID18BAD}", "校验位对的洗、不对的不洗")
bad_date = REGION + f"{1990}{2:02d}{30:02d}" + "12" + "3"
check(not T.id18_ok(bad_date + id18_check(bad_date)), "18 位：校验位对、出生日期是 2 月 30 号 → 也不认")
check(T.id15_ok(ID15) and not T.id15_ok(ID15BAD) and T.redact(f"老身份证{ID15}") == "老身份证[身份证号]", "15 位老身份证：看出生日期那段")
check(T.card_ok(CARD16) and not T.card_ok(ORDER16) and T.redact(f"卡号{CARD16}") == "卡号[银行卡号]" and T.redact(f"订单{ORDER16}") == f"订单{ORDER16}",
      "银行卡过了 Luhn 才洗，订单号不误伤")
check(T.scrub_qq(f"我的邮箱{QQ}@qq.com", {})[0] == "我的邮箱[邮箱]" and "@qq.com" not in T.redact(f"{QQ}@qq.com 加我"),
      "QQ 邮箱整个换成 [邮箱]（不先被当长数字洗掉、只剩「@qq.com」）")
for name, s, gone in (("JWT", f"令牌{JWT}", JWT), ("Bearer", f"Authorization: Bearer {BEARER}", BEARER),
                      ("URL 里的账号密码", f"https://admin:{PW}@example.com/x", PW), ("AWS", f"key {AKIA}", AKIA),
                      ("Slack", f"用这个 {XOXB}", XOXB), ("Telegram", f"bot {TG}", TG), ("验证码", f"验证码是 {CODE}", CODE),
                      ("GitHub", f"pat {GH}", GH), ("Google", "AIza" + "Sy" + "A" * 33, "AIza")):
    out = T.redact(s)
    check(gone not in out and ("[密钥]" in out or "[已隐藏]" in out), f"{name} 洗掉", out)

# ═════════ 6 LivingMemory 卫生层 ═════════
print("\n[6 LivingMemory 卫生层：先去密钥，转述的判断拿掉]")


class Msg:
    def __init__(self, sid, name, role, ts, content=""):
        self.sender_id, self.sender_name, self.role, self.timestamp, self.content = sid, name, role, ts, content


win = L.Window([Msg(PEOPLE["阿木"], "阿木", "user", NOW - 60, "我身份证号你帮我记一下"), Msg(PEOPLE["小橙"], "小橙", "user", NOW - 30, "好")], 8)
st6 = {"dropped": 0, "qq": 0, "dates": 0, "speaker": 0}
p1 = L._clean_piece(f"阿木的身份证号是{ID18}，api_key={SK}", win, st6)
check(p1 and ID18 not in p1 and SK not in p1 and "[身份证号]" in p1 and st6.get("secret") == 1,
      "_clean_piece 先去密钥、证件号（以前这一层只洗 QQ 号和日期）", (p1, st6))
check(L._clean_piece("小橙说阿木很小气", win, st6) is None and L._clean_piece("听说阿木脾气很差", win, st6) is None and st6.get("hearsay") == 2,
      "转述的判断拿掉（「X 说」用这段聊天的说话人名单 win.names）；计 hearsay", st6)
check(L._clean_piece("阿木说他讨厌香菜", win, st6) == "阿木说他讨厌香菜", "本人说的照样留着")
(c6, m6, _), s6 = L.clean_result((f"阿木明天要考试。听说阿木脾气很差。邮箱是 a.mu{QQ}@qq.com",
                                  {"key_facts": [f"阿木的卡号是{CARD16}", "小橙说阿木很小气"]}, 0.5),
                                 [Msg(PEOPLE["阿木"], "阿木", "user", NOW - 60, "明天要考试"), Msg(PEOPLE["小橙"], "小橙", "user", NOW, "嗯")], 8)
check("脾气" not in c6 and "[邮箱]" in c6 and QQ not in c6 and m6["key_facts"] == ["阿木的卡号是[银行卡号]"]
      and m6["fatfish_memhyg"]["dropped"] == 2 and m6["fatfish_memhyg"]["secret"] == 2,
      "整段：转述的那句、关键事实里转述的那条拿掉；邮箱、卡号换成占位；统计里多 secret", (c6, m6))
(c7, m7, _), s7 = L.clean_result((f"阿木好像不喜欢我，token={SK}", {"key_facts": []}, 0.5), [Msg(PEOPLE["阿木"], "阿木", "user", NOW, "嗯")], 8)
check(s7.get("fallback") == 1 and SK not in c7 and "[已隐藏]" in c7, "洗空了退回只洗号码、日期那一遍：密钥照样去掉", (c7, s7))

# ═════════ 7 对不上原话：只计数不拦 ═════════
print("\n[7 对不上原话：只计数不拦（shadow.ungrounded）]")
st7 = S.Store(TMP / "g7.json", clock=lambda: NOW)
ln7 = [{"mid": "501", "uid": PEOPLE["阿木"], "name": "阿木", "role": "user", "text": "我转学了，现在在上海上学", "ts": NOW - 60}]
r7 = E.apply(st7, F.Curve(), SCOPE, ln7, [{"text": "阿木 现在在上海上学", "src": [1]}, {"text": "阿木 不喜欢喝奶茶了", "src": [1]}], {}, NOW, names=NAMES)
check(len(r7["added"]) == 2 and r7["shadow"].get("ungrounded") == 1 and not r7["blocked"],
      "test_memhyg §4 那种故意对不上的（「我转学了…」配「阿木 不喜欢喝奶茶了」）：照样记下，ungrounded 计 1", r7)
ln9 = [{"mid": "701", "uid": PEOPLE["阿木"], "name": "阿木", "role": "user", "text": "明天要考高数了好紧张", "ts": NOW - 300}]
r9 = E.apply(S.Store(TMP / "g9.json", clock=lambda: NOW), F.Curve(), SCOPE, ln9,
             [{"text": "阿木 第0件事很重要", "src": [1]}, {"text": "阿木 明天要考高数", "src": [1]}], {}, NOW, names=NAMES)
check(len(r9["added"]) == 2 and r9["shadow"].get("ungrounded") == 1, "§9 那种（「明天要考高数了」配「阿木 第0件事很重要」）：照样记下，计 1；对得上的不计", r9)
check(H.grounded("阿木 11-09 要考高数", ["明天要考高数了好紧张"], NAMES) and H.grounded("阿木 喜欢猫", ["我喜欢猫"], NAMES)
      and not H.grounded("阿木 喜欢橘猫", ["我转学了"], NAMES) and H.grounded("阿木", ["随便"], NAMES),
      "去掉人名、日期以后至少 2 个双字词在原话里（统共不到 2 个就全部）；正文除了名字什么都没有 → 不算对不上")

ok = sum(1 for c, _ in RES if c)
bad_ = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad_)} 项没过" if bad_ else "，全过"))
for m in bad_:
    print("    -", m)
sys.exit(1 if bad_ else 0)
