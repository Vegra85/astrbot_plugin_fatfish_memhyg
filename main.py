# -*- coding: utf-8 -*-
"""
鱼力max · 记忆卫生（AstrBot 插件）

像人一样记：会忘、会含糊、不乱记、装上就能用。
记忆插件都在拼「召回得准不准」，这个插件管「记进去的东西干不干净」：
  - 只记谁、什么时候、说了 / 做了什么；对人性格 / 态度的判断不记（提示词说一遍、代码再拦一道）
  - 「明天」「下周三」写成日期，推不准的标「约」；想起来时现算「11-12（后天）」「一周前说的」
  - 每条带出处（消息 id）和说话人（QQ 号只放字段里，正文里洗掉）；新说法取代旧的，旧的留着标「已改」
  - 冒充的人（名片像管理员 / 群主、号对不上）说的话标出来；他明说「别提 X / 别叫我 X」才记禁忌，在哪儿说的在哪儿生效
  - 遗忘曲线：会淡、会模糊；真被聊到就记得更牢
  - 普通用户自己能看、能删：/记忆 我的、/记忆 删 <编号>、/记忆 全删；本群群主、群管理员能看本群群友的、把它「忘掉」（面板能找回）
  - 日志、面板、事件记录、群里的指令回复不出现真实号码和群友名字（fishkit 打码：人#xxxx、群#xxxx、阿*）；存档照存原号
装了 LivingMemory：不另起一套，当它的卫生层（写入前洗一道；召回后按遗忘曲线，默认关）。

钩子顺序（都包了 try/except，出错只记日志）：
  每条消息（max-2）      撤回通知分流（撤回的话不记、记下的忘掉）；认受保护的人用过的名字、防冒充、禁忌、（全记模式）记一行。
                         不 stop_event、不改唤醒标记（别的插件照常看得到这条）
  每条消息（最低）       4.30 / 4.29.4：真人发的、找它的、没被拦的这一句先暂记 —— 机器人正在回时它会被并进那一轮，回话请求不会再来
  回话请求（30）         记这一句（暂记过的转正；按 event.message_str 记，别的插件改写过的 req.prompt 不用）→ 说话的这个人 + 想起几条 + 禁忌
                         + 系统核对 → 一段临时的「# 记忆卫生（系统记录…）」（不进聊天记录、不改 system prompt、不动 contexts）→ 攒够了提炼。
                         想起的那几条等他下一句没说不对才加强（memhyg-C2）
  回话请求（-50）        装了 LivingMemory、开了「召回后按遗忘曲线」：它注入的那段按清晰度标 / 拿掉（它在默认优先级 0 注入）
  模型回了（-50）        流式输出时（after_message_sent 可能不来）：按模型原文记下机器人说的
  发送前（最高）         存下模型这一条的原文（文转图 / TTS 以后链里只剩图、语音）；跟 send_message_to_user 发过的一样时就当发完了
  发完（-50）            记下机器人自己说的（AstrBot 的报错文案不算）；字是空的（文转图）也算它回过了这一轮
  有插件装上 / 卸下      on_plugin_loaded / on_plugin_unloaded（4.29.4、4.30 都有；拿不到就只靠 30 秒一次的轮询）：
                         是 LivingMemory → 立刻挂 / 立刻卸（它后台慢慢初始化：处理器还没好就隔 2 秒再看，最多一分钟）；
                         是让路表里的长期记忆插件 → 重新算要不要让路。停了的旧实例什么都不做
  平台加载完             on_platform_loaded（两版都有）：过几秒体检一次（开机 initialize 之后也跑一次），只把要处理 / 建议写进日志
  钩子开头都问 fk.hook_allows：4.29.4 上 WebUI「会话管理」按会话关了本插件只挡消息 handler，钩子照样跑；4.30 AstrBot 自己挡。
体检（第 8 批）：/记忆 体检（AstrBot 管理员哪里都能用；本群群主、群管理员在本群能用）、面板 doctor 接口、开机日志用同一份结构
（modules/checkup_mod.py 收集事实、core/checkup.py 判）；只读：不调模型、不改任何设置。
面板（第 9 批，统一做法四；v0.3.0 起照十.2 用共用的面板外壳 views/panel/fishkit_panel.js，照十一加了「这一阵」（先别记 N 小时）、
面板改配置（白名单）、体检每一条的「去改」）：五个接口 state / doctor / spend / list（GET）、
action（POST），数据和规矩在 modules/web_mod.py；这里只注册路由、读请求参数、挡停了的旧实例（一律回「停了」）、兜异常；
都只回 {status, data} 或 {status: error, message}。terminate 时把本实例的接口从 registered_web_apis 里拿掉。
页面 views/panel/index.html（不在 metadata 里声明，两个版本自动发现）。
处理函数的 docstring 只留一句给人看的话（AstrBot 的插件详情页、「管理行为」页原样显示它，统一做法十.4），开发备注写成 # 注释。
这个文件只注册钩子、分发；逻辑在 modules/（AstrBot 这一层）和 core/（不依赖 AstrBot，单测在 tests/）。
"""

