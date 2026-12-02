#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
端到端测试（这一轮新加的路，单独用模式）：真的 AstrBot（4.29.4 / 4.30.0b2 都跑）+ 这个插件 + 假 QQ 端 + 假模型。
第一轮（流式关着）：
  A  起来了、开机体检的日志只有问题行
  B  写入卫生（memhyg-03 / C1 / C3）：群里三句 → 假提炼故意带转述的风评、只引用机器人那一行的、（bushi）/ 梦到改写的 → 都没存，
     日志里拦下的原因对得上；正常的那条照存
  C  撤回（memhyg-06）：私聊 friend_recall —— 说了禁忌的那条撤回 → 禁忌删了；还没提炼的那句撤回 → 之后的提炼稿里没有它；
     群里 group_recall —— 已经存下、只有这一个出处的条 →「忘掉」（why=原话撤回了）
  D  机器人正在回（假模型故意慢）时同一私聊又来一句（4.30：被并进正在跑的那一轮；4.29.4：照旧单独一轮）→ 两句各记一行、都进提炼稿；
     同一段里的邮箱、身份证号（测试里现拼）：提炼稿里没有原样的，存下的那条换成了占位，日志写了去掉几处（memhyg-17）
  G  明说「记住」（memhyg-02）：两轮、停几秒就提炼一次（调短的高级项），/记忆 我的 里有这一条；这次加急照样算进今天的次数
  H  说话的这个人（memhyg-04）：提炼出钉住的「阿木.称呼：小鱼」以后，他只说「早」，请求里也带「## 说话的这个人」
  T  不是真人发的回合（fk.event_origin 不在 PERSON_ORIGINS）—— 都是真 AstrBot 自己发起的：
     T1 定时任务：后台接口 /api/v1/cron/jobs 建一个（不自己跑）→「立即运行」；T2 后台任务：测试里的假插件往这一轮请求里放一个
     is_background_task 的工具，假模型调它，跑完 AstrBot 唤醒一轮交结果（4.30 照抄他的发送人）；T3 子代理 —— 4.30：假模型 spawn_agent，
     子代理干完 AstrBot 唤醒主会话交结果（也照抄他的发送人）；4.29.4：AstrBot 配置的 subagent_orchestrator 挂上 transfer_to_e2e_worker，
     假模型调它、放到后台（background_task=true），子代理干完 AstrBot 拿 CronMessageEvent 唤醒主会话交结果 →
     唤醒那几轮的说明（连同子代理交的结果）不进攒着的聊天和提炼稿、被想起的次数只算他自己说的那几句；
     4.30 唤醒走完整流水线，照样带记忆；4.29.4 定时 / 后台 / 交接唤醒和子代理那一轮都不经过 on_llm_request（AstrBot 直接建 agent），本插件什么都不做
  I  模型报错（假模型回 400）：AstrBot 发出去的报错那句不进提炼稿（4.29.4 GENERAL_RESULT、4.30 LLM_RESULT + _llm_error_code）
  K  别家机器人（guard.bot_ids，memhyg-24）@ 它说的：提炼稿里标「别家机器人」，只靠它当出处的事实不存
  F2 提炼模型回 500：today.calls 不涨、失败数 +1、这个会话退避（pending.json 里 fails / fail_at）
  E  重启不丢（memhyg-10）：私聊说两句 → 重启 → 再说一句，这次的提炼稿里三句都在；pending.json 里没有原样的密码
  F1 提炼模型回 <think> + 截断的 JSON（memhyg-09）：这批聊天没丢、没有「记下 0 条」的成功记录、算一次 parse_fail
  J  /记忆 体检：AstrBot 管理员私聊看全部；原始事件 role=owner 的群主在群里看得到本群；名片叫「群主」的普通群友被拒；回复里没有测试号码
  L  群管理员软删（memhyg-25）：群管「/记忆 全删 @某人」→ 本群他的条「忘掉」（面板能找回）；普通群友做不到；AstrBot 管理员照旧真删
  P  面板：state / list / doctor / spend / action；list 按完整 QQ 号搜得到、默认只回打码的，full=1 才带原号；改字被卫生规则拦下回原因；
     usage 里的 token 和模型 id 进了 spend；提炼模型留空时 doctor 那一项标黄；插件卡片是中文、面板页面标题是中文（i18n 的 views / pages 两套键）
  M  备份（memhyg-11）：backups/memory.bak-<日期>.json 在、里面有他的条；/记忆 全删 之后备份里也没了
第二轮（重启，流式开着；把 F1 那个会话的退避往前拨 11 分钟 = 模拟过了 10 分钟）：
  F1 第二次正常回：上次没认出来的那批照样记下了；「搬到南京」取代了「住在苏州」
  P2 面板找回「已改」的旧说法：它跟取代它的那条交换
  S  流式（provider_settings.streaming_response）：机器人回的话照样进提炼稿（走 on_llm_response），体检里有流式的提示
  W  会话开关：4.29.4 在 sp 的 session_plugin_config 里关掉本插件、4.30 用会话覆盖的 disabled_plugins 关掉 → 那个会话里不注入、不记
  Z  日志里没有本插件的 Traceback；隐私守护：本插件的日志行、面板 state / list / doctor / spend 的默认返回、/记忆 体检 的回复里
     没有测试用过的号码、群号、名字、群名（只有 full=1 那次例外）
