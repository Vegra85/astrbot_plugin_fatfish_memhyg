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
  - 普通用户自己能看、能删：/记忆 我的、/记忆 删 <编号>、/记忆 全删
装了 LivingMemory：不另起一套，当它的卫生层（写入前洗一道；召回后按遗忘曲线，默认关）。

钩子顺序（都包了 try/except，出错只记日志）：
  每条消息（max-2）      认受保护的人用过的名字、防冒充、禁忌、（全记模式）记一行
  回话请求（30）         记这一句 → 想起几条 + 禁忌 + 系统核对 → 一段临时的（不进聊天记录、不改 system prompt）→ 攒够了提炼
  回话请求（-50）        装了 LivingMemory、开了「召回后按遗忘曲线」：它注入的那段按清晰度标 / 拿掉（它在默认优先级 0 注入）
  发完（-50）            记下机器人自己说的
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

from .modules.lm_mod import LMMod
from .modules.memory_mod import MemoryMod

PLUGIN_NAME = "astrbot_plugin_fatfish_memhyg"
VERSION = "0.1.0"
TAG = "[记忆卫生]"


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
        self.mem = MemoryMod(self)
        self.lm = LMMod(self)
        try:
            self._register_web()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 面板没注册上（不影响记忆）：{e!r}"[:200])

    async def initialize(self):
        try:
            self._start_loops()
            self.lm.check()
            mode = "当 LivingMemory 的卫生层" if self.lm.layer_active() else "单独用（自己记、自己想起来）"
            logger.info(f"{TAG} v{VERSION} 已启用：{mode}；存了 {len(self.mem.store.active())} 条在用的记忆、{len(self.mem.store.data['taboos'])} 条禁忌")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 启动时出错：{e!r}"[:200])

    def _start_loops(self):
        if self._closed or self._loops:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._loops = [loop.create_task(self._save_loop()), loop.create_task(self.mem.idle_loop()), loop.create_task(self._lm_loop())]

    async def _save_loop(self):
        while not self._closed:
            await asyncio.sleep(5)
            if self.mem.store.dirty:
                self.mem.store.save(force=True)

    async def _lm_loop(self):
        """LivingMemory 是后台慢慢初始化的，也可能被重载：隔一阵看一眼"""
        while not self._closed:
            await asyncio.sleep(30)
            self.lm.check()

    def save(self, force=False):
        if not self._closed:
            self.mem.store.save(force)

    async def terminate(self):
        """停用 / 重载 / 卸载：卸下 LivingMemory 上那一层、停掉后台任务、最后存一次，然后这个实例再也不写文件、不接面板。
        AstrBot 停用插件时不会注销面板接口 —— 不拿掉的话面板每 20 秒还会调到这个旧实例"""
        self._closed = True
        self.lm.uninstall()
        for t in self._loops + list(self.mem.tasks):
            t.cancel()
        self.mem.store.save(force=True)
        self.mem.store.closed = True
        try:
            apis = getattr(self.context, "registered_web_apis", None)
            if isinstance(apis, list):
                apis[:] = [a for a in apis if getattr(a[1], "__self__", None) is not self]
        except Exception:  # noqa: BLE001
            pass

    # ───────── 钩子 ─────────
    @filter.event_message_type(filter.EventMessageType.ALL, priority=sys.maxsize - 2)
    async def on_message(self, event: AstrMessageEvent):
        try:
            self.mem.on_message(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 收消息时出错：{e!r}"[:200])

    @filter.on_astrbot_loaded()
    async def on_loaded(self):
        """所有插件都加载完了：马上看一眼 LivingMemory（开机时可能比它先加载）"""
        try:
            self._start_loops()
            self.lm.check()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 加载完看 LivingMemory 时出错：{e!r}"[:200])

    @filter.on_llm_request(priority=30)
    async def on_llm_req(self, event: AstrMessageEvent, req: ProviderRequest):
        try:
            self._start_loops()
            await self.mem.on_llm_request(event, req)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 想起记忆 / 注入时出错（这一轮不带记忆）：{e!r}"[:200])

    @filter.on_llm_request(priority=-50)
    async def on_llm_req_late(self, event: AstrMessageEvent, req: ProviderRequest):
        try:
            self.lm.on_llm_request(event, req)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 看 LivingMemory 注入的那段时出错（原样不动）：{e!r}"[:200])

    @filter.after_message_sent(priority=-50)
    async def after_sent(self, event: AstrMessageEvent):
        try:
            self.mem.after_sent(event)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 记机器人说的话时出错：{e!r}"[:200])

    # ───────── 指令：自己看、自己删（总开关关着也能用：删自己的数据不该被关掉）─────────
    @filter.command_group("记忆")
    def memory_cmd(self):
        """看 / 删机器人记的你的事"""
        pass

    @memory_cmd.command("我的")
    async def cmd_mine(self, event: AstrMessageEvent):
        """看机器人记了我什么（带编号和清晰度）"""
        yield event.plain_result(self._safe(self.mem.cmd_mine, event))

    @memory_cmd.command("删")
    async def cmd_del(self, event: AstrMessageEvent, n: str = "", qq: str = ""):
        """删一条：/记忆 删 <编号>（管理员：/记忆 删 <编号> <QQ号>）"""
        yield event.plain_result(self._safe(self.mem.cmd_del, event, n, qq))

    @memory_cmd.command("全删")
    async def cmd_wipe(self, event: AstrMessageEvent, a: str = "", b: str = ""):
        """删我的全部（删前确认一次）；管理员：/记忆 全删 <QQ号>"""
        yield event.plain_result(self._safe(self.mem.cmd_wipe, event, a, b))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @memory_cmd.command("看")
    async def cmd_view(self, event: AstrMessageEvent, qq: str = ""):
        """（管理员）看机器人记了某人什么：/记忆 看 <QQ号>"""
        yield event.plain_result(self._safe(self.mem.cmd_view, event, qq))

    @staticmethod
    def _safe(fn, *a):
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 指令出错：{e!r}"[:200])
            return "（系统提示）出错了，没做成。"

    # ───────── 面板（AstrBot WebUI → 插件 → 打开页面）─────────
    def _register_web(self):
        try:
            if importlib.util.find_spec("astrbot.api.web") is None:  # 4.29 以后才有：老版本就不开面板
                return
        except Exception:  # noqa: BLE001
            return
        self.context.register_web_api(f"/{PLUGIN_NAME}/state", self.web_state, ["GET"], "记忆卫生：状态")
        self.context.register_web_api(f"/{PLUGIN_NAME}/action", self.web_action, ["POST"], "记忆卫生：钉住 / 忘掉 / 找回")

    def snapshot(self):
        d = self.mem.snapshot()
        d.update({"version": VERSION, "enabled": self.mem.on(), "standalone": self.mem.standalone(), "lm": self.lm.snapshot()})
        return d

    async def web_state(self):
        if self._closed:
            return {"status": "error", "message": "这个插件实例已经停了（停用 / 重载过）：刷新一下页面"}
        try:
            return {"status": "ok", "data": self.snapshot()}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 面板读状态出错：{e!r}"[:200])
            return {"status": "error", "message": "读状态出错了，看日志"}

    async def web_action(self):
        from astrbot.api.web import request

        if self._closed:
            return {"status": "error", "message": "这个插件实例已经停了（停用 / 重载过）：刷新一下页面"}
        try:
            body = await request.json({})
            body = body if isinstance(body, dict) else {}
            return self.mem.web_action(body)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 面板操作出错：{e!r}"[:200])
            return {"status": "error", "message": "出错了，没做成"}