import asyncio
import importlib.util
import os
import sys
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, StarTools

from . import fishkit as fk
from .core import checkup as CK
from .modules.checkup_mod import BOOT_DELAY, PLATFORM_DELAY, CheckupMod
from .modules.lm_mod import LMMod, lm_id
from .modules.memory_mod import CLOSED, MemoryMod, make_masker
from .modules.web_mod import WebError, WebMod

PLUGIN_NAME = "astrbot_plugin_fatfish_memhyg"
VERSION = "0.3.0"  # 不带 v（日志、体检、面板显示时前面加 v）；跟 metadata.yaml 的 version、CHANGELOG 第一节一样（契约检查、tests/test_docs.py 对）
TAG = "[记忆卫生]"
DISPLAY = "鱼力max · 记忆卫生"
# 体检、README「常见问题」、日志、指令回复里的「去哪改」用 fishkit 1.3.0 的位置表（统一做法十一.1：9 个插件同一张表、
# 两版 WebUI 上真有的叫法；core/checkup.py 不 import fishkit —— 单测把 core 当顶层包导入 —— 这里挂上）
CK.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema, plugin=PLUGIN_NAME, name=DISPLAY, astrbot=astrbot)


def _hook(name, **kw):
    """filter 上的钩子装饰器（能力检测）：两个版本都有的 on_plugin_loaded / on_plugin_unloaded，万一拿不到就不注册
    （只靠 30 秒一次的轮询，跟以前一样），插件照样能加载"""
    deco = getattr(filter, name, None)
    if not callable(deco):
        return lambda fn: fn
    return deco(**kw)