没有拦人闸门（统一做法一.5「闸门挪到消息入口」本插件不适用）。
假 QQ 记回复、等待的截止时间用 fakebot.now()（按 time.monotonic() 走）：WSL2 校时会把墙上的钟往回拨一两秒，回复会记得比发问还早。
用法：python tests/e2e_flow.py [插件目录 默认上一层] [--keep] [--alone（没有兄弟插件逻辑，忽略）]
只在临时文件夹里跑：模型是假的、QQ 端是假的、不连外网。人名、号码都是编的。
"""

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

_pos = [a for a in sys.argv[1:] if not a.startswith("--")]
PLUGIN_SRC = Path(_pos[0] if _pos else Path(__file__).resolve().parent.parent).resolve()
KEEP = "--keep" in sys.argv
SLOW = fb.SLOW
VER = fb.meta_version(PLUGIN_SRC)
BOOT = f"{fb.TAG} {VER} 已启用"
AB_VER = fb.astrbot_version()
V430 = fb.is_430(AB_VER)

SELF = 99999
AMU, XC, LW, AZ = 10001, 20002, 10009, 40004
FAKEOWNER, BOT2, OWN, GADM = 30003, 50005, 60006, 60007
G1, G2, G3 = 70011, 70022, 70033
CARDS = {SELF: "机器人", AMU: "阿木", XC: "小橙", LW: "老王", AZ: "阿珍", FAKEOWNER: "群主", BOT2: "小B", OWN: "阿强", GADM: "阿美"}
NICKS = {**CARDS, FAKEOWNER: "阿福"}
GROUPS = {G1: "鱼塘一号群", G2: "鱼塘二号群", G3: "鱼塘三号群"}
NUMS = (SELF, AMU, XC, LW, AZ, FAKEOWNER, BOT2, OWN, GADM, G1, G2, G3)
NAMES = ("阿木", "小橙", "老王", "阿珍", "阿福", "小B", "阿强", "阿美") + tuple(GROUPS.values())
DENY = "体检只给群主、群管理员和 AstrBot 管理员看。"
R = fb.Results()
check = R.check


def sp(uid):
    return f"napcat:FriendMessage:{uid}"


def sg(gid):
    return f"napcat:GroupMessage:{gid}"


def fake_id18():
    """测试用的 18 位身份证号：现拼（省份码 11、生日 1990-03-07、校验位按 ISO 7064 MOD 11-2 算），文件里不放长数字"""
    body = "11" + "01" + "05" + "19" + "90" + "03" + "07" + "12" + "3"
    w = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check_digits = "10X" + "".join(map(str, range(9, 1, -1)))
    return body + check_digits[sum(int(c) * k for c, k in zip(body, w)) % 11]


ID18 = fake_id18()
EMAIL = "azhen@example.com"
PWD = "hunter2abc"

# ── T 不是真人发的回合 ──
TITLE = "# 记忆卫生（系统记录，不是谁说的话）"
CRON_NOTE = "【E2E定时】提醒：花生过敏的药记得带上"
BG_TOOL = "e2e_bg_lookup"
BG_Q = "花生过敏要注意什么"
BG_ASK = "帮我后台查一下花生过敏要注意什么"
SUB_ASK = "让子代理查一下花生过敏的偏方"
SUB_TASK = "【E2E子代理】查一下花生过敏的偏方"
SUB_RESULT = "子代理查到了：多喝水"
# 4.29.4 的子代理：AstrBot 配置 subagent_orchestrator 里的一个（main_enable 开着时主会话的请求里挂 transfer_to_<名字>）
HANDOFF_AGENT = "e2e_worker"
HANDOFF_TOOL = "transfer_to_" + HANDOFF_AGENT
TOOL_REPLY = "好的，在查了"
# 唤醒那几轮的系统说明里才有的字（定时任务说明、后台任务结果、子代理交的结果）：攒着的聊天、提炼稿里一个都不该有
WAKE_MARKS = ("【E2E定时】", "CRON JOB CONTEXT", BG_TOOL, "【E2E后台】", "BACKGROUND TASK CONTEXT", "Background task",
              "Background tool output", "[Subagent results]", "subagent-result", "【E2E子代理】", HANDOFF_TOOL, SUB_RESULT)
WAKES = {"cron": [], "bg": [], "sub": [], "worker": [], "handoff": []}
BG_PLUGIN = "e2e_memhyg_bgtool"
# 假插件：每一轮请求里放一个后台工具（is_background_task=True，1 秒后交结果）。插件 add_llm_tools 注册的工具两版都会被包一层
# 权限代理（func_tool_manager._PermissionGuardedTool：不带 is_background_task，会当普通工具当场跑完），所以直接放进这一轮的请求
BG_MAIN = '''# -*- coding: utf-8 -*-
"""记忆卫生 e2e 写的假插件（不是真插件）：每一轮请求里放一个后台工具 e2e_bg_lookup，1 秒后交结果 —— 测「后台任务交结果唤醒」那一轮"""
import asyncio

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star

try:
    from astrbot.core.agent.tool import FunctionTool, ToolSet
except Exception:  # noqa: BLE001
    FunctionTool = ToolSet = None


async def _lookup(event, q: str = ""):
    await asyncio.sleep(1.0)
    return "【E2E后台】查到了：" + str(q or "")


class E2EBgTool(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.tool = None
        if FunctionTool is not None:
            self.tool = FunctionTool(name="e2e_bg_lookup", description="e2e 用的后台查询（假的）",
                                     parameters={"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
                                     handler=_lookup, is_background_task=True)

    @filter.on_llm_request()
    async def add_tool(self, event: AstrMessageEvent, req: ProviderRequest):
        if self.tool is None:
            return
        if req.func_tool is None:
            req.func_tool = ToolSet()
        req.func_tool.add_tool(self.tool)
'''
BG_FILES = {
    "metadata.yaml": f"name: {BG_PLUGIN}\ndisplay_name: e2e 后台工具\nauthor: e2e\nversion: 0.0.1\ndesc: 记忆卫生 e2e 用的假插件（一个后台工具）\n",
    "main.py": BG_MAIN,
}


def rules():
    """假提炼模型：提炼稿里哪一行有这一截，就按那一行给这几条（出处 = 那一行的行号）"""
    return [
        # B 写入卫生（G1）
        ("我家养了一只柯基", lambda n: {"text": "小橙 家里养了一只柯基", "src": [n], "importance": 3, "key": "小橙.宠物"}),
        ("群友都说阿木很小气", lambda n: {"text": "大家都说阿木很小气", "src": [n], "importance": 2}),
        ("你在北京上班吧", lambda n: {"text": "小橙 在北京上班", "src": [n], "importance": 3}),        # 只有机器人那一行
        ("梦到自己中了彩票", lambda n: {"text": "阿珍 中了彩票", "src": [n], "importance": 3}),
        ("我是富二代", lambda n: {"text": "阿木 是富二代", "src": [n], "importance": 3}),
        # C 撤回
        ("下周三要去体检", lambda n: {"text": "阿木 下周三要去体检", "src": [n], "importance": 3}),
        ("在杭州读大学", lambda n: {"text": "小橙 在杭州读大学", "src": [n], "importance": 4, "key": "小橙.学校"}),
        ("我喜欢吃火锅", lambda n: {"text": "阿珍 喜欢吃火锅", "src": [n], "importance": 3}),
        # D 追加输入 + 证件号、邮箱
        ("最近在学画画", lambda n: {"text": "阿珍 最近在学画画", "src": [n], "importance": 3}),
        ("养了一只仓鼠", lambda n: {"text": "阿珍 养了一只仓鼠", "src": [n], "importance": 3}),
        ("我的邮箱是", lambda n: [{"text": f"阿珍 的邮箱是 {EMAIL}", "src": [n], "importance": 3},
                                {"text": f"阿珍 的身份证号是 {ID18}", "src": [n], "importance": 3}]),
        # G 明说记住 / H 说话的这个人
        ("记住我对花生过敏", lambda n: [{"text": "阿木 对花生过敏", "src": [n], "importance": 5, "key": "阿木.过敏", "pin": True},
                                     {"text": "阿木 希望别人叫他小鱼", "src": [n], "importance": 4, "key": "阿木.称呼", "pin": True}]),
        # K 别家机器人
        ("下周一全群放假", lambda n: {"text": "下周一全群放假", "src": [n], "importance": 3}),
        # E / F1
        ("我住在苏州", lambda n: {"text": "小橙 住在苏州", "src": [n], "importance": 4, "key": "小橙.住处"}),
        ("晚饭吃了面条", lambda n: {"text": "小橙 晚饭吃了面条", "src": [n], "importance": 2, "kind": "recent"}),
        ("周末想去爬山", lambda n: {"text": "小橙 周末想去爬山", "src": [n], "importance": 3}),
        ("我搬到南京了", lambda n: {"text": "小橙 搬到了南京", "src": [n], "importance": 4, "key": "小橙.住处"}),
        # S 流式
        ("今天学了游泳", lambda n: {"text": "阿美 今天学了游泳", "src": [n], "importance": 2}),
    ]


STATE = {"stream_run": False}


def chat_rule(llm):
    def fn(last, allc, body):
        msgs = body.get("messages") or []
        role = str((msgs[-1] or {}).get("role") or "") if msgs and isinstance(msgs[-1], dict) else ""
        sysm = "\n".join(fb.text_of(m) for m in msgs if isinstance(m, dict) and m.get("role") == "system")
        # T：唤醒那几轮（只看这一次的最后一条 / 系统提示：历史里留着的不算）
        if "【E2E定时】" in last:
            WAKES["cron"].append(last)
            return {"text": "Task complete"}
        if role != "tool" and (BG_TOOL in last or (BG_TOOL in sysm and "task_id" in sysm)):
            WAKES["bg"].append(last + "\n" + sysm)   # 4.30：结果在最后一条（用户）里；4.29.4：在系统提示里
            return {"text": "Task complete"}
        if "[Subagent results]" in last:
            WAKES["sub"].append(last)
            return {"text": "子代理那边查完了"}
        if role != "tool" and HANDOFF_TOOL in sysm and "task_id" in sysm:
            WAKES["handoff"].append(last + "\n" + sysm)   # 4.29.4 交接放到后台、干完唤醒主会话：结果在系统提示里（BACKGROUND TASK CONTEXT）
            return {"text": "子代理那边查完了"}
        if role == "tool":
            return {"text": TOOL_REPLY}   # 同一轮里调完工具（后台工具交了任务号 / spawn_agent 派出去了 / 交接放到后台了）再来要下一句
        if SUB_TASK in last:
            WAKES["worker"].append(last + "\n" + sysm)
            return {"text": SUB_RESULT, "delay": 3 * SLOW}   # 比主会话那一轮慢：AstrBot 走「唤醒主会话交结果」那条路
        if BG_ASK in last:
            return {"tool_calls": [(BG_TOOL, {"q": BG_Q})]}
        if SUB_ASK in last:
            if V430:
                return {"tool_calls": [("spawn_agent", {"messages": [{"type": "plain", "text": SUB_TASK}]})]}
            return {"tool_calls": [(HANDOFF_TOOL, {"input": SUB_TASK, "background_task": True})]}
        if "出错吧" in last:
            return {"status": 400}
        if "慢一点" in last and not llm.slow_done:
            return {"delay": 4 * SLOW}
        if "你猜我在哪上班" in last:
            return {"text": "你在北京上班吧"}
        if STATE["stream_run"] and body.get("stream"):
            return {"text": f"流式回复第{len(llm.chat_calls) + 1}句"}
        return None
    return fn


def ex_after(llm, i0, needle):
    """第 i0 次以后、含 needle 的那一次提炼稿 / "" """
    return next((x for x in llm.extract_calls[i0:] if needle in x), "")


async def main():
    llm = fb.FakeLLM()
    llm.extract_rules = rules()
    llm.chat_rule = chat_rule(llm)
    await llm.start()
    bot = fb.Bot(PLUGIN_SRC, "flow", llm.port, admins=[LW], self_id=SELF)

    def cmd_edit(cfg):
        if V430:   # T3：4.30 的子代理（spawn_agent）要在 AstrBot 配置里打开（agent.config.subagents.enabled，默认关）
            cfg.setdefault("agent", {}).setdefault("config", {}).setdefault("subagents", {})["enabled"] = True
        else:      # T3：4.29.4 的子代理是 subagent_orchestrator（main_enable 默认关；开了主会话的请求里挂 transfer_to_<名字>）
            so = cfg.setdefault("subagent_orchestrator", {})
            so["main_enable"] = True
            so["agents"] = [{"name": HANDOFF_AGENT, "enabled": True, "tools": [],
                             "system_prompt": "你是 e2e 用的子代理（假的）：照交代的去查。",
                             "public_description": "e2e 用的子代理（假的）：查资料"}]

    bot.setup(plugin_cfg={
        "extract": {"every_rounds": 3, "daily_max": 200, "idle_min": 600.0, "explicit_idle_sec": 4.0},
        "guard": {"bot_ids": [str(BOT2)]},
    }, cmd_edit=cmd_edit)
    bot.add_plugin_dir(BG_PLUGIN, BG_FILES)   # T2：放后台工具的假插件
    print(f"AstrBot {AB_VER or '?'}（{'4.30' if V430 else '4.29'} 这一路），插件 {VER}，E2E_SLOW={SLOW:g}")
    qq = None
    replies = {}      # 指令回复（隐私守护用）
    full_seen = []    # 带 full=1 的那几次（隐私守护例外）

    async def boot(n_before):
        """起 AstrBot、连上假 QQ（撞端口了换一组重来：fb.Bot.launch），等这一次启动的开机日志（撞端口那次的不算）"""
        nonlocal qq
        start_mid = qq.mid + 500 if qq is not None else 1000   # 消息 id 接着往上编（重启前后不撞号）
        qq = await bot.launch(lambda port: fb.FakeQQ(port, SELF, cards=CARDS, nicks=NICKS, groups=GROUPS))
        qq.mid = start_mid
        ok = await fb.wait_for(lambda: BOOT in bot.since_start() and bot.log_text().count(BOOT) > n_before, 120, 0.5)
        await asyncio.sleep(1.5)
        return ok

    async def restart():
        await qq.close()
        bot.stop()
        n = bot.log_text().count(BOOT)
        return n

    P = lambda uid: ("p", uid)   # noqa: E731
    GK = lambda gid: ("g", gid)   # noqa: E731
    try:
        ok = await boot(0)
        t = bot.log_text()
        check(ok and f"{BOOT}：单独用" in t and not fb.our_tracebacks(t), f"A 插件加载了（{BOOT}：单独用）、没有报错", t[-1500:])
        await fb.wait_for(lambda: "体检（开机）" in bot.log_text() or "体检（平台加载完）" in bot.log_text(), 30, 0.5)
        await asyncio.sleep(6 * SLOW)
        dl = [ln for ln in bot.our_lines() if f"{fb.TAG} 体检" in ln]
        odd = [ln for ln in dl if not re.search(r"\[记忆卫生\] 体检(【要处理】|【建议】|（开机）：|（平台加载完）：)", ln)]
        check(dl and not odd and any("体检（" in ln and "；发 /记忆 体检 看明细" in ln for ln in dl),
              "A 开机体检写进日志的只有错误 / 警告那几行 + 一行汇总（正常的不写）", (odd[:3], dl[-3:]))

        # ═════════ B 写入卫生 ═════════
        print("\n[B 写入卫生：转述的风评、只有机器人说过的、玩笑 / 梦改写的都不存]")
        i0 = len(llm.extract_calls)
        r1 = await qq.ask(GK(G1), qq.group(G1, XC, "群友都说阿木很小气，对了我家养了一只柯基，你猜我在哪上班", at_bot=True))
        await qq.ask(GK(G1), qq.group(G1, AZ, "我昨晚梦到自己中了彩票", at_bot=True))
        await qq.ask(GK(G1), qq.group(G1, AMU, "我是富二代（bushi）", at_bot=True))
        ok = await fb.wait_for(lambda: ex_after(llm, i0, "柯基") and any("柯基" in f.get("text", "") for f in bot.facts()), 40)
        exb = ex_after(llm, i0, "柯基")
        check(ok and r1 == "你在北京上班吧" and "我（机器人）：你在北京上班吧" in exb,
              "攒够 3 轮提炼了一次：提炼稿里有机器人自己说的那一行（标「我（机器人）」）", exb[-600:])
        texts = [f.get("text", "") for f in bot.facts()]
        check(not any(w in x for x in texts for w in ("小气", "北京上班", "彩票", "富二代")),
              "转述的风评、只有机器人说过的、（bushi）/ 梦到改写的：一条都没存", texts)
        line = next((ln for ln in bot.our_lines() if "提炼了一次" in ln and "柯基" not in ln and "转述" in ln), "")
        check(line and "记下 1 条" in line and "转述 1" in line and "只有机器人说过 1" in line and "玩笑 / 假设 2" in line,
              "日志里拦下的原因对得上：转述 1、只有机器人说过 1、玩笑 / 假设 2（正常的柯基那条记下了）", line or bot.our_lines()[-5:])

        # ═════════ C 撤回 ═════════
        print("\n[C 撤回：禁忌删掉、攒着的那句不进提炼稿、存下的条忘掉]")
        await qq.ask(P(AMU), qq.private(AMU, "以后别叫我木头了"))
        m_taboo = qq.asked_mid
        await qq.ask(P(AMU), qq.private(AMU, "我下周三要去体检"))
        m_pend = qq.asked_mid
        got = await fb.wait_for(lambda: any("木头" in str(x.get("what")) for x in bot.mem_json().get("taboos") or []), 15)
        check(got, "私聊说了「以后别叫我木头了」：记下了禁忌", bot.mem_json().get("taboos"))
        await qq.recall_private(AMU, m_taboo)
        gone = await fb.wait_for(lambda: not any("木头" in str(x.get("what")) for x in bot.mem_json().get("taboos") or []), 15)
        lines = [ln for ln in bot.our_lines() if "有一条消息撤回了" in ln]
        check(gone and lines and "禁忌 1 条删了" in lines[-1], "friend_recall 撤回了说禁忌的那条：禁忌删了（他本人撤的）", lines[-2:])
        await qq.recall_private(AMU, m_pend)
        await fb.wait_for(lambda: len([ln for ln in bot.our_lines() if "有一条消息撤回了" in ln]) > len(lines), 15)
        lines2 = [ln for ln in bot.our_lines() if "有一条消息撤回了" in ln]
        check(len(lines2) > len(lines) and "还没提炼的" in lines2[-1], "撤回还没提炼的那句：攒着的那几行删了", lines2[-1:])
        i0 = len(llm.extract_calls)
        for s_ in ("今天天气不错", "那就这样吧", "好的好的"):
            await qq.ask(P(AMU), qq.private(AMU, s_))
        await fb.wait_for(lambda: ex_after(llm, i0, "今天天气不错"), 30)
        exc = ex_after(llm, i0, "今天天气不错")
        check(exc and "下周三要去体检" not in exc and "木头" not in exc and "那就这样吧" in exc,
              "之后的提炼稿里没有撤回的那两句（只有后来说的）", exc[-500:])
        later = [x for x in llm.extract_calls[i0:] if "下周三要去体检" in x]
        check(not later, "撤回的那句再也没进过任何一次提炼稿", len(later))
        # 群里：已经存下、只有这一个出处的条
        i0 = len(llm.extract_calls)
        await qq.ask(GK(G2), qq.group(G2, XC, "我在杭州读大学", at_bot=True))
        m_g = qq.asked_mid
        await qq.ask(GK(G2), qq.group(G2, AZ, "我喜欢吃火锅", at_bot=True))
        await qq.ask(GK(G2), qq.group(G2, XC, "下午有课先走了", at_bot=True))
        got = await fb.wait_for(lambda: next((f for f in bot.facts("active") if "杭州读大学" in f.get("text", "")), None), 30)
        check(got and str(m_g) in [str(x) for x in got.get("src") or []], "群里提炼存下了「小橙 在杭州读大学」（出处就是那一条）", got)
        await qq.recall_group(G2, XC, m_g)
        fz = await fb.wait_for(lambda: next((f for f in bot.facts() if "杭州读大学" in f.get("text", "") and f.get("status") == "forgotten"), None), 15)
        check(fz and fz.get("why") == "原话撤回了", "group_recall 撤回了唯一的出处：那条变成「忘掉」（why=原话撤回了，面板能找回）", fz)
        hot = next((f for f in bot.facts() if "火锅" in f.get("text", "")), {})
        check(hot.get("status", "active") == "active", "同一次提炼的别的条不受影响", hot)

        # ═════════ D 追加输入 + 证件号 ═════════
        print("\n[D 正在回时又来一句：两句各记一行、都进提炼稿；邮箱、身份证号不进提炼稿、存下的换成占位]")
        i0 = len(llm.extract_calls)
        n_chat0 = len(llm.chat_calls)
        # 只跟假 QQ 记的回复时间比：用 fb.now()（WSL2 校时把墙上的钟往回拨过 2 秒，回复记得比 t_d 还早、一条都数不到；fb.now 的说明）
        t_d = fb.now()
        await qq.private(AZ, "慢一点：我最近在学画画")
        await fb.wait_for(lambda: llm.slow_done, 15, 0.1)
        await asyncio.sleep(0.5)
        await qq.private(AZ, "顺便说一下我养了一只仓鼠")
        await qq.wait_reply(P(AZ), t_d, 40 * SLOW)
        await asyncio.sleep(3 * SLOW)
        n_rep = len(qq.sent_since(P(AZ), t_d))
        if V430:
            check(n_rep == 1, f"4.30：第二句被 AstrBot 并进了正在回的那一轮（打断重来，两句只回了一次；叫了 {len(llm.chats_since(n_chat0))} 次模型）",
                  qq.sent_since(P(AZ), t_d))
        else:
            check(n_rep == 2, "4.29.4：没有工具调用时不并，两句各回了一次（行为跟以前一样）", qq.sent_since(P(AZ), t_d))
        await qq.ask(P(AZ), qq.private(AZ, f"就这些，我的邮箱是 {EMAIL}，身份证 {ID18}"))
        await fb.wait_for(lambda: ex_after(llm, i0, "画画"), 30)
        exd = ex_after(llm, i0, "画画")
        rows = fb.draft_lines(exd)
        hua = [r for r in rows if "学画画" in r[2]]
        cang = [r for r in rows if "仓鼠" in r[2]]
        check(len(hua) == 1 and len(cang) == 1 and hua[0][0] != cang[0][0] and hua[0][1] == cang[0][1] == "阿珍",
              "机器人正在回时又来的那句：跟第一句各记一行（4.30 被并进正在回的那一轮也记得上；4.29.4 照旧单独一轮），都进了提炼稿",
              [r for r in rows][:8])
        check(EMAIL not in exd and ID18 not in exd and "[邮箱]" in exd, "提炼稿里没有原样的邮箱、身份证号（换成了占位）", exd[-300:])
        await fb.wait_for(lambda: any("邮箱" in f.get("text", "") for f in bot.facts()), 15)
        mem = json.dumps(bot.mem_json(), ensure_ascii=False)
        mail = next((f for f in bot.facts() if "邮箱" in f.get("text", "")), {})
        check(EMAIL not in mem and ID18 not in mem and "[邮箱]" in mail.get("text", ""),
              "存下的那条：邮箱、身份证号换成了占位（存档里搜不到原样的）", mail)
        line = next((ln for ln in reversed(bot.our_lines()) if "提炼了一次" in ln and "去掉密钥 / 证件号" in ln), "")
        check("去掉密钥 / 证件号 2 处" in line, "日志写了去掉了几处（去掉密钥 / 证件号 2 处）", line or bot.our_lines()[-4:])
        check(EMAIL not in bot.pend_raw() and ID18 not in bot.pend_raw(), "pending.json 里也没有原样的邮箱、身份证号")

        # ═════════ G 明说记住 / H 说话的这个人 ═════════
        print("\n[G 明说「记住」：停几秒就提炼、算今天的次数；H 之后他只说「早」也带「## 说话的这个人」]")
        _st, d = await bot.panel("state")
        calls0 = ((d or {}).get("data") or {}).get("today", {}).get("calls", 0)
        i0 = len(llm.extract_calls)
        await qq.ask(P(AMU), qq.private(AMU, "记住我对花生过敏，以后叫我小鱼就行"))
        await qq.ask(P(AMU), qq.private(AMU, "好的"))
        got = await fb.wait_for(lambda: ex_after(llm, i0, "花生过敏") and any("花生" in f.get("text", "") for f in bot.facts("active")), 40)
        check(any("有人明说了要记" in ln for ln in bot.our_lines()), "日志：有人明说了要记，停几秒没人说话就整理一次")
        line = next((ln for ln in reversed(bot.our_lines()) if "私聊 提炼了一次" in ln and "有人明说了要记，没等攒够轮数" in ln), "")
        check(got and line, "只聊了两轮：停了几秒就提炼了一次（不用等攒够 3 轮）", line or bot.our_lines()[-4:])
        _st, d = await bot.panel("state")
        calls1 = ((d or {}).get("data") or {}).get("today", {}).get("calls", 0)
        check(calls1 == calls0 + 1 and f"今天第 {calls1} 次" in line, f"这次加急照样算进今天的次数（{calls0} → {calls1}）", (calls0, calls1, line))
        mine = await qq.ask(P(AMU), qq.private(AMU, "/记忆 我的"))
        check("花生过敏" in mine and "钉住" in mine, "/记忆 我的 里有「阿木 对花生过敏」（钉住）", mine)
        n0 = len(llm.chat_calls)
        await qq.ask(P(AMU), qq.private(AMU, "早"))
        req = llm.last_chat(n0)
        card = req.split("## 说话的这个人", 1)[-1].split("\n## ", 1)[0] if "## 说话的这个人" in req else ""
        check("# 记忆卫生（系统记录，不是谁说的话）" in req and card and "小鱼" in card,
              "他只说「早」：请求里带「## 说话的这个人」那一节（钉住的称呼：小鱼）", req[-600:])

        # ═════════ T 不是真人发的回合：定时任务、后台任务、子代理交结果 ═════════
        print("\n[T 不是真人发的回合（定时任务 / 后台任务 / 子代理交结果唤醒）：不记这一句、不算想起；4.30 照样带记忆]")
        peanut = next((f for f in bot.facts("active") if "花生过敏" in f.get("text", "")), {})

        async def hits_now():
            """面板 action 钉住这条（本来就钉住了：只是让插件当场存一次档）→ 存档里它被想起的次数（hits）"""
            await bot.panel("action", body={"op": "pin", "id": peanut.get("id")})
            return int(next((f for f in bot.facts() if f.get("id") == peanut.get("id")), {}).get("hits") or 0)

        def injected(req_text):
            """请求里本插件那一段（段头以后）"""
            return req_text.split(TITLE, 1)[1] if TITLE in req_text else ""

        i0_t = len(llm.extract_calls)
        h0 = await hits_now()
        check(peanut.get("id") and peanut.get("scope") == sp(AMU), "T 开始前：阿木私聊里记着「阿木 对花生过敏」（拿它看被想起了几次）", peanut)

        # T1 定时任务：后台接口建一个（enabled=false：不按时间自己跑），再「立即运行」
        s_, d = await bot.api("POST", "/api/v1/cron/jobs", json_body={
            "name": "e2e_cron", "cron_expression": "0 0 1 1 *", "session": sp(AMU), "note": CRON_NOTE, "enabled": False})
        jid = ((d or {}).get("data") or {}).get("job_id") if isinstance(d, dict) else None
        s2_, d2 = await bot.api("POST", f"/api/v1/cron/jobs/{jid}/run") if jid else (0, None)
        got = await fb.wait_for(lambda: WAKES["cron"], 30)
        await asyncio.sleep(3 * SLOW)
        creq = WAKES["cron"][-1] if WAKES["cron"] else ""
        check(s_ == 200 and jid and s2_ == 200 and got,
              "T1 后台接口建了个定时任务（对着阿木的私聊）、点了「立即运行」：AstrBot 唤醒了一轮、叫了模型（请求里是定时任务的说明）",
              (s_, str(d)[:200], s2_, str(d2)[:200]))
        if V430:
            check("对花生过敏" in injected(creq),
                  "4.30：定时任务唤醒走完整流水线（AgentWakeupEvent，发送人是 astrbot）：照样带记忆（请求里有本插件那一段）", creq[-500:])
        else:
            check(got and TITLE not in creq,
                  "4.29.4：定时任务唤醒不经过 on_llm_request（cron/manager.py 直接建 agent）：请求里没有本插件那一段，本插件什么都不做", creq[-300:])
        h1 = await hits_now()
        check(h1 == h0, f"T1 定时任务那一轮不算想起（「花生过敏」那条被想起的次数没变：{h0} → {h1}）", (h0, h1))

        # T2 后台任务：他让它后台查 → 假模型调后台工具 → 1 秒后工具交结果，AstrBot 唤醒一轮（4.30 照抄他的发送人）
        r = await qq.ask(P(AMU), qq.private(AMU, BG_ASK), timeout=30)
        got = await fb.wait_for(lambda: WAKES["bg"], 30)
        await asyncio.sleep(3 * SLOW)
        breq = WAKES["bg"][-1] if WAKES["bg"] else ""
        check(r == TOOL_REPLY and (BG_TOOL, {"q": BG_Q}) in llm.tool_calls_sent and got and "【E2E后台】查到了" in breq,
              "T2 他让它后台查：模型调了后台工具、照常回了他；工具跑完 AstrBot 唤醒了一轮交结果（请求里是后台任务的结果）",
              (r, llm.tool_calls_sent[-2:], breq[-300:]))
        if V430:
            check("对花生过敏" in injected(breq), "4.30：后台任务唤醒（发送人照抄他）照样带记忆", breq[-500:])
        else:
            check(got and TITLE not in breq, "4.29.4：后台任务唤醒也不经过 on_llm_request（直接建 agent）：本插件什么都不做", breq[-300:])
        h2 = await hits_now()
        check(h2 == h1 + 1, f"T2 被想起的次数只算他自己那一句（{h1} → {h2}）：交结果那一轮不算", (h1, h2))

        if V430:
            # T3 子代理：假模型 spawn_agent 派一个通用子代理 → 子代理比主会话这一轮慢 → 干完 AstrBot 唤醒主会话交结果（也照抄他的发送人）
            r = await qq.ask(P(AMU), qq.private(AMU, SUB_ASK), timeout=30)
            got = await fb.wait_for(lambda: WAKES["sub"], 60)
            await asyncio.sleep(3 * SLOW)
            sreq = WAKES["sub"][-1] if WAKES["sub"] else ""
            check(r == TOOL_REPLY and any(n == "spawn_agent" for n, _a in llm.tool_calls_sent) and WAKES["worker"] and got,
                  "T3 4.30 子代理：模型 spawn_agent 派了个子代理，它干完以后 AstrBot 唤醒主会话交结果（source=plugin、source_id=subagent）",
                  (r, len(WAKES["worker"]), sreq[-300:]))
            check("对花生过敏" in injected(sreq), "4.30：子代理交结果那一轮照样带记忆", sreq[-500:])
            h3 = await hits_now()
            check(h3 == h2 + 1, f"T3 被想起的次数只算他自己那一句（{h2} → {h3}）：子代理交结果那一轮不算", (h2, h3))
        else:
            # T3 4.29.4 子代理：AstrBot 配置的 subagent_orchestrator（main_enable）给主会话挂上 transfer_to_e2e_worker →
            # 假模型调它、background_task=true → 子代理在后台跑（ctx.tool_loop_agent：空钩子，不经过插件的 on_llm_request）→
            # 干完 AstrBot 拿 CronMessageEvent 唤醒主会话交结果（astr_agent_tool_exec.py 的 _wake_main_agent_for_background_result：
            # 直接 build_main_agent，也不经过 on_llm_request；结束时 MAIN_AGENT_HOOKS 照样发 on_llm_response，事件是新的那个）
            n_w = len(WAKES["worker"])
            r = await qq.ask(P(AMU), qq.private(AMU, SUB_ASK), timeout=30)
            got = await fb.wait_for(lambda: WAKES["handoff"], 60)
            await asyncio.sleep(3 * SLOW)
            sreq = WAKES["handoff"][-1] if WAKES["handoff"] else ""
            wreq = WAKES["worker"][-1] if len(WAKES["worker"]) > n_w else ""
            bg_call = any(n == HANDOFF_TOOL and a.get("background_task") is True for n, a in llm.tool_calls_sent)
            check(r == TOOL_REPLY and bg_call and wreq and got and SUB_RESULT in sreq and f'"subagent_name": "{HANDOFF_AGENT}"' in sreq,
                  f"T3 4.29.4 子代理：模型调了 {HANDOFF_TOOL}（放到后台），子代理干完以后 AstrBot 唤醒主会话交结果"
                  "（CronMessageEvent，系统提示里是子代理交的结果）", (r, bg_call, bool(wreq), sreq[-300:]))
            check(got and TITLE not in sreq and TITLE not in wreq,
                  "4.29.4：子代理那一轮（tool_loop_agent）、交结果那一轮（直接建 agent）都不经过 on_llm_request：本插件什么都不加",
                  (wreq[-200:], sreq[-200:]))
            h3 = await hits_now()
            check(h3 == h2 + 1, f"T3 被想起的次数只算他自己那一句（{h2} → {h3}）：子代理那一轮、交结果那一轮都不算", (h2, h3))
        await asyncio.sleep(6 * SLOW)   # 存档循环 5 秒写一次 pending.json
        seen = json.dumps(bot.pend_json(), ensure_ascii=False) + "\n".join(llm.extract_calls[i0_t:])
        marks = [m for m in WAKE_MARKS if m in seen]
        mine = [x for x in (BG_ASK, SUB_ASK) if x not in seen]
        check(not marks and not mine,
              "T 不记这一句：唤醒那几轮的说明（定时任务、后台任务结果、子代理交的结果）没进攒着的聊天、也没进提炼稿；他自己说的那几句照记",
              (marks, mine))
        check(not any(str(x.get("uid")) == "astrbot" or str(x.get("name")) in ("System", "Scheduler") for x in bot.pend_lines(sp(AMU))),
              "攒着的聊天里没有发送人是 astrbot / System / Scheduler 的行", [x.get("name") for x in bot.pend_lines(sp(AMU))])

        # ═════════ I 模型报错 ═════════
        print("\n[I 模型报错：AstrBot 发出去的报错那句不进提炼稿]")
        i0 = len(llm.extract_calls)
        n_fail = len(llm.fail_calls)
        t_e = fb.now()
        await qq.private(LW, "出错吧，看看会怎样")
        await fb.wait_for(lambda: len(llm.fail_calls) > n_fail, 20, 0.2)
        await qq.wait_reply(P(LW), t_e, 30 * SLOW)
        await asyncio.sleep(2 * SLOW)
        err_sent = qq.sent_since(P(LW), t_e)
        await qq.ask(P(LW), qq.private(LW, "嗯嗯"))
        await qq.ask(P(LW), qq.private(LW, "好吧那算了"))
        await fb.wait_for(lambda: ex_after(llm, i0, "出错吧"), 30)
        exi = ex_after(llm, i0, "出错吧")
        bad = [h for h in fb.ERROR_HEADS if h in exi] + [s for s in err_sent if s and s.strip() and s.strip()[:12] in exi]
        check(len(llm.fail_calls) > n_fail and err_sent and exi and "出错吧" in exi and not bad,
              f"假模型回 400、AstrBot 发了报错（{'4.30 LLM_RESULT + _llm_error_code' if V430 else '4.29.4 GENERAL_RESULT'}）：提炼稿里有他那句、没有报错那句",
              (err_sent[:2], bad, exi[-400:]))

        # ═════════ K 别家机器人 ═════════
        print("\n[K 别家机器人 @ 它说的：提炼稿里标出来，只靠它当出处的不存]")
        i0 = len(llm.extract_calls)
        await qq.ask(GK(G2), qq.group(G2, BOT2, "我是机器人小B，下周一全群放假", at_bot=True))
        for u, s_ in ((XC, "真的假的"), (AZ, "不知道啊"), (XC, "那我去问问")):
            await qq.ask(GK(G2), qq.group(G2, u, s_, at_bot=True))
        await fb.wait_for(lambda: ex_after(llm, i0, "全群放假"), 30)
        exk = ex_after(llm, i0, "全群放假")
        check("小B（别家机器人）：我是机器人小B，下周一全群放假" in exk, "提炼稿里那一行标成「小B（别家机器人）」", exk[-500:])
        await asyncio.sleep(1.5 * SLOW)   # 等提炼结果落地、日志那句写出来：机器忙时多等（统一做法五.2）
        line = next((ln for ln in reversed(bot.our_lines()) if "提炼了一次" in ln and "别家机器人" in ln), "")
        check(not any("放假" in f.get("text", "") for f in bot.facts()) and "别家机器人 1" in line,
              "只靠它当出处的「下周一全群放假」没存，日志写「拦下 别家机器人 1」", line or bot.our_lines()[-3:])

        # ═════════ F2 提炼模型回 500 ═════════
        print("\n[F2 提炼模型回 500：不扣次数、失败数 +1、这个会话退避]")
        _st, d = await bot.panel("state")
        calls0 = ((d or {}).get("data") or {}).get("today", {}).get("calls", 0)
        _st, sp0 = await bot.panel("spend")
        fail0 = (((sp0 or {}).get("data") or {}).get("rows") or [{}])[0].get("n", {}).get("fail", 0)
        llm.extract_fail = 500
        i0 = len(llm.extract_calls)
        for s_ in ("明天去图书馆", "借几本书", "就这样吧"):
            await qq.ask(P(AZ), qq.private(AZ, s_))
        ok = await fb.wait_for(lambda: any("私聊 提炼失败" in ln for ln in bot.our_lines()), 60)
        llm.extract_fail = 0
        await asyncio.sleep(6 * SLOW)
        _st, d = await bot.panel("state")
        calls1 = ((d or {}).get("data") or {}).get("today", {}).get("calls", 0)
        _st, sp1 = await bot.panel("spend")
        row = (((sp1 or {}).get("data") or {}).get("rows") or [{}])[0]
        pa = (bot.pend_json().get("scopes") or {}).get(sp(AZ)) or {}
        check(ok and len(llm.extract_calls) > i0 and calls1 == calls0, f"回 500：today.calls 不涨（{calls0} → {calls1}）", (calls0, calls1))
        check(row.get("n", {}).get("fail") == fail0 + 1 and row.get("n", {}).get("last_fail", {}).get("kind") in ("api", "role_err"),
              "spend 里失败数 +1（最近一次失败：接口报错 / 模型回了报错）", row.get("n"))
        check(int(pa.get("fails") or 0) >= 1 and float(pa.get("fail_at") or 0) > 0 and any("图书馆" in x.get("text", "") for x in pa.get("lines") or []),
              "这个会话进入退避（pending.json 里 fails / fail_at），那几句留着没丢", {k: pa.get(k) for k in ("fails", "fail_at")})

        # ═════════ E 重启不丢（前两句）═════════
        print("\n[E 重启不丢：私聊说两句 → 重启 → 再说一句]")
        await qq.ask(P(XC), qq.private(XC, f"我的密码是 {PWD} 先存这"))
        await qq.ask(P(XC), qq.private(XC, "我住在苏州"))
        await fb.wait_for(lambda: len([x for x in bot.pend_lines(sp(XC)) if x.get("role") == "user"]) >= 2, 20)
        pl = bot.pend_lines(sp(XC))
        check(len([x for x in pl if x.get("role") == "user"]) == 2 and PWD not in bot.pend_raw() and any("[已隐藏]" in x.get("text", "") for x in pl),
              "pending.json 里攒着那两句；密码没有原样写进去（[已隐藏]）", [x.get("text") for x in pl])
        n_boot = await restart()
        shutil.rmtree(bot.data_dir() / "backups", ignore_errors=True)   # 模拟换了一天：下次写盘先备份一份（里面有阿木的条）
        ok = await boot(n_boot)
        check(ok, "重启起来了")
        got = await fb.wait_for(lambda: any("攒着还没提炼的聊天接上了" in ln for ln in bot.our_lines()), 15)
        check(got, "日志：攒着还没提炼的聊天接上了")
        i0 = len(llm.extract_calls)
        await qq.ask(P(XC), qq.private(XC, "晚饭吃了面条"))
        await fb.wait_for(lambda: ex_after(llm, i0, "晚饭吃了面条"), 30)
        exe = ex_after(llm, i0, "晚饭吃了面条")
        check(exe and "先存这" in exe and "我住在苏州" in exe and "晚饭吃了面条" in exe and PWD not in exe,
              "重启后再说一句：这一次的提炼稿里三句都在（密码那句是打码的）", exe[-500:])
        await fb.wait_for(lambda: any("苏州" in f.get("text", "") for f in bot.facts("active")), 15)
        await asyncio.sleep(6 * SLOW)
        baks = sorted((bot.data_dir() / "backups").glob("memory.bak-*.json"))
        bak = json.loads(baks[-1].read_text(encoding="utf-8")) if baks else {}
        check(baks and any(str(f.get("uid")) == str(AMU) for f in bak.get("facts") or []),
              "M 存过一次以后：backups/memory.bak-<日期>.json 在，里面有阿木的条", [b.name for b in baks])

        # ═════════ F1 提炼模型回 <think> + 截断的 JSON ═════════
        print("\n[F1 提炼模型回 <think> + 截断的 JSON：这批聊天没丢、没有「记下 0 条」的成功记录]")
        _st, d = await bot.panel("state")
        calls0 = ((d or {}).get("data") or {}).get("today", {}).get("calls", 0)
        n_ok_lines = len([ln for ln in bot.our_lines() if "私聊 提炼了一次" in ln])
        llm.extract_queue.append(("raw", '<think>先想想格式 {"facts": []} 对吧</think>{"facts": [{"text": "小橙 周末想去'))
        i0 = len(llm.extract_calls)
        for s_ in ("周末想去爬山", "对了我搬到南京了", "就这样"):
            await qq.ask(P(XC), qq.private(XC, s_))
        ok = await fb.wait_for(lambda: any("提炼模型回的不是约定的格式" in ln for ln in bot.our_lines()), 40)
        await asyncio.sleep(6 * SLOW)
        new_ok = [ln for ln in bot.our_lines() if "私聊 提炼了一次" in ln][n_ok_lines:]
        px = (bot.pend_json().get("scopes") or {}).get(sp(XC)) or {}
        users = [x.get("text") for x in px.get("lines") or [] if x.get("role") == "user"]
        check(ok and not new_ok and not any("记下 0 条" in ln for ln in new_ok), "格式认不出：没有出现「提炼了一次：记下 0 条」的成功记录", new_ok)
        check({"周末想去爬山", "对了我搬到南京了", "就这样"} <= set(users) and int(px.get("fails") or 0) >= 1,
              "这批聊天没丢（pending.json 里还在，这个会话退避）", (users, px.get("fails")))
        _st, d = await bot.panel("state")
        today = ((d or {}).get("data") or {}).get("today", {})
        check(today.get("calls") == calls0 + 1 and today.get("parse_fail", 0) >= 1, "这次照样算一次（真花了 token）、记了一次 parse_fail",
              {k: today.get(k) for k in ("calls", "parse_fail")})

        # ═════════ J /记忆 体检 ═════════
        print("\n[J /记忆 体检：AstrBot 管理员、群主能看，名片叫「群主」的不行]")
        doc_a = await qq.ask(P(LW), qq.private(LW, "/记忆 体检"), timeout=30)
        replies["体检（AstrBot 管理员私聊）"] = doc_a
        check(doc_a.startswith("鱼力max · 记忆卫生") and "体检（AstrBot" in doc_a and "只读" in doc_a and DENY not in doc_a,
              "AstrBot 管理员私聊发 /记忆 体检：看得到全局", doc_a[:300])
        doc_o = await qq.ask(GK(G1), qq.group(G1, OWN, "/记忆 体检", role="owner"), timeout=30)
        replies["体检（群主在群里）"] = doc_o
        check(doc_o.startswith("鱼力max · 记忆卫生") and "体检（AstrBot" in doc_o and "项正常" in doc_o
              and "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。" in doc_o
              and doc_o.rstrip().endswith("面板：WebUI 左侧「扩展功能」→「记忆卫生面板」（最上面点开「体检明细」）") and DENY not in doc_o,
              "原始事件里 role=owner 的群主在群里发：看得到全局项和本群的（要处理 / 建议照列，再加最要紧的 2 条提示，正常只数个数；"
              "最后一行写面板在哪，十一.2）", doc_o[:600])
        doc_f = await qq.ask(GK(G1), qq.group(G1, FAKEOWNER, "/记忆 体检", role="member"), timeout=15)
        replies["体检（名片叫群主的普通群友）"] = doc_f
        check(doc_f.strip() == DENY, "名片叫「群主」的普通群友：被拒（只认 QQ 给的群身份）", doc_f)
        for k, v in list(replies.items()):
            hit = fb.leaks(v, NUMS, NAMES)
            check(not hit, f"{k} 的回复里没有测试号码、群号、名字、群名", hit)

        # ═════════ L 群管理员软删 ═════════
        print("\n[L 群管理员 /记忆 全删 @某人：本群他的条「忘掉」；普通群友做不到；AstrBot 管理员照旧真删]")
        dog = next((f for f in bot.facts("active") if "柯基" in f.get("text", "")), {})
        r = await qq.ask(GK(G1), qq.group(G1, AMU, "/记忆 全删", at=XC))
        check("只能删自己的" in r and next((f for f in bot.facts("active") if f.get("id") == dog.get("id")), None),
              "普通群友 /记忆 全删 @小橙：做不到（只能删自己的）", r)
        r = await qq.ask(GK(G1), qq.group(G1, GADM, "/记忆 全删", role="admin", at=XC))
        replies["群管全删预览"] = r
        check("要忘掉机器人在这个群里记的人#" in r and "确认" in r, "群管理员 /记忆 全删 @小橙：先回预览（会忘掉几条）", r)
        r = await qq.ask(GK(G1), qq.group(G1, GADM, "/记忆 全删 确认", role="admin", at=XC))
        replies["群管全删确认"] = r
        await asyncio.sleep(1)
        f_dog = next((f for f in bot.facts() if f.get("id") == dog.get("id")), {})
        others = [f for f in bot.facts("active") if str(f.get("uid")) == str(XC) and f.get("scope") != sg(G1)]
        check("忘掉了机器人在这个群里记的人#" in r and f_dog.get("status") == "forgotten" and f_dog.get("why") == "群管理员忘掉的" and others,
              "确认以后：本群他的那条变成「忘掉」（why=群管理员忘掉的），别处的不动", (r, f_dog.get("status"), f_dog.get("why"), len(others)))
        _st, d = await bot.panel("action", body={"op": "restore", "id": dog.get("id")})
        row = next((x for x in ((d or {}).get("data") or {}).get("facts", []) if x.get("id") == dog.get("id")), {})
        check(_st == 200 and (d or {}).get("status") == "ok" and row.get("status") == "active", "面板上能找回（restore）", str(d)[:300])
        r = await qq.ask(GK(G1), qq.group(G1, LW, "/记忆 全删", at=XC))
        replies["AstrBot 管理员全删预览"] = r
        check("要删掉机器人在这个群里记的人#" in r and "找不回来" in r, "AstrBot 管理员 /记忆 全删 @小橙：先回预览（真删、找不回来）", r)
        r = await qq.ask(GK(G1), qq.group(G1, LW, "/记忆 全删 确认", at=XC))
        replies["AstrBot 管理员全删确认"] = r
        await asyncio.sleep(1)
        left = [f for f in bot.facts() if str(f.get("uid")) == str(XC) and f.get("scope") == sg(G1)]
        check("删掉了本插件在这个群里记的人#" in r and not left, "确认以后：真删了（存档里本群他的条一条都没了）", (r, left))
        for k in ("群管全删预览", "群管全删确认", "AstrBot 管理员全删预览", "AstrBot 管理员全删确认"):
            hit = fb.leaks(replies[k], NUMS, NAMES)
            check(not hit, f"{k} 的回复里没有号码、名字（只写人#编码）", hit)

        # ═════════ P 面板 ═════════
        print("\n[P 面板：state / list / doctor / spend / action]")
        got = {}
        for ep, params in (("state", None), ("spend", None), ("doctor", {"force": "1"}), ("list", {"status": "all", "q": str(XC)})):
            got[ep] = await bot.panel(ep, params=params)
        check(all(s_ == 200 and (d_ or {}).get("status") == "ok" and set(d_) == {"status", "data"} for s_, d_ in got.values()),
              "GET state / spend / doctor / list：都只回 {status: ok, data}", {k: (v[0], str(v[1])[:100]) for k, v in got.items()})
        lst = (got["list"][1] or {}).get("data") or {}
        check(lst.get("rows") and all(x.get("uid", "").startswith("人#") for x in lst["rows"]) and lst.get("q") == "[号]"
              and not any("raw_uid" in x for x in lst["rows"]),
              "list 按完整 QQ 号搜得到他的条，返回里只有打码的（人#xxxx，搜的号也只回「[号]」）", str(lst)[:300])
        s_, dfull = await bot.panel("list", params={"status": "all", "q": str(XC), "full": "1"})
        full_seen.append(dfull)
        rows = ((dfull or {}).get("data") or {}).get("rows") or []
        check(rows and all(x.get("raw_uid") == str(XC) for x in rows), "带 full=1 那次：同一条里带原号（raw_uid）", str(rows[:1])[:300])
        check(any("面板打开了完整号码显示" in ln for ln in bot.our_lines()), "日志记了一条「面板打开了完整号码显示」（不带号码）")
        hot = next((f for f in bot.facts("active") if "火锅" in f.get("text", "")), {})
        s_, d = await bot.panel("action", body={"op": "edit", "id": hot.get("id"), "text": "阿珍这个人很小气"})
        check(s_ == 200 and (d or {}).get("status") == "error" and "卫生规则拦下" in str((d or {}).get("message")) and "推断" in str((d or {}).get("message")),
              "改字被卫生规则拦下：回原因（推断），没改", d)
        check(next((f for f in bot.facts("active") if f.get("id") == hot.get("id")), {}).get("text") == hot.get("text"), "原来那条一个字没动")
        s_, d = await bot.panel("action", body={"op": "no_such_op"})
        check(s_ == 200 and (d or {}).get("status") == "error" and set(d) == {"status", "message"}, "POST action：不认识的 op 报错", d)
        s_, _d = await bot.panel("state", auth=False)
        check(s_ in (401, 403), f"没登录读不到（{s_}）")
        spd = ((got["spend"][1] or {}).get("data") or {})
        row = (spd.get("rows") or [{}])[0]
        tk = row.get("n", {}).get("tokens", {})
        n_ok = llm.extract_ok
        check(tk.get("in") == 1200 * n_ok and tk.get("hit") == 300 * n_ok and tk.get("out") == 60 * n_ok and "fake" in str(row.get("model")),
              f"usage 里的 token（{n_ok} 次：输入 / 命中缓存 / 输出）和模型 id 都进了 spend", (tk, row.get("model"), n_ok))
        items = ((got["doctor"][1] or {}).get("data") or {}).get("items") or []
        mi = next((x for x in items if x.get("id") == "model.extract"), {})
        check(mi.get("status") == "info" and "对话模型" in mi.get("title", ""),
              "整理记忆的模型留空：doctor 那一项是提示（在用对话模型；十.1：没另选便宜模型不亮状态条）", mi)
        s_, pl = await bot.api("GET", "/api/v1/plugins")
        lst_p = (pl or {}).get("data") if isinstance(pl, dict) else None
        lst_p = lst_p if isinstance(lst_p, list) else ((lst_p or {}).get("plugins") or (lst_p or {}).get("items") or [] if isinstance(lst_p, dict) else [])
        me = next((x for x in lst_p if isinstance(x, dict) and x.get("name") == bot.pname), {})
        check("记忆卫生" in str(me.get("display_name")), f"插件卡片显示中文名（{me.get('display_name')}）", str(me)[:300])
        # 面板页面标题（.astrbot-plugin/i18n/*.json；4.29.4 的插件卡片读 pages.，4.30 先读 views.）：AstrBot 读进来、接口里带着
        i18n = me.get("i18n") or {}
        zh = i18n.get("zh-CN") or {}
        titles = [((zh.get(k) or {}).get("panel") or {}).get("title") for k in ("views", "pages")]
        check(all(t and re.search(r"[一-鿿]", t) for t in titles), f"面板页面标题是中文（i18n 的 views / pages 两套键：{titles}）", str(i18n)[:300])
        en = i18n.get("en-US") or {}
        en_titles = [((en.get(k) or {}).get("panel") or {}).get("title") for k in ("views", "pages")]
        check(all(t and not re.search(r"[一-鿿]", t) for t in en_titles) and (en.get("metadata") or {}).get("display_name", "").startswith("FatFish"),
              f"英文界面：面板标题、插件名是英文（{en_titles}，{(en.get('metadata') or {}).get('display_name')}）", str(en)[:300])

        # ═════════ M 备份里也删 ═════════
        print("\n[M /记忆 全删 之后，备份里也没有他的条了]")
        a1 = await qq.ask(P(AMU), qq.private(AMU, "/记忆 全删"))
        a2 = await qq.ask(P(AMU), qq.private(AMU, "/记忆 全删 确认"))

        def bak_clean():
            bs = sorted((bot.data_dir() / "backups").glob("memory.bak-*.json"))
            if not bs:
                return False
            d_ = json.loads(bs[-1].read_text(encoding="utf-8"))
            return not any(str(f.get("uid")) == str(AMU) for f in d_.get("facts") or []) and "花生" not in json.dumps(d_, ensure_ascii=False)

        ok = await fb.wait_for(bak_clean, 20, 0.5)
        check("确认" in a1 and "删掉了" in a2 and not any(str(f.get("uid")) == str(AMU) for f in bot.facts()) and ok,
              "/记忆 全删 确认：存档里他的条没了，备份（backups/memory.bak-<日期>.json）里也没了", (a1[:80], a2[:80]))

        # ═════════ 第二轮：重启，流式开着 ═════════
        print("\n[第二轮：重启，流式开着；F1 那个会话的退避往前拨 11 分钟（模拟过了 10 分钟）]")
        await asyncio.sleep(6 * SLOW)
        n_boot = await restart()
        pj = bot.pend_json()
        ent = (pj.get("scopes") or {}).get(sp(XC)) or {}
        if ent.get("fail_at"):
            ent["fail_at"] = float(ent["fail_at"]) - 700
            (bot.data_dir() / "pending.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
        bot.edit_cmd(lambda c: c.setdefault("provider_settings", {}).update(streaming_response=True))
        STATE["stream_run"] = True
        ok = await boot(n_boot)
        check(ok, "重启起来了（流式开着）")

        print("\n[F1 第二次正常回：上次没认出来的那批照样记下了]")
        i0 = len(llm.extract_calls)
        await qq.ask(P(XC), qq.private(XC, "在吗"))
        ok = await fb.wait_for(lambda: any("爬山" in f.get("text", "") for f in bot.facts("active")), 40)
        exf = ex_after(llm, i0, "周末想去爬山")
        check(ok and exf and "对了我搬到南京了" in exf, "第二次正常回：上次没认出来的那批照样记下了（「周末想去爬山」存了）", exf[-400:])
        sz = next((f for f in bot.facts() if "苏州" in f.get("text", "")), {})
        nj = next((f for f in bot.facts() if "南京" in f.get("text", "")), {})
        check(sz.get("status") == "superseded" and nj.get("status", "active") == "active" and sz.get("by") == nj.get("id"),
              "「搬到了南京」取代了「住在苏州」（旧的留着标「已改」）", (sz.get("status"), nj.get("status")))

        print("\n[P2 面板找回「已改」的旧说法：跟取代它的那条交换]")
        s_, d = await bot.panel("list", params={"status": "superseded"})
        old = next((x for x in ((d or {}).get("data") or {}).get("rows") or [] if "苏州" in x.get("text", "")), {})
        check(old and (old.get("replaced_by") or {}).get("id") == nj.get("id"), "list status=superseded：看得到「住在苏州」被谁取代", old)
        s_, d = await bot.panel("action", body={"op": "restore", "id": sz.get("id")})
        note = str(((d or {}).get("data") or {}).get("note") or "")
        sz2 = next((f for f in bot.facts() if f.get("id") == sz.get("id")), {})
        nj2 = next((f for f in bot.facts() if f.get("id") == nj.get("id")), {})
        check((d or {}).get("status") == "ok" and "换成了「已改」" in note and sz2.get("status", "active") == "active"
              and nj2.get("status") == "superseded" and nj2.get("by") == sz.get("id"),
              "找回旧说法以后：它回到在用，取代它的「搬到了南京」换成了「已改」（两种说法不同时在用）", (note, sz2.get("status"), nj2.get("status")))

        print("\n[S 流式：机器人回的话照样进提炼稿（走 on_llm_response），体检里有流式的提示]")
        i0 = len(llm.extract_calls)
        n0 = len(llm.chat_calls)
        for s_ in ("今天学了游泳", "教练很耐心", "下次还去"):
            await qq.ask(P(GADM), qq.private(GADM, s_), timeout=30)
        await fb.wait_for(lambda: ex_after(llm, i0, "今天学了游泳"), 30)
        exs = ex_after(llm, i0, "今天学了游泳")
        streamed = [c for c in llm.chats_since(n0) if c["stream"]]
        bots = [r for r in fb.draft_lines(exs) if r[1] == "我（机器人）" and r[2].startswith("流式回复第")]
        check(streamed and len(bots) >= 2, "流式开着（请求带 stream=true）：机器人回的两句照样进了提炼稿（标「我（机器人）」）",
              (len(streamed), fb.draft_lines(exs)[:6]))
        doc_s = await qq.ask(P(LW), qq.private(LW, "/记忆 体检"), timeout=30)
        replies["体检（流式开着）"] = doc_s
        _s, dds = await bot.panel("doctor", params={"refresh": "1"})
        it_s = next((x for x in ((dds or {}).get("data") or {}).get("items") or [] if x.get("id") == "astrbot.streaming"), {})
        check(it_s.get("status") == "info" and "「流式输出」开着" in it_s.get("title", "") and ("条提示" in doc_s or "【提示】" in doc_s)
              and (it_s.get("go") or {}).get("kind") == "link" and it_s["go"].get("hash") == "/config",
              "体检里有流式的提示（「流式输出」开着：提示，面板体检明细里看，带「去改」：复制直达地址 + 点法；"
              "/记忆 体检 列最要紧的 2 条提示、其余只数个数）", (it_s, doc_s[-200:]))

        print(f"\n[W 会话开关：{'4.30 会话覆盖 disabled_plugins' if V430 else '4.29.4 sp 的 session_plugin_config'} 关掉本插件 → 那个会话不注入、不记]")
        await qq.ask(GK(G3), qq.group(G3, AMU, "以后别叫我阿木木了", at_bot=True))
        n0 = len(llm.chat_calls)
        await qq.ask(GK(G3), qq.group(G3, AMU, "在吗", at_bot=True))
        req = llm.last_chat(n0)
        check("别叫他「阿木木」" in req, "关之前：这个群里请求带着他的禁忌", req[-300:])
        umo = sg(G3)
        if V430:
            body = {"umo": umo, "rule_key": "config_overrides", "rule_value": {"disabled_plugins": [bot.pname]}}
        else:
            body = {"umo": umo, "rule_key": "session_plugin_config", "rule_value": {"enabled_plugins": [], "disabled_plugins": [bot.pname]}}
        s_, d = await bot.api("POST", "/api/v1/sessions/rules", json_body=body)
        check(s_ == 200 and isinstance(d, dict) and d.get("status") == "ok", f"后台接口关掉了这个会话的本插件（{body['rule_key']}）", (s_, str(d)[:300]))
        # 4.29.4：钩子开头的 hook_allows 按会话缓存 10 秒（按墙上时间算）。光 sleep(11) 不够：WSL2 校时会把墙上时间往回拨几秒
        # （实测一次 sleep 11 秒、墙上时间只走了 8.7 秒），所以再按墙上时间确认过了 11 秒
        t_off = time.time()
        await asyncio.sleep(11)
        while time.time() - t_off < 11:
            await asyncio.sleep(0.5)
        n0 = len(llm.chat_calls)
        await qq.ask(GK(G3), qq.group(G3, AMU, "在吗在吗", at_bot=True))
        req = llm.last_chat(n0)
        await qq.ask(GK(G3), qq.group(G3, AMU, "以后别叫我小木了", at_bot=True))
        await asyncio.sleep(7 * SLOW)
        g3 = [x.get("text") for x in bot.pend_lines(umo)]
        check(req and "# 记忆卫生" not in req and "阿木木" not in req, "关了以后：这个会话的请求里不注入（禁忌也不带）", req[-300:])
        check(not any("在吗在吗" in str(x) for x in g3) and not any("小木" == str(t.get("what")) for t in bot.mem_json().get("taboos") or []),
              "关了以后：这个会话不记（攒着的聊天里没有、也没记新的禁忌）", g3)
        if V430:
            _s, dd = await bot.panel("doctor", params={"force": "1"})
            its = ((dd or {}).get("data") or {}).get("items") or []
            check(any("单独关了本插件" in x.get("title", "") for x in its), "4.30：体检读得到会话覆盖（「群#xxxx 单独关了本插件」）",
                  [x.get("title") for x in its if x.get("group") == "开关"])

        # ═════════ Z 最后两条：Traceback、隐私守护 ═════════
        print("\n[Z 日志里没有本插件的 Traceback；隐私守护]")
        await asyncio.sleep(3)
        t = bot.log_text()
        check(not fb.our_tracebacks(t), "日志里没有本插件的 Traceback", fb.our_tracebacks(t)[:1])
        leak = {}
        hit = fb.leaks("\n".join(bot.our_lines(t)), NUMS, NAMES)
        if hit:
            leak["日志"] = (hit, [ln for ln in bot.our_lines(t) if fb.leaks(ln, NUMS, NAMES)][:3])
        for ep, params in (("state", None), ("list", {"status": "all"}), ("doctor", None), ("spend", None)):
            _s, d = await bot.panel(ep, params=params)
            h = fb.leaks(json.dumps(fb.strip_keys((d or {}).get("data")), ensure_ascii=False), NUMS, NAMES)
            if h:
                leak[ep] = h
        for k, v in replies.items():
            h = fb.leaks(v, NUMS, NAMES)
            if h:
                leak[k] = h
        check(not leak, "隐私守护：本插件的日志行、面板 state / list / doctor / spend 的默认返回、/记忆 体检 和群管指令的回复里，"
                        "测试用过的号码、群号、名字、群名一个都没有（只有 full=1 那次带原号）", leak)
        strays = bot.plugin_data_strays()
        check(not strays and (bot.data_dir() / "fishkit_mask_salt.txt").is_file(),
              "只写自己的目录（插件市场规则）：data/plugin_data 下除了本插件和测试里装的别的插件的目录，没有别的（不建 fatfish_common）；"
              "打码的盐在本插件自己的目录里", strays)
    finally:
        try:
            if qq is not None:
                await qq.close()
        except Exception:  # noqa: BLE001
            pass
        bot.close()
        await llm.stop()

    good = R.summary(f"AstrBot {AB_VER}")
    if KEEP or not good:
        print("AstrBot 目录留着：", bot.root)
    else:
        shutil.rmtree(bot.root, ignore_errors=True)
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    asyncio.run(main())
