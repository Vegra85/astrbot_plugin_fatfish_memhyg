#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 LivingMemory 当卫生层：纯逻辑单测（不用装 AstrBot、也不用装 LivingMemory —— 用假的对象）：
python tests/test_lmlayer.py [插件目录 默认上一层]

1 写入前过滤：拦推断、换日期、洗号码、补说话人；结构不变；洗空了退回；看不懂原样还
2 召回后按遗忘曲线：模糊的挪后、标记得不太清；想不起来的拿掉（明着问才留）；看不懂原样不动
3 挂钩：核对版本 / 签名，对不上不挂；它自己的报错原样抛；我们出错还它原样；卸下回到它自己的方法；它重载了挂到新实例上
人名、号码都是编的。"""

import asyncio
import datetime as dt
import importlib
import importlib.util
import sys
import time
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
spec = importlib.util.spec_from_file_location("memhyg_core", d / "core" / "__init__.py", submodule_search_locations=[str(d / "core")])
pkg = importlib.util.module_from_spec(spec)
sys.modules["memhyg_core"] = pkg
spec.loader.exec_module(pkg)
L = importlib.import_module("memhyg_core.lmlayer")
K = importlib.import_module("memhyg_core.lmhook")
F = importlib.import_module("memhyg_core.forget")
D = importlib.import_module("memhyg_core.dates")
T = importlib.import_module("memhyg_core.text")
RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:600]}"))


NOW = dt.datetime(2026, 11, 8, 20, 0, tzinfo=D.tz(8)).timestamp()
DAY = 86400.0


class Msg:
    def __init__(self, sid, name, role, ts, content=""):
        self.sender_id, self.sender_name, self.role, self.timestamp, self.content = sid, name, role, ts, content


# ═════════ 1 写入前过滤 ═════════
print("[1 写入前过滤（它总结完、写库之前）]")
msgs = [Msg("10001", "阿木", "user", NOW - 120, "明天要考高数"), Msg("99999", "机器人", "assistant", NOW - 60, "加油")]
meta = {
    "topics": ["考试"],
    "key_facts": ["阿木(ID: 10001)明天要考高数", "我觉得阿木对我很冷淡", "下周三要交实验报告"],
    "persona_summary": "我和阿木聊了考试。阿木好像不喜欢我。阿木明天要考高数",
    "canonical_summary": "我和阿木聊了考试。阿木好像不喜欢我。 | 阿木(ID: 10001)明天要考高数",
    "summary_schema_version": "v2",
}
content = "我和阿木聊了考试。阿木好像不喜欢我。 | 阿木(ID: 10001)明天要考高数；我觉得阿木对我很冷淡"
(c2, m2, imp2), st = L.clean_result((content, meta, 0.7), msgs, 8)
check(m2["key_facts"][0] == "阿木 11-09 要考高数" or m2["key_facts"][0] == "阿木11-09 要考高数" or "11-09" in m2["key_facts"][0], "关键事实里的「明天」按那段聊天的时间换成 11-09", m2["key_facts"])
check(all("10001" not in x for x in m2["key_facts"]) and "10001" not in c2 and "10001" not in m2["canonical_summary"], "正文 / 关键事实 / 总结里的号码洗掉", (c2, m2["key_facts"]))
check(not any("冷淡" in x for x in m2["key_facts"]) and "冷淡" not in c2, "对人态度的判断（关键事实那条、正文那句）拿掉", (c2, m2["key_facts"]))
check("不喜欢我" not in m2["persona_summary"] and "我和阿木聊了考试" in m2["persona_summary"], "总结里判断人的那一句整句拿掉，别的句子留着", m2["persona_summary"])
check(m2["key_facts"][-1].startswith("阿木 ") and "交实验报告" in m2["key_facts"][-1], "只有一个人在说话、这条没写是谁 → 补上说话人", m2["key_facts"])
check(imp2 == 0.7 and m2["topics"] == ["考试"] and m2["summary_schema_version"] == "v2" and isinstance(m2, dict), "结构不变：重要性、主题、别的字段原样")
check(m2.get("fatfish_memhyg", {}).get("dropped") == 2 and meta["key_facts"][1] == "我觉得阿木对我很冷淡", "metadata 里多一个小统计；它传进来的原对象没被改", m2.get("fatfish_memhyg"))
# 复查 #4：跨天的一段聊天，「明天」按那句话自己是什么时候说的算（以前按最后一句算 → 差一天）
two = [Msg("20002", "小橙", "user", NOW - 2 * DAY, "明天去爬山"), Msg("10001", "阿木", "user", NOW, "今天好冷")]
(c3, m3, _), st3 = L.clean_result(("小橙明天去爬山", {"key_facts": ["小橙明天去爬山", "明天去爬山"]}, 0.5), two, 8)
check(c3 == "小橙 11-07 去爬山" and m3["key_facts"][0] == "小橙 11-07 去爬山", "跨了两天：「明天」按小橙那句（11-06 说的）算成 11-07，不按最后一句算成 11-09（回退检查：以前是「约 11-09」）", (c3, m3["key_facts"]))
check(m3["key_facts"][1] == "11-07 去爬山", "两个人在说话：没写是谁的不乱补", m3["key_facts"])
(c3b, _, _), _ = L.clean_result(("后天大家一起聚餐", {"key_facts": []}, 0.5), two, 8)
check(c3b == "约 11-10 大家一起聚餐", "对不上是哪句说的（总结里换了说法）→ 按最后一句算，跨了天标「约」", c3b)
same = [Msg("20002", "小橙", "user", NOW - 2 * DAY, "周末去爬山吗"), Msg("20002", "小橙", "user", NOW, "周末去爬山吧")]
(c3c, _, _), _ = L.clean_result(("小橙明天去爬山", {"key_facts": []}, 0.5), same, 8)
check(c3c.startswith("小橙 约 11-09"), "对得一样多的几句不在同一天 → 说不准是哪天，按最后一句、标「约」", c3c)
# 复查 #4：它自己已经写成「明天(2026-11-20)」的不再换（以前换成「约 11-20 (2026-11-19)」这种两个日子打架的永久进库）
(c3d, m3d, _), st3d = L.clean_result(("阿木明天(2026-11-20)要考高数", {"key_facts": ["阿木明天（11-20）要考高数", "11-20（明天）考高数"]}, 0.5), msgs, 8)
check(c3d == "阿木明天(2026-11-20)要考高数" and m3d["key_facts"] == ["阿木明天（11-20）要考高数", "阿木 11-20（明天）考高数"] and not st3d["dates"],
      "相对词旁边已经写着日子：不再换（回退检查：以前会换出两个打架的日子）", (c3d, m3d["key_facts"]))
# 复查 #4：昵称带符号的人（「阿木★」）—— 比之前先去符号，不补成「阿木★ 阿木说…」
star = [Msg("10001", "阿木★", "user", NOW - 60, "我在学吉他")]
(_, m3e, _), st3e = L.clean_result(("x阿木在学吉他", {"key_facts": ["阿木说他在学吉他", "在学吉他"]}, 0.5), star, 8)
check(m3e["key_facts"] == ["阿木说他在学吉他", "阿木 在学吉他"] and st3e["speaker"] == 1, "昵称带符号：认得出是同一个人，不重复补；补的时候用去了符号的名字（回退检查：以前补成「阿木★ 阿木说…」）", m3e["key_facts"])
(c4, m4, _), st4 = L.clean_result(("阿木好像不喜欢我", {"key_facts": []}, 0.3), msgs, 8)
check(c4 == "阿木好像不喜欢我" and st4.get("fallback") == 1, "洗完整条都没了：退回只洗号码 / 日期（不交给它空记忆，不然它当失败一直重试）", (c4, st4))
odd = ("x", ["不是 dict"], 1)
check(L.clean_result(odd, msgs)[0] is odd and L.clean_result(None, msgs)[0] is None, "返回值看不懂（它改版了）：原样还回去")

# ═════════ 2 召回后 ═════════
print("\n[2 召回后按遗忘曲线（默认关）]")
curve = F.Curve()


def when(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def block(entries):
    body = "\n\n".join(
        f"记忆 #{i} / Memory #{i} (Importance: {imp:.2f})" + (f", Memory write time: {when(ts)}" if ts else "") + f"\nTopics: 杂事\n{txt}"
        for i, (imp, ts, txt) in enumerate(entries, 1)
    )
    return f"<RAG-Faiss-Memory>\n这些是以前的记忆。\n\n{body}\n\n以上是记忆。\n</RAG-Faiss-Memory>"


blk = block([(0.1, NOW - 3 * DAY, "阿木说他在学吉他"), (0.5, NOW - 1 * DAY, "小橙养了柯基"), (0.1, NOW - 6 * DAY, "老王去了上海")])
seen = {}
out, st = L.fade_block(blk, curve, seen, "最近怎么样", NOW)
check(out is not None and out.startswith("<RAG-Faiss-Memory>\n这些是以前的记忆。") and out.rstrip().endswith("</RAG-Faiss-Memory>"), "头尾原样（它下一轮靠头尾认出自己的注入、清掉）", out[-80:] if out else out)
check("老王去了上海" not in out and st["faint_dropped"] == 1, "重要性低、六天没想起（想不起来）→ 拿掉", st)
check(out.index("小橙养了柯基") < out.index("阿木说他在学吉他") and "记得不太清" in out.split("阿木说他在学吉他")[1][:60], "模糊的挪到清楚的后面、标「记得不太清」", out)
out2, st2 = L.fade_block(blk, curve, seen, "还记得老王去了上海吗", NOW)
check("老王去了上海" in out2 and "很模糊" in out2, "明着问「还记得吗」、又真问到这条：想不起来的留着、标很模糊", out2)
out2b, _ = L.fade_block(blk, curve, {}, "还记得我说过啥吗", NOW)
check("老王去了上海" not in out2b, "明着问、但问的不是这条（对不上）：想不起来的照样拿掉", out2b)
check(st2["reinforced"] >= 1 and seen, "真被聊到的记一笔（下次从现在算，记得更牢）", st2)
out3, _ = L.fade_block(blk, curve, seen, "最近怎么样", NOW + 60)
check("老王去了上海" in out3, "刚被想起过的那条：清晰度回来了，下一轮不再拿掉", out3)
only_faint = block([(0.1, NOW - 9 * DAY, "老王去了上海")])
out4, _ = L.fade_block(only_faint, curve, {}, "今天天气", NOW)
check(out4 == "", "全是想不起来的 → 返回空（这一段整个不发）")
weird = "<RAG-Faiss-Memory>\n格式改了的记忆\n</RAG-Faiss-Memory>"
check(L.fade_block(weird, curve, {}, "x", NOW)[0] is None and L.fade_block("别的插件的段落", curve, {}, "x", NOW)[0] is None, "看不懂的格式 / 别人的段落：原样不动")
check(L.level_of_importance(0.1) == 1 and L.level_of_importance(0.55) == 3 and L.level_of_importance(0.95) == 5, "它的重要性 0~1 → 我们的等级 1~5")

# ═════════ 3 挂钩 ═════════
print("\n[3 挂钩：核对版本 / 签名，对不上就不挂]")
check(K.version_ok("2.9.1")[0] and K.version_ok("v2.10.0")[0], "2.9.1、2.10.0：在测过的范围")
check(not K.version_ok("3.0.0")[0] and not K.version_ok("2.8.9")[0] and not K.version_ok("abc")[0], "3.0、2.8、认不出的：不挂", [K.version_ok(v) for v in ("3.0.0", "2.8.9", "abc")])


class Proc:
    def __init__(self, boom=False):
        self.boom, self.calls = boom, 0

    async def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        self.calls += 1
        if self.boom:
            raise RuntimeError("模型挂了")
        return "阿木(ID: 10001)明天要考高数", {"key_facts": ["阿木好像不喜欢我", "阿木明天考高数"]}, 0.6


class OldProc:
    async def process_conversation(self, history, group=False):
        return "x", {}, 0.5


class SyncProc:
    def process_conversation(self, messages, is_group_chat=False, persona_id=None):
        return "x", {}, 0.5


stats, warns = [], []


def cleaner(res, ms):
    return L.clean_result(res, ms, 8)


hook = K.WriteHook(cleaner, stats.append, warns.append)
p = Proc()
ok, why = hook.install(p)
r = asyncio.run(p.process_conversation(messages=msgs, is_group_chat=False, persona_id=None))
check(ok and "10001" not in r[0] and r[1]["key_facts"] == ["阿木 11-09 考高数"] and stats, "挂上以后：它总结出来的东西先洗一道再交回去", (why, r))
r2 = asyncio.run(p.process_conversation(msgs, False, None))
check("10001" not in r2[0], "按位置传参也一样")
check(hook.install(p) == (True, "") and p.__dict__["process_conversation"] is hook.wrapper, "再挂一次：不重复包")
pb = Proc(boom=True)
hook2 = K.WriteHook(cleaner)
hook2.install(pb)
try:
    asyncio.run(pb.process_conversation(msgs))
    raised = False
except RuntimeError:
    raised = True
check(raised, "它自己的报错原样往上抛（它有自己的重试）")
bad = K.WriteHook(lambda res, ms: 1 / 0, warn=warns.append)
pc = Proc()
bad.install(pc)
try:
    r3 = asyncio.run(pc.process_conversation(msgs))
except Exception as e:  # noqa: BLE001
    r3 = (f"抛出来了：{e!r}",)
check(r3[0] == "阿木(ID: 10001)明天要考高数" and bad.errors == 1 and warns, "我们这一层出错：把它原来的结果原样还回去、日志说一声（不往它那边抛）", r3)
check(hook.uninstall() and "process_conversation" not in p.__dict__, "卸下：实例上那一层删掉，回到它自己的方法")
r4 = asyncio.run(p.process_conversation(msgs))
check("10001" in r4[0], "卸下以后：它原样工作")
check(K.WriteHook(cleaner).install(OldProc()) == (False, "参数变了：['history', 'group']"), "参数对不上：不挂（说为什么）")
check(not K.WriteHook(cleaner).install(SyncProc())[0], "不是协程了：不挂")
check(not K.WriteHook(cleaner).install(None)[0], "它还没初始化好：先不挂（过一会儿再看）")
p5, p6 = Proc(), Proc()
h5 = K.WriteHook(cleaner)
h5.install(p5)
h5.install(p6)
check("process_conversation" not in p5.__dict__ and h5.installed_on(p6), "它重载了（换了新实例）：从旧的上卸下，挂到新的上")
p7 = Proc()
h7 = K.WriteHook(cleaner)
h7.install(p7)
inner = p7.process_conversation


async def other_layer(*a, **k):
    return await inner(*a, **k)


other_layer.__wrapped__ = inner
p7.process_conversation = other_layer
check(h7.installed_on(p7) and h7.install(p7) == (True, ""), "别人在我们外面又包了一层：我们那层还在里面干活，算挂着（不重复包、不拆别人的）")
check(not h7.uninstall() and asyncio.run(p7.process_conversation(msgs))[0] == "阿木(ID: 10001)明天要考高数", "别人在我们外面又包了一层：删不掉就关掉我们那层（原样透传），不碰别人的")


# 复查 #1：插件停用 / 重载以后，旧实例挂的那层要能被新实例接管；停了的实例再也不挂
print("\n[3b 停用 / 重载：旧实例不再挂回去，新实例接管]")
alive_a = [True]
ha = K.WriteHook(cleaner, alive=lambda: alive_a[0])
pa = Proc()
ha.install(pa)
alive_a[0] = False   # 旧实例停了（但没来得及卸下，比如 terminate 前就被换掉了）
hb = K.WriteHook(cleaner)
okb, whyb = hb.install(pa)
check(okb and hb.installed_on(pa) and pa.__dict__["process_conversation"] is hb.wrapper and ha.closed,
      "旧实例挂的那层还在、旧实例已经停了 → 新实例拆掉它、自己挂上（回退检查：以前回「不重复挂」，新实例一直挂不上）", (okb, whyb))
calls = []
hb.clean = lambda res, ms: (calls.append(1), L.clean_result(res, ms, 8))[1]
rb = asyncio.run(pa.process_conversation(msgs))
check("10001" not in rb[0] and len(calls) == 1, "接管以后：只洗一遍（旧的那层不在链上了）", (rb, calls))
hc = K.WriteHook(cleaner)
hc.install(Proc())
hc.close()
pz = Proc()
check(hc.install(pz) == (False, "本插件这个实例已经停了（停用 / 重载过），不再挂") and "process_conversation" not in pz.__dict__,
      "停了的实例（terminate 以后被面板轮询调到）：再也不挂（回退检查：以前会带着旧配置挂回去）")
alive_d = [True]
hd = K.WriteHook(cleaner, alive=lambda: alive_d[0])
pd = Proc()
hd.install(pd)
inner_d = pd.process_conversation


async def third_party(*a, **k):
    return await inner_d(*a, **k)


third_party.__wrapped__ = inner_d
pd.process_conversation = third_party
alive_d[0] = False
he = K.WriteHook(cleaner)
calls2 = []
he.clean = lambda res, ms: (calls2.append(1), L.clean_result(res, ms, 8))[1]
oke, _ = he.install(pd)
rd = asyncio.run(pd.process_conversation(msgs))
check(oke and pd.process_conversation is he.wrapper and he.wrapper.__wrapped__ is third_party and not hd.enabled and len(calls2) == 1 and "10001" not in rd[0],
      "旧那层外面还有别人的一层：拆不掉就关成透传，新的挂在最外面；别人那层还在、只洗一遍", (oke, calls2))
alive_f = [True]
hf = K.WriteHook(cleaner, alive=lambda: alive_f[0])
pf = Proc()
hf.install(pf)
hg = K.WriteHook(cleaner)
check(hg.install(pf)[0] is False and hf.installed_on(pf), "挂着的那个实例还活着：不抢（不重复挂）")


class Ctx:
    def __init__(self, md):
        self.md = md

    def get_registered_star(self, name):
        return self.md if name == K.NAME else None


class MD:
    def __init__(self, activated=True, version="2.9.1", proc=None):
        self.activated, self.version = activated, version
        self.star_cls = type("LivingMemoryPlugin", (), {})()
        self.star_cls.initializer = type("Init", (), {})()
        self.star_cls.initializer.memory_processor = proc


check(K.find(Ctx(None)) == (None, "没装") and K.find(Ctx(MD(activated=False)))[1] == "装了没启用", "没装 / 装了没启用：认得出")
md = MD(proc=Proc())
check(K.find(Ctx(md))[0] is md and K.processor_of(md) is md.star_cls.initializer.memory_processor, "装了：找得到它的记忆处理器")
md2 = MD(proc=None)
check(K.processor_of(md2) is None, "它还在后台初始化：处理器是 None")


class FakeConst:
    MEMORY_INJECTION_HEADER = "<RAG-Faiss-Memory>"
    MEMORY_INJECTION_FOOTER = "</RAG-Faiss-Memory>"


type(md.star_cls).__module__ = "data.plugins.astrbot_plugin_livingmemory.main"
check(K.recall_format_ok(md, {"data.plugins.astrbot_plugin_livingmemory.core.base.constants": FakeConst})[0], "召回那部分：读它自己的常量核对注入格式")
check(not K.recall_format_ok(md, {})[0], "找不到它的常量（改版了）：召回那部分不做")

ok = sum(1 for c, _ in RES if c)
bad_ = [m for c, m in RES if not c]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad_)} 项没过" if bad_ else "，全过"))
for m in bad_:
    print("    -", m)
sys.exit(1 if bad_ else 0)