class FatfishMemHyg(Star):
    """鱼力max · 记忆卫生"""

    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        try:
            self.data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        except Exception:  # noqa: BLE001
            self.data_dir = Path(os.getcwd()) / "data" / "plugin_data" / PLUGIN_NAME
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._closed = False   # terminate 以后：这个实例什么都不做（面板轮询、定时器调到它也一样）
        self._loops = []
        self._kicks = set()    # LivingMemory 刚装上、处理器还没好：隔几秒再看的那几个任务（terminate 一起取消）
        self.web_ok = False    # 面板接口（astrbot.api.web）注册上了没有：体检用
        # 打码（人#xxxx / 群#xxxx）：盐只存本插件自己的数据目录（插件市场规则：只写 plugin_data/<本插件>/）
        self.masker = make_masker(self.data_dir)
        self.mem = MemoryMod(self)
        self.lm = LMMod(self)
        # 体检（第 8 批）：/记忆 体检、开机日志、面板 doctor 接口用同一份（只读：不调模型、不改设置）
        self.checkup = CheckupMod(self, plugin_name=PLUGIN_NAME, version=VERSION,
                                  plugin_hooks=callable(getattr(filter, "on_plugin_loaded", None)))
        # 面板（第 9 批）：state / doctor / spend / list / action 的数据和规矩
        self.web = WebMod(self, plugin_name=PLUGIN_NAME, version=VERSION)
        try:
            self._register_web()
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 面板没注册上（不影响记忆）：{e!r}", 200))

    async def initialize(self):
        try:
            # 日志兜底：本插件日志里 5 位以上的数字一律换成 [号]（逐处已经打过码，这是防漏网的；不设「排障显示原号」开关，要看原号用面板）
            fk.install_log_scrubber(PLUGIN_NAME)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.mem.host_caps()   # 开机探一遍 AstrBot 的能力（版本、运行中追加的规则、TextPart、面板接口…）存起来，体检用
        except Exception:  # noqa: BLE001
            pass
        try:
            self._start_loops()
            self.lm.check()
            self._kick_if_waiting()   # 它比本插件先加载、处理器还在后台初始化：隔 2 秒再看，不用等 30 秒
            if self.lm.layer_active():
                mode = "当 LivingMemory 的卫生层"
            elif self.lm.yielding():
                mode = "给别的长期记忆插件让路（只留禁忌、防冒充和用户自助）"
            else:
                mode = "单独用（自己记、自己想起来）"
            tzi = self.mem.tz_info()
            logger.info(f"{TAG} v{VERSION} 已启用：{mode}；存了 {fk.fmt_count(len(self.mem.store.active()))} 条在用的记忆、"
                        f"{fk.fmt_count(len(self.mem.store.data['taboos']))} 条禁忌；「明天」按{tzi['label']}换成日期")
            if tzi.get("warn"):   # 时区认不出 / 跟 AstrBot 自己的读法对不上：开机说一次（体检里也会写）
                logger.warning(fk.clip(f"{TAG} {tzi['warn']}", 200))
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 启动时出错：{e!r}", 200))
        try:
            # 开机体检：过两秒跑一次，只把错误 / 警告写进日志（冷启动时平台、模型还没加载：查不到的那几样记「查不了」，平台加载完会再跑）
            self.checkup.schedule("开机", delay=BOOT_DELAY, booting=True)
        except Exception:  # noqa: BLE001
            pass

    def _start_loops(self):
        if self._closed or self._loops:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._loops = [loop.create_task(self._save_loop()), loop.create_task(self.mem.idle_loop()), loop.create_task(self._lm_loop())]

    async def _save_loop(self):
        """每 5 秒：memory.json（内容变了就存；只改了清晰度最多 60 秒存一次）、pending.json（攒着的聊天）该存就存。
        序列化在事件循环里做，写文件放进线程（以前在事件循环里同步写整份存档：大群里每 5 秒卡一下，memhyg-22）"""
        while not self._closed:
            await asyncio.sleep(5)
            try:
                await self.mem.save_async()
            except Exception as e:  # noqa: BLE001
                logger.warning(fk.clip(f"{TAG} 存档循环出错：{e!r}", 200))

    async def _lm_loop(self):
        """LivingMemory 是后台慢慢初始化的，也可能被重载：隔一阵看一眼"""
        while not self._closed:
            await asyncio.sleep(30)
            self.lm.check()

    def save(self, force=False):
        if not self._closed:
            self.mem.store.save(force)

    async def terminate(self):
        """停用 / 重载 / 卸载：卸下 LivingMemory 上那一层、停掉后台任务、等线程里正在写的写完、两份存档（memory.json、pending.json）
        最后各存一次，然后这个实例再也不写文件、不接面板。
        AstrBot 停用插件时不会注销面板接口 —— 不拿掉的话面板每 20 秒还会调到这个旧实例"""
        self._closed = True
        self.lm.uninstall()
        for t in self._loops + list(self.mem.tasks) + list(self._kicks) + list(self.checkup.tasks):
            t.cancel()
        try:
            await self.mem.close()
        except Exception as e:  # noqa: BLE001  存不成也要停：再也不写
            logger.warning(fk.clip(f"{TAG} 停用时存档出错：{e!r}", 200))
            self.mem.store.closed = True
        try:
            apis = getattr(self.context, "registered_web_apis", None)
            if isinstance(apis, list):
                apis[:] = [a for a in apis if getattr(a[1], "__self__", None) is not self]
        except Exception:  # noqa: BLE001
            pass
        try:
            fk.remove_log_scrubber(PLUGIN_NAME)   # 热重载会新建实例（先停旧的、再起新的），不摘会越装越多
        except Exception:  # noqa: BLE001
            pass

    # ───────── 钩子 ─────────
    @filter.event_message_type(filter.EventMessageType.ALL, priority=sys.maxsize - 2)
    async def on_message(self, event: AstrMessageEvent):
        """收到消息时：认出改名片冒充管理员的、记下群友明说的禁忌，撤回的话不记。"""
        try:
            self.mem.on_message(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 收消息时出错：{e!r}", 200))

    @filter.event_message_type(filter.EventMessageType.ALL, priority=-sys.maxsize + 10)
    async def on_message_tail(self, event: AstrMessageEvent):
        """找它的这一句先记下（机器人正在回时被并进那一轮的也记得上）。"""
        # 插件都跑完了（排在活人感的收尾之后）：4.30 上先暂记「找它的」这一句（见 MemoryMod.on_message_tail）
        try:
            self.mem.on_message_tail(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 收尾时出错：{e!r}", 200))

    @filter.on_astrbot_loaded()
    async def on_loaded(self):
        """AstrBot 加载完时：看一眼装没装 LivingMemory。"""
        # 所有插件都加载完了：马上看一眼 LivingMemory（开机时可能比它先加载）
        try:
            self._start_loops()
            self.lm.check()
            self._kick_if_waiting()
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 加载完看 LivingMemory 时出错：{e!r}", 200))

    @_hook("on_plugin_loaded")
    async def on_star_loaded(self, metadata=None):
        """别的插件装上时：是 LivingMemory 就马上给它当卫生层，是别的长期记忆插件就重新看要不要停用重叠的那块。"""
        # 有插件装上 / 启用 / 重载完了（AstrBot 在它 initialize 之后调，参数是它的 metadata；本插件自己加载时也会来）：
        # 是 LivingMemory → 马上挂；它的处理器还在后台初始化 → 隔 2 秒再看、最多一分钟（30 秒的轮询照旧兜着）。
        # 是让路表里的长期记忆插件 → 马上重新算。停了的旧实例什么都不做
        if self._closed:
            return
        try:
            if self.lm.on_plugin_loaded(metadata):
                self._kick()
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 有插件装上时出错（30 秒后再看）：{e!r}", 200))

    @_hook("on_plugin_unloaded")
    async def on_star_unloaded(self, metadata=None):
        """别的插件卸下时：本插件跟着恢复自己记。"""
        # 有插件停用 / 卸载 / 重载（AstrBot 先调它的 terminate、再通知我们）：是 LivingMemory → 马上卸下我们那一层；
        # 是让路表里的 → 马上重新算（不再让路）。本插件自己停用时也会来一次：这时已经 _closed，什么都不做
        if self._closed:
            return
        try:
            self.lm.on_plugin_unloaded(metadata)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 有插件卸下时出错（30 秒后再看）：{e!r}", 200))

    @_hook("on_platform_loaded")
    async def on_platform_ready(self):
        """QQ 平台加载好以后做一次体检（只把要处理的写进日志）。"""
        # 平台加载完了（两版都有；每个平台来一次）：过几秒体检一次，只把要处理 / 建议写进日志（几个平台一起来只跑一次）
        if self._closed:
            return
        try:
            self.checkup.schedule("平台加载完", delay=PLATFORM_DELAY, booting=False)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 平台加载完体检时出错：{e!r}", 200))

    def _kick_if_waiting(self):
        if self.lm.waiting():
            self._kick()

    def _kick(self):
        """LivingMemory 刚装上、处理器还没初始化好：起一个任务隔几秒再看（同一时间只留一个）"""
        if self._closed or any(not t.done() for t in self._kicks):
            return
        try:
            t = asyncio.get_running_loop().create_task(self.lm.wait_ready())
        except RuntimeError:
            return
        self._kicks.add(t)
        t.add_done_callback(self._kicks.discard)

    @filter.on_llm_request(priority=30)
    async def on_llm_req(self, event: AstrMessageEvent, req: ProviderRequest):
        """要叫模型之前：记下这一句，把跟它有关的几条记忆、说话的这个人、禁忌告诉模型这一轮。"""
        try:
            if not await fk.hook_allows(self.context, event, PLUGIN_NAME):   # 这个会话里关了本插件（4.29.4 钩子照样会来）
                return
            self._start_loops()
            await self.mem.on_llm_request(event, req)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 想起记忆 / 注入时出错（这一轮不带记忆）：{e!r}", 200))

    @filter.on_llm_request(priority=-50)
    async def on_llm_req_late(self, event: AstrMessageEvent, req: ProviderRequest):
        """装着 LivingMemory 时：它带给模型的记忆里，群友说过别提的拿掉。"""
        # 开了「召回后按遗忘曲线」再按清晰度标出来 / 拿掉（lm_mod.on_llm_request）
        try:
            if not await fk.hook_allows(self.context, event, PLUGIN_NAME):
                return
            self.lm.on_llm_request(event, req)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 看 LivingMemory 注入的那段时出错（原样不动）：{e!r}", 200))

    @filter.on_llm_response(priority=-50)
    async def on_llm_resp(self, event: AstrMessageEvent, resp):
        """模型回完：开着流式输出时在这里记下机器人说的话。"""
        # 流式输出时 after_message_sent 可能不来：这里按模型原文记下机器人说的（非流式的照旧在 after_sent 里记）
        try:
            if not await fk.hook_allows(self.context, event, PLUGIN_NAME):
                return
            self.mem.on_llm_response(event, resp)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 记机器人说的话（流式）时出错：{e!r}", 200))

    @_hook("on_decorating_result", priority=sys.maxsize - 2)
    async def on_decorating(self, event: AstrMessageEvent):
        """发出去之前：先记下机器人这一条说了什么（变成图片、语音以后就读不出原文了）。"""
        # 发送前（尽量早，在文转图 / TTS / 合并转发之前）：把模型这一条的原文存下来（fk.snapshot_reply_text），after_sent 照样知道它说了什么；
        # 跟 send_message_to_user 发过的一样（after_message_sent 不会来）→ 这里就算发完了
        try:
            if not await fk.hook_allows(self.context, event, PLUGIN_NAME):
                return
            self.mem.on_decorating(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 发送前存原文时出错（照常发）：{e!r}", 200))

    @filter.after_message_sent(priority=-50)
    async def after_sent(self, event: AstrMessageEvent):
        """发完：记下机器人自己说的话（模型报错那句不算）。"""
        try:
            if not await fk.hook_allows(self.context, event, PLUGIN_NAME):
                return
            self.mem.after_sent(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 记机器人说的话时出错：{e!r}", 200))

    # ───────── 指令：自己看、自己删（总开关关着也能用：删自己的数据不该被关掉）─────────
    # 指人认四种：@ 他、引用他的消息、人#编码（回复里给的）、手打 QQ 号（老用法）。
    # 看 / 删别人的：AstrBot 管理员哪里都行（真删）；本群群主、群管理员只在本群、只管本群（删 = 「忘掉」，面板能找回）。
    # 权限在函数里判（只认 QQ 给的群身份和 AstrBot 管理员）：「看」以前挂的是 AstrBot 管理员才能用的过滤器
    @filter.command_group("记忆")
    def memory_cmd(self):
        """看 / 删机器人记的你的事"""
        pass

    @memory_cmd.command("我的")
    async def cmd_mine(self, event: AstrMessageEvent, page: str = ""):
        """看机器人记了你什么（带编号和清晰度）：/记忆 我的 [页码]"""
        # 私聊里装着 LivingMemory 时，末尾还有它记的你的私聊记忆（L 开头的编号）
        yield event.plain_result(await self._safe_async(self.mem.cmd_mine_async, event, page))

    @memory_cmd.command("删")
    async def cmd_del(self, event: AstrMessageEvent, n: str = "", qq: str = ""):
        """删一条：/记忆 删 <编号>；群主、群管理员能管本群别人的：/记忆 删 <编号> <@他>"""
        # LivingMemory 记的私聊记忆：/记忆 删 L<编号>（先回预览，2 分钟内带「确认」再发才归档）
        if lm_id(n) is not None:
            yield event.plain_result(await self._safe_async(self.lm.private_delete, event, n, qq))
            return
        yield event.plain_result(self._safe(self.mem.cmd_del, event, n, qq))

    @memory_cmd.command("全删")
    async def cmd_wipe(self, event: AstrMessageEvent, a: str = "", b: str = ""):
        """删掉机器人记的你的全部（先问一次）：/记忆 全删"""
        # 群主 / 群管理员、AstrBot 管理员：/记忆 全删 <@他 / 人#编码 / QQ号>
        yield event.plain_result(self._safe(self.mem.cmd_wipe, event, a, b))

    @memory_cmd.command("看")
    async def cmd_view(self, event: AstrMessageEvent, qq: str = "", page: str = ""):
        """看机器人记了某人什么（本群群主、群管理员、AstrBot 管理员）：/记忆 看 <@他> [页码]"""
        # 指人认四种：@ 他、引用他的消息、人#编码、QQ 号
        yield event.plain_result(self._safe(self.mem.cmd_view, event, qq, page))

    @memory_cmd.command("体检")
    async def cmd_checkup(self, event: AstrMessageEvent):
        """看本插件哪里没设好（只读、不花钱；群主、群管理员、AstrBot 管理员能用）"""
        # AstrBot 管理员哪里都能用；本群群主、群管理员在本群能用（只看全局项和本群的）。同一个群 30 秒内只回一次
        out = self._safe(self.checkup.cmd, event)
        if not out:   # 这个群 30 秒内回过了：这次不回，也别让 AstrBot 把这一句交给模型（只挡默认的那条链路，不 stop_event）
            try:
                event.should_call_llm(True)
            except Exception:  # noqa: BLE001
                pass
            return
        yield event.plain_result(out)

    @staticmethod
    def _safe(fn, *a):
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 指令出错：{e!r}", 200))
            return "（系统提示）出错了，没做成。"

    @staticmethod
    async def _safe_async(fn, *a):
        try:
            return await fn(*a)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 指令出错：{e!r}", 200))
            return "（系统提示）出错了，没做成。"

    # ───────── 面板（AstrBot WebUI → 插件 → 打开页面）─────────
    # 五个接口（统一做法四.2）：只回 {status, data} 或 {status: error, message}；停了的旧实例一律回「停了」（不碰数据、不写文件）
    WEB_ROUTES = (("state", "web_state", "GET", "记忆卫生：总览 + 记忆第一页"),
                  ("doctor", "web_doctor", "GET", "记忆卫生：体检明细"),
                  ("spend", "web_spend", "GET", "记忆卫生：花了多少"),
                  ("list", "web_list", "GET", "记忆卫生：记忆（分页搜索）"),
                  ("action", "web_action", "POST", "记忆卫生：钉住 / 忘掉 / 找回 / 改字 / 删禁忌 / 显示完整号码 / 重新体检 / "
                                                   "改配置（白名单）/ 这一阵（先别记）/ 这段别记"))

    def _register_web(self):
        try:
            if importlib.util.find_spec("astrbot.api.web") is None:  # 4.29 以后才有：老版本就不开面板
                return
        except Exception:  # noqa: BLE001
            return
        for name, fn, method, desc in self.WEB_ROUTES:
            self.context.register_web_api(f"/{PLUGIN_NAME}/{name}", getattr(self, fn), [method], desc)
        self.web_ok = True

    def snapshot(self, full=False):
        """面板总览的数据（state 接口、action 成功后回的都是它）：默认打码；full=True 才带原号码、原名（请求带 full=1）"""
        return self.web.state(full=full)

    @staticmethod
    def _query(key):
        """这次面板请求的参数（GET 的 query）；拿不到 → "" """
        try:
            from astrbot.api.web import request

            v = request.query.get(key)
            return "" if v is None else str(v)
        except Exception:  # noqa: BLE001
            return ""

    @classmethod
    def _query_on(cls, key):
        """这次面板请求带了 key=1 没有（full：「显示完整号码」开着；refresh / force：体检「重新检查」）"""
        return cls._query(key).strip().lower() in ("1", "true", "yes", "on")

    @classmethod
    def _want_full(cls):
        return cls._query_on("full")

    def _serve(self, fn, what):
        """GET 接口的统一套子：停了 →「停了」；参数不对 → 那句人话；别的出错 → 记日志、回一句「看日志」"""
        if self._closed:
            return dict(CLOSED)
        try:
            return {"status": "ok", "data": fn()}
        except WebError as e:
            return {"status": "error", "message": str(e)}
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 面板{what}出错：{e!r}", 200))
            return {"status": "error", "message": f"{what}出错了（看日志：WebUI 左侧「数据与日志」→「日志」）"}

    async def web_state(self):
        """总览（GET，面板 15 秒轮询一次）：记忆第一页 + 今天 + 禁忌 + 拦下的 + 最近一次带给模型的那段 + 体检汇总；带 full=1 才有原号"""
        return self._serve(lambda: self.snapshot(full=self._want_full()), "读状态")

    async def web_doctor(self):
        """状态块和「体检明细」（GET；结果缓存 60 秒，带 refresh=1（面板外壳的「重新检查」）/ force=1 重新查）：
        三.2 的结构 + headline（一句话状态）+ peers（同类插件），打码过；只读"""
        return self._serve(lambda: self.web.doctor(force=self._query_on("refresh") or self._query_on("force")), "体检")

    async def web_spend(self):
        """花了多少（GET）：今天 / 7 天 / 30 天，只有数字；brief 是状态块第二行最后那一项"""
        return self._serve(self.web.spend, "读花费")

    async def web_list(self):
        """记忆（GET）：status / q / page，每页 50 条；q 填完整号码也搜得到，返回里只有打码的（full=1 才带原号）"""
        return self._serve(lambda: self.web.list_page(self._query("status"), self._query("q"), self._query("page"),
                                                      full=self._want_full()), "读记忆")

    async def web_action(self):
        """写操作（POST {op, …}）：op 白名单、参数校验；删禁忌、「这段别记」先要确认码；配置只改白名单里的几项（save_config，不重载插件）"""
        if self._closed:
            return dict(CLOSED)
        try:
            from astrbot.api.web import request

            body = await request.json({})
        except Exception:  # noqa: BLE001
            return {"status": "error", "message": "参数不对：要是一个 JSON 对象（{op, …}）"}
        try:
            return self.web.action(body)
        except Exception as e:  # noqa: BLE001
            logger.warning(fk.clip(f"{TAG} 面板操作出错：{e!r}", 200))
            return {"status": "error", "message": "出错了，没做成（看日志：WebUI 左侧「数据与日志」→「日志」）"}
