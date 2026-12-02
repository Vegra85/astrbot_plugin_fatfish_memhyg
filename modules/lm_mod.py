# -*- coding: utf-8 -*-
"""装了 LivingMemory 时当它的卫生层（AstrBot 这一层；怎么挂、怎么核对在 core/lmhook.py，洗什么在 core/lmlayer.py）；
第 7 批起也管「和别的记忆插件一起装」：别的长期记忆插件（让路表 core/yields.py）检测到了提醒，配置成让路时只留禁忌、防冒充和用户自助。

开机、所有插件加载完、有插件装上 / 卸下（on_plugin_loaded / on_plugin_unloaded，main.py 转过来）、之后每 30 秒看一眼：
它装没装、开没开、版本对不对、记忆处理器初始化好了没有（它是后台慢慢初始化的）。
  - 写入前过滤（默认开）：挂在它的 process_conversation 上，它写库之前洗一道（第 7 批起用户档案的更新 profile_updates 也洗）；
  - 召回后按遗忘曲线（默认关）：这一轮请求里它注入的那段，模糊的标出来、想不起来的拿掉。只动这一轮的文字。
  - 禁忌（第 8 批，memhyg-C2，不看上一项开没开）：他在这个会话里明说过别提 / 别叫的词，它注入的那段里含这些词的条目（和档案那几行）拿掉；
    他明着问「还记得吗」时不挡（跟本插件自己想起来时一样）。注入格式认不出就原样不动。
    2.9 和 2.10 以后的条目头都认；运行时自检：看到它注入的那段里有「记忆 #」行、却一条都认不出（它又改版了）→
    状态改成「它的注入格式变了，没在做」（面板不再显示「开」），日志只记一次；它换了版本才重新试。只有档案、没有条目的那种块不算改版。
对不上（版本、签名、注入格式）就不挂，日志说一声、面板上写为什么；我们自己的提炼和想起事实照旧暂停（不跟它抢着记），
禁忌、防冒充、/记忆 指令照常。想让本插件自己记：插件卡片上的齿轮 →「还要调别的」选「和别的记忆插件一起装」→
「检测到 LivingMemory 怎么办」设成「不管它」（日志里的这句话由 fishkit 的位置表出：mem.where）。
版本分两档（memhyg-01④）：2.9.1 测过（在真 AstrBot 上跑过）；能挂的范围里别的版本「能挂但没测过」—— 照样挂，日志、面板带一句标注
（2.15.0 只读过代码、单测按它的结构测过，也算没测过：私聊记忆的列出和归档要改它的数据，先不开，lmhook.READ_ONLY）。
装上 / 卸下立刻重新看（memhyg-01⑤）：on_plugin_loaded 是它 → 马上看，处理器还没好就隔 2 秒再看、最多一分钟（main.py 起的那个任务）；
on_plugin_unloaded 是它 → 马上卸下我们那一层：AstrBot 先调它的 terminate、通知我们，过一会儿才把 activated 改成 False，
所以这个实例记下「这个实例刚卸下」（按对象 id 认），在它重新装上之前不再挂回去。30 秒一次的轮询照旧兜着。停了的旧实例什么都不做。
私聊记忆（memhyg-15）：私聊里 /记忆 我的 末尾列出它记的他的私聊记忆（前 10 条，号码打码，编号带 L）；/记忆 删 L<编号> 先回预览，
2 分钟内带「确认」再发才调它的 archive_memories（它自己的软删，管理员能在它的 WebUI 里恢复，audit 带 archived_by、reason）。
全部满足才开（private_caps）：版本在「测过」那一档、引擎的 list_memories_page / archive_memories 签名对得上、作用域是 legacy（按会话隔离）
或 session；只认 session_id 就是他自己私聊会话（unified_msg_origin「平台:FriendMessage:他的号」）的条；有一样对不上整块不显示。
只调它引擎的公开方法，不碰它的数据库文件。这是在本人明说之后改别的插件的数据（docs/详细说明.md 写明）。
写入前洗日期用的时区每次现取（self.p.mem.tz()：跟 AstrBot 走，见 memory_mod）；它注入那段里的写入时间仍按服务器本地时间解析
（lmlayer.parse_block 的 time.mktime：它就是按服务器本地时间写的，这样解析才对得上）。
别家机器人（guard.bot_ids、认 AI 认出来的）写入前不算说话人（memhyg-24）。LivingMemory 自己存的消息，撤回了本插件管不到（docs/详细说明.md 写明）。
第 5 批：写入前先去密钥 / 证件号 / 银行卡 / 邮箱（今天的 lm.secret），转述的评价也拿掉（lm.hearsay，算在 lm.dropped 里）。
别的长期记忆插件（memhyg-16，统一做法一.6）：只认装了并启用的（fk.find_installed）；配置 livingmemory.other_memory：
「只提醒」（默认）日志说一次；「只留禁忌、防冒充和用户自助」→ yielding()：本插件不提炼、不记攒着的聊天、不注入事实（跟 LivingMemory 模式一样），
禁忌、防冒充、/记忆 照常；对方停用 / 卸载以后自动恢复。只提醒、只让路，绝不去关、去改别的插件。
会话开关：main.py 的钩子开头问 fk.hook_allows（4.29.4 上按会话关了本插件，钩子照样会来）。"""

import asyncio
import json
import re
import sys
import time

from astrbot.api import logger

try:
    from astrbot.core.agent.message import TextPart
except Exception:  # pragma: no cover
    TextPart = None

from .. import fishkit as fk
from ..core import dates, lmhook, lmlayer, recall, text, yields
from ..core.conf import Sub, truthy

TAG = "[记忆卫生]"
FMT_CHANGED = "它带给模型的那段格式变了，没在做"
GONE_WHY = "刚停用 / 卸下了"
PRIVATE_N = 10           # /记忆 我的 里列 LivingMemory 私聊记忆的前几条
CONFIRM_SEC = 120        # /记忆 删 L<编号>：预览以后多少秒内带「确认」再发才归档
CALL_TIMEOUT = 10.0      # 调它引擎的方法最多等几秒
GONE_KEEP = 15.0         # 别的记忆插件刚卸下：这几秒里它在注册表里还标着「启用」，也当它不在（AstrBot 先通知、后改 activated）
READY_TRIES, READY_GAP = 30, 2.0   # LivingMemory 刚装上、处理器还没初始化好：隔 2 秒再看，最多一分钟
# 归档时带给它的审计字段（并进那条的 metadata；它的 WebUI 里看得到是谁、为什么归档的）
AUDIT = {"archived_by": "fatfish_memhyg", "reason": "本人要求", "archive_reason": "本人要求（鱼力max · 记忆卫生 /记忆 删）"}
_LID = re.compile(r"^[Ll](\d{1,12})$")


def _say(level, msg):
    """日志：5 位以上的连续数字先打掉（兜底过滤器之外再保险一道）；数量用 fk.fmt_count 写"""
    try:
        getattr(logger, level)(fk.scrub_digits(msg))
    except Exception:  # noqa: BLE001
        pass


def _warn(msg, n=200):
    _say("warning", fk.clip(msg, n))


def _md_names(md):
    """插件元数据 → 它的名字、目录名（刚卸下的那个按这几个排除）"""
    out = set()
    for k in ("name", "root_dir_name"):
        try:
            v = getattr(md, k, None)
        except Exception:  # noqa: BLE001
            v = None
        if v:
            out.add(str(v))
    return out


def lm_id(arg):
    """「L12」→ 12（LivingMemory 的记忆编号）；不是这个样子 → None"""
    m = _LID.match(str(arg or "").strip())
    return int(m.group(1)) if m else None


def _num(x, default=0.0):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if v == v else default


class LMMod:
    def __init__(self, plugin):
        self.p = plugin
        # alive：插件实例停了（停用 / 重载）就不算活着 —— 旧实例挂的那层变成透传，新实例来了直接接管
        self.hook = lmhook.WriteHook(self._clean, self._on_stats, lambda m: _warn(f"{TAG} {m}"), alive=lambda: not self.p._closed)
        self.md = None
        self.state = {"found": False, "why": "还没看", "version": "", "tier": "", "tier_why": "", "write": False, "write_why": "",
                      "recall": False, "recall_why": ""}
        self._last_log = None
        self._checked = 0.0
        self._fmt_bad = None      # 运行时自检认出「它这一版的注入格式我们认不出」的那个版本号：它换版本之前召回后那部分不做
        self._gone = None         # (元数据的 id, 插件实例的 id)：刚收到它的卸载通知（它重新装上之前不再挂回去）
        self.others = []          # 装着、开着的别的长期记忆插件（让路表里的那几条 + star：它的插件名）
        self._others_sig = None
        self._others_gone = {}    # 刚卸下的别的记忆插件：名字 → 到几点之前当它不在
        self.confirm = {}         # (谁, L 编号) → 到期时间（/记忆 删 L<编号> 的确认）

    def sub(self):
        return Sub(self.p.config, "livingmemory")

    def mode(self):
        m = str(self.sub().get("mode") or "auto")
        return m if m in ("auto", "ignore") else "auto"

    def other_mode(self):
        """装了别的长期记忆插件时：remind 只提醒（默认）/ guard_only 只留禁忌、防冒充和用户自助"""
        return yields.mode_of(self.sub().get("other_memory"))

    def layer_active(self):
        """装着、开着、没设成「不管它」→ 我们当它的卫生层（自己的提炼和想起事实暂停）"""
        if self.p._closed or self.mode() == "ignore" or not self.p.mem.on():
            return False
        if time.time() - self._checked > 30:
            self.check()
        return bool(self.state["found"])

    def yielding(self):
        """给别的长期记忆插件让路：配置成「只留禁忌、防冒充和用户自助」、而且真检测到了（装着并启用）→ 本插件不提炼、不注入事实"""
        if self.p._closed or not self.p.mem.on() or self.other_mode() != "guard_only":
            return False
        if time.time() - self._checked > 30:
            self.check()
        return bool(self.others)

    # ───────── 看一眼、挂 / 卸 ─────────
    def installed(self):
        """LivingMemory 装着、开着没有（不管我们设没设「不管它」：它自己照样在记）"""
        try:
            md = lmhook.find(self.p.context)[0]
        except Exception:  # noqa: BLE001
            return False
        return md is not None and not self._is_gone(md)

    def _is_gone(self, md):
        """这个元数据 / 插件实例是不是刚收到卸载通知的那个（AstrBot 先通知、后改 activated，这几下里它还标着「启用」）"""
        g = self._gone
        return g is not None and id(md) == g[0] and id(getattr(md, "star_cls", None)) == g[1]

    def check(self, exclude=()):
        if self.p._closed:  # 停了的实例什么都不做（面板轮询、定时器调到旧实例也一样）
            return
        self._checked = time.time()
        try:
            self._check()
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 看 LivingMemory 时出错（不挂，不影响它）：{e!r}")
            self.hook.uninstall()
            self.state.update(write=False, write_why="出错了", recall=False)
        try:
            self.check_others(exclude)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 看别的记忆插件时出错（这次不让路）：{e!r}")
            self.others = []

    def _check(self):
        md, why = lmhook.find(self.p.context)
        if md is not None and self._is_gone(md):
            md, why = None, GONE_WHY
        st = self.state
        if md is None or self.mode() == "ignore" or not self.p.mem.on():
            self.hook.uninstall()
            st.update(found=False, why=why if md is None else ("设成了不管它" if self.mode() == "ignore" else "本插件的「开启」关着"),
                      version=str(getattr(md, "version", "") or "") if md else "", tier="", tier_why="",
                      write=False, write_why="", recall=False, recall_why="")
            self._log()
            return
        self.md = md
        ver = str(getattr(md, "version", "") or "")
        if self._fmt_bad is not None and self._fmt_bad != ver:
            self._fmt_bad = None   # 它换了版本：召回后的格式重新试
        tier, twhy = lmhook.version_tier(ver)
        st.update(found=True, why="", version=ver, tier=tier, tier_why=twhy)
        ok, vwhy = lmhook.version_ok(ver)
        c = self.sub()
        if not truthy(c.get("write_filter"), True):
            self.hook.uninstall()
            st.update(write=False, write_why="配置里关了")
        elif not ok:
            self.hook.uninstall()
            st.update(write=False, write_why=vwhy)
        else:
            done, wwhy = self.hook.install(lmhook.processor_of(md))
            st.update(write=done, write_why=wwhy)
        if not truthy(c.get("recall_fade"), False):
            st.update(recall=False, recall_why="配置里没开（默认关）")
        elif not ok:
            st.update(recall=False, recall_why=vwhy)
        elif self._fmt_bad == ver:
            st.update(recall=False, recall_why=FMT_CHANGED)
        else:
            rok, rwhy = lmhook.recall_format_ok(md, sys.modules)
            st.update(recall=rok, recall_why=rwhy)
        self._log()

    def _log(self):
        st = self.state
        sig = (st["found"], st["version"], st["write"], st["write_why"], st["recall"], st["recall_why"])
        if sig == self._last_log:
            return
        first = self._last_log is None
        self._last_log = sig
        if not st["found"]:
            if not first:
                _say("info", f"{TAG} LivingMemory 没在用了（{st['why']}）：本插件自己记、自己想起来")
            return
        if st["write"]:
            w = "写入前过滤：挂上了"
        elif st["write_why"] == lmhook.NOT_READY:   # 它是后台慢慢初始化的：过几秒就好（装上时隔 2 秒再看，30 秒的轮询也兜着）
            w = "写入前过滤：等它初始化好就挂（它是后台慢慢初始化的）"
        else:
            w = (f"写入前过滤：没挂（{st['write_why']}；本插件自己的提炼照样暂停，不两套一起记 —— "
                 f"想让本插件自己记：{self.p.mem.where('plugin:livingmemory.mode')}设成「不管它」）")
        r = "召回后按遗忘曲线：开" if st["recall"] else f"召回后按遗忘曲线：不做（{st['recall_why']}）"
        note = f"（{st['tier_why']}）" if st.get("tier") == "untested" and st.get("tier_why") else ""
        lv = "warning" if st["recall_why"] == FMT_CHANGED else "info"
        _say(lv, f"{TAG} 检测到 LivingMemory {st['version']}：当它的卫生层 —— {w}；{r}。本插件自己的提炼和想起事实暂停（不跟它抢着记），"
                 f"禁忌、防冒充、/记忆 照常" + note)

    def uninstall(self):
        """插件停用 / 重载：卸下，以后这个实例再也不挂"""
        try:
            self.hook.close()
        except Exception:  # noqa: BLE001
            pass

    # ───────── 有插件装上 / 卸下（main.py 的 on_plugin_loaded / on_plugin_unloaded 转过来；两个版本都有这两个钩子）─────────
    def on_plugin_loaded(self, md):
        """有插件装上 / 启用 / 重载完了（AstrBot 在它 initialize 之后调；本插件自己加载时也会来一次）：马上重新看一眼。
        → True：是 LivingMemory、它的处理器还没初始化好（main.py 接着起 wait_ready 隔几秒再看）。停了的旧实例什么都不做"""
        if self.p._closed or md is None:
            return False
        names = _md_names(md)
        for n in names:
            self._others_gone.pop(n, None)
        is_lm = lmhook.NAME in names
        if is_lm:
            self._gone = None
        self.check()
        return is_lm and self.waiting()

    def waiting(self):
        """它装着、开着，处理器还在后台初始化：写入前过滤等它好了就挂（main.py 隔 2 秒再看一眼）"""
        st = self.state
        return bool(st.get("found")) and not st.get("write") and st.get("write_why") == lmhook.NOT_READY

    def on_plugin_unloaded(self, md):
        """有插件停用 / 卸载 / 重载（AstrBot 先调它的 terminate、再通知我们；这时它在注册表里还标着「启用」）：
        是 LivingMemory → 马上卸下我们那一层（它重新装上之前这个实例不再挂回去）；是让路表里的 → 马上重新算（这几秒里当它不在）"""
        if self.p._closed or md is None:
            return
        names = _md_names(md)
        if lmhook.NAME in names:
            self._gone = (id(md), id(getattr(md, "star_cls", None)))
        until = time.time() + GONE_KEEP
        for n in names:
            if n != lmhook.NAME:
                self._others_gone[n] = until
        self.check(exclude=names)

    async def wait_ready(self, tries=READY_TRIES, gap=READY_GAP):
        """LivingMemory 刚装上、处理器还在后台初始化：隔 gap 秒再看一眼，挂上了 / 不再是「还没初始化好」就停（最多 tries 次）"""
        for _ in range(max(1, int(tries))):
            await asyncio.sleep(gap)
            if self.p._closed:
                return False
            self.check()
            if not self.waiting():
                return bool(self.state.get("write"))
        return False

    # ───────── 别的长期记忆插件（memhyg-16，让路表 core/yields.py）─────────
    def check_others(self, exclude=()):
        """让路表里装了并启用的有哪些（fk.find_installed：只认 activated 的；exclude / 刚卸下的不算）→ self.others；变了才写日志"""
        mode = self.other_mode()
        if self.p._closed:
            return
        ctx = getattr(self.p, "context", None)
        now = time.time()
        for n in [n for n, t in self._others_gone.items() if t <= now]:
            self._others_gone.pop(n, None)
        skip = set(exclude or ()) | set(self._others_gone)
        found = []
        for e in yields.TABLE:
            hits = [n for n in fk.find_installed(ctx, [e["key"]]) if n not in skip]
            if hits:
                x = dict(e)
                x["star"] = hits[0]
                found.append(x)
        self.others = found
        self._log_others(mode)

    def _log_others(self, mode):
        """检测到的那几个（或者配置的档）变了才说一次：只提醒 → 两套一起注入、一起花钱，去哪关；让路 → 本插件停了哪几样、留了哪几样"""
        keys = tuple(e["key"] for e in self.others)
        sig = (keys, mode)
        prev, self._others_sig = self._others_sig, sig
        if sig == prev or (keys and not self.p.mem.on()):
            return
        if not keys:
            if prev is not None and prev[0]:
                _say("info", f"{TAG} 别的长期记忆插件不在了（停用 / 卸载了）"
                             + ("：本插件不再让路，恢复自己记、自己想起来" if mode == "guard_only" else ""))
            return
        names = yields.names_text(self.others)
        if mode == "guard_only":
            msg = (f"检测到别的长期记忆插件：{names}。按配置让路：本插件不提炼、不注入记得的事实（攒着的聊天也不记），"
                   f"只留{yields.KEEP}；它停用 / 卸载以后自动恢复。本插件不会去关、去改它")
        else:
            offs = "；".join(f"{e['name']}：{e['off']}" for e in self.others[:4])
            msg = (f"检测到别的长期记忆插件：{names}。两套长期记忆会一起注入、一起提炼（一起花钱）。想只留一套：去它那边关（{offs}），"
                   f"或者{self.p.mem.where('plugin:livingmemory.other_memory')}设成「只留禁忌、防冒充、自助」。本插件不会去关、去改它")
        _say("info", f"{TAG} {msg}")

    # ───────── 写入前 ─────────
    def _clean(self, res, messages):
        """别家机器人（guard.bot_ids、认 AI 认出来的，memhyg-24）不算说话人：只有一个真人在说时才给没写是谁的那句补上他的名字"""
        return lmlayer.clean_result(res, messages, self.p.mem.tz(), bot_ids=self.p.mem.bot_set())

    def _on_stats(self, st):
        store = self.p.mem.store
        for k in ("dropped", "hearsay", "qq", "secret", "dates", "speaker", "profile_dropped"):
            if st.get(k):
                store.bump(k, int(st[k]), sub="lm")
        store.bump("cleaned", 1, sub="lm")
        c = fk.fmt_count
        bits = [(f"拿掉判断 {c(st['dropped'])} 句" + (f"（其中转述 {c(st['hearsay'])} 句）" if st.get("hearsay") else "")) if st.get("dropped") else "",
                f"用户档案的更新拦下 {c(st['profile_dropped'])} 条（判断、像指令的）" if st.get("profile_dropped") else "",
                f"洗掉号码 {c(st['qq'])} 处" if st.get("qq") else "",
                f"去掉密钥 / 证件号 {c(st['secret'])} 处" if st.get("secret") else "",
                f"日期改写 {c(st['dates'])} 处" if st.get("dates") else "", f"补说话人 {c(st['speaker'])} 条" if st.get("speaker") else ""]
        bits = [b for b in bits if b]
        if bits:
            msg = "LivingMemory 写入前洗了一道：" + "、".join(bits) + ("（整条都是判断，退回只洗号码 / 日期 / 密钥）" if st.get("fallback") else "")
            _say("info", f"{TAG} {msg}")
            store.event(msg)
        self.p.save()

    # ───────── 召回后 ─────────
    def _taboo_terms(self, event, query):
        """他在这个会话里明说过别提 / 别叫的词（第 8 批，memhyg-C2）：它注入的那段里含这些词的条目拿掉。
        guard.taboo 关了、他明着问「还记得吗」→ 不挡（跟本插件自己想起来时一样）"""
        if not truthy(self.p.mem.sub("guard").get("taboo"), True) or recall.asking(query):
            return []
        try:
            uid = str(event.get_sender_id() or "")
            return recall.taboo_terms(self.p.mem.store.taboos_of(uid, event.unified_msg_origin)) if uid else []
        except Exception:  # noqa: BLE001
            return []

    def on_llm_request(self, event, req):
        """它这一轮注入的那段：① 他明说过别提 / 别叫的（禁忌）→ 含这些词的条目拿掉（不看「召回后按遗忘曲线」开没开，
        只要它的注入格式认得）；② 开了「召回后按遗忘曲线」→ 模糊的标出来、想不起来的拿掉。只动这一轮的文字"""
        if self.p._closed or not self.layer_active() or TextPart is None:
            return
        parts = getattr(req, "extra_user_content_parts", None)
        if not parts:
            return
        # 他这一轮自己说的（别的插件改写过的 req.prompt 不用：天使之心会把它换成多人对话稿，别人的「还记得…吗」会把他的禁忌放开）
        query = self.p.mem.own_words(event, req)
        terms = self._taboo_terms(event, query)
        fade = bool(self.state.get("recall"))
        if not terms and not fade:
            return
        if terms and not fade and self._fmt_bad is not None and self._fmt_bad == self.state.get("version"):
            terms = []   # 它这一版的格式我们认不出（运行时自检过）：原样不动
        seen = self.p.mem.store.data.setdefault("lm_seen", {})
        cv = self.p.mem.curve()
        now = time.time()
        touched = False   # seen 真变了（有一条真被聊到、加强了 / 清掉了老的）才标脏（memhyg-22：以前每轮都标，5 秒就重写一遍存档）
        for i in range(len(parts) - 1, -1, -1):
            part = parts[i]
            t = getattr(part, "text", None)
            if not isinstance(t, str) or lmlayer.HEADER not in t or not getattr(part, "_no_save", False):
                continue
            if terms:
                t2, n_tb = lmlayer.taboo_block(t, terms)
                if t2 is not None and n_tb:
                    self.p.mem.store.bump("taboo_hidden", n_tb, sub="lm", soft=True)
                    _say("info", f"{TAG} LivingMemory 注入的那段：他明说过别提 / 别叫的，拿掉了 {fk.fmt_count(n_tb)} 条 / 行")
                    parts[i] = TextPart(text=t2).mark_as_temp()
                    t = t2
            if not fade:
                continue
            new, st = lmlayer.fade_block(t, cv, seen, query, now)
            if new is None:
                if lmlayer.entry_lines(t):   # 有「记忆 #」行、却一条都认不出：它改版了（原样不动，状态改成没在做）
                    self._format_changed()
                    break
                continue   # 只有档案、没有条目（或者别人的段落）：不算改版
            if st.get("reinforced"):
                touched = True
            if new == "":
                parts.pop(i)
            elif new != t:
                parts[i] = TextPart(text=new).mark_as_temp()
            if st.get("fuzzy") or st.get("faint_dropped") or st.get("faint_kept"):
                c = fk.fmt_count
                _say(
                    "info",
                    f"{TAG} LivingMemory 想起来的 {c(sum(st.get(k, 0) for k in ('clear', 'fuzzy', 'faint_kept')) + st.get('faint_dropped', 0))} 条："
                    f"清楚 {c(st.get('clear', 0))}、记得不太清 {c(st.get('fuzzy', 0))}、想不起来拿掉 {c(st.get('faint_dropped', 0))}",
                )
                self.p.mem.store.bump("faded", st.get("faint_dropped", 0), sub="lm", soft=True)   # 只是个统计：跟清晰度一样最多 60 秒存一次
        if len(seen) > 2000:  # 只留最近想起过的
            for k in sorted(seen, key=lambda k: float(seen[k].get("lr") or 0))[: len(seen) - 2000]:
                seen.pop(k, None)
            touched = True
        if touched:
            self.p.mem.store.mark_soft()   # 只改了清晰度：最多 60 秒存一次，terminate 一定存

    def _format_changed(self):
        """运行时自检：它注入的条目头我们一条都认不出了 → 这一版召回后那部分不做（面板写「它的注入格式变了，没在做」），日志记一次"""
        if self.state.get("recall_why") == FMT_CHANGED:
            return
        self._fmt_bad = self.state.get("version") or ""
        self.state.update(recall=False, recall_why=FMT_CHANGED)
        self._log()

    # ───────── LivingMemory 里他自己的私聊记忆（memhyg-15）─────────
    def private_caps(self):
        """能不能给本人看 / 归档它记的私聊记忆 → (能不能, 为什么)。全部满足才开：它装着、开着（设成「不管它」也算：它自己照样在记）、
        版本在「测过」那一档、引擎的 list_memories_page / archive_memories 签名对得上、作用域是 legacy（按会话隔离）或 session"""
        if self.p._closed:
            return False, "本插件这个实例已经停了"
        try:
            md, why = lmhook.find(self.p.context)
        except Exception:  # noqa: BLE001
            return False, "查不到它"
        if md is None or self._is_gone(md):
            return False, why or GONE_WHY
        ver = str(getattr(md, "version", "") or "")
        tier, twhy = lmhook.version_tier(ver)
        if tier == "out":
            return False, twhy
        if tier != "tested":
            return False, f"它的版本 {ver} 没实测过，这一块先不开"
        ok, why = lmhook.engine_ok(lmhook.engine_of(md))
        if not ok:
            return False, why
        return lmhook.private_scope_ok(md)

    @staticmethod
    def _private_umo(event):
        """他自己的私聊会话（unified_msg_origin「平台:FriendMessage:他的号」）；群里 / 对不上本人 → "" """
        if fk.group_id_of(event):
            return ""
        umo = fk.umo_of(event)
        p = fk.parse_umo(umo)
        me = fk.sender_id_of(event)
        return umo if p["type"] == "private" and me and fk.norm_id(p["user_id"]) == me else ""

    def private_ok(self, event):
        """这条消息里能不能用：私聊、是他自己的私聊会话 + private_caps"""
        if not self._private_umo(event):
            return False, "只在跟机器人的私聊里能看、能删"
        return self.private_caps()

    def _engine(self):
        try:
            return lmhook.engine_of(lmhook.find(self.p.context)[0])
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _rows(res, umo):
        """list_memories_page 的结果 → 这个会话的、在用的条 [{id, text, meta, t}]（它的 metadata 是 JSON 字符串）"""
        items = res.get("items") if isinstance(res, dict) else None
        out = []
        for it in items or ():
            if not isinstance(it, dict):
                continue
            meta = it.get("metadata")
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except ValueError:
                    meta = {}
            if not isinstance(meta, dict):
                meta = {}
            if meta.get("session_id") != umo or str(meta.get("status") or "active") != "active":
                continue   # 不是他私聊会话的、已经归档的：不给看、不让删
            try:
                mid = int(it.get("id"))
            except (TypeError, ValueError):
                continue
            out.append({"id": mid, "text": str(it.get("text") or ""), "meta": meta, "t": _num(meta.get("create_time"))})
        return out

    async def _list(self, engine, umo, *, page=1, size=PRIVATE_N, keyword=None):
        kw = {"session_id": umo, "status": "active", "page": page, "page_size": size}
        if keyword is not None:
            kw["keyword"] = keyword
        return await asyncio.wait_for(engine.list_memories_page(**kw), CALL_TIMEOUT)

    async def _find_item(self, engine, umo, mid):
        """按编号找他私聊会话里在用的那一条（只用它的分页列表：能按关键词筛就按编号筛，不能就一页页翻，最多 20 页）"""
        ps = lmhook._params(engine.list_memories_page) or {}
        if "keyword" in ps:
            res = await self._list(engine, umo, size=50, keyword=str(mid))
            return next((r for r in self._rows(res, umo) if r["id"] == mid), None)
        for page in range(1, 21):
            res = await self._list(engine, umo, page=page, size=50)
            hit = next((r for r in self._rows(res, umo) if r["id"] == mid), None)
            if hit is not None or not (isinstance(res, dict) and res.get("has_more")):
                return hit
        return None

    @staticmethod
    def _show(t, n=60):
        """给他本人看的一条：去密钥 / 证件号、5 位以上的数字打掉（号码打码）、截短"""
        return fk.clip(text.redact(t), n)

    async def private_section(self, event, now=None):
        """/记忆 我的（私聊）末尾那一节 → 文字 / ""（不能用、读出错：整块不显示）"""
        umo = self._private_umo(event)
        if not umo or not self.private_caps()[0]:
            return ""
        engine = self._engine()
        try:
            res = await self._list(engine, umo)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 读 LivingMemory 的私聊记忆出错（这一节不显示）：{e!r}")
            return ""
        rows = self._rows(res, umo)
        items = res.get("items") if isinstance(res, dict) else None
        total = len(rows)
        if isinstance(items, list) and len(rows) == len(items):   # 它给的条都是这个会话的：总数照它说的
            try:
                total = max(total, int(res.get("total") or 0))
            except (TypeError, ValueError):
                pass
        if not rows:
            return "LivingMemory 里你的私聊记忆：0 条（它还没总结过跟你的私聊）。"
        now = time.time() if now is None else float(now)
        tz = self.p.mem.tz(now)
        head = f"LivingMemory 里你的私聊记忆 {fk.fmt_count(total)} 条" + (f"，下面是最近的 {len(rows)} 条" if total > len(rows) else "") + \
            "（L 开头的是它的编号）："
        out = [head]
        for r in rows[:PRIVATE_N]:
            when = dates.ago(r["t"], now, tz).replace("说的", "记的") if r["t"] > 0 else ""
            out.append(f"L{r['id']} {self._show(r['text'])}" + (f" · {when}" if when else ""))
        out.append(f"归档一条：/记忆 删 L<编号>（比如 /记忆 删 L{rows[0]['id']}；归档是它自己的软删：以后不再想起，管理员能在它的 WebUI 里恢复）")
        return "\n".join(out)

    async def private_delete(self, event, arg, extra=()):
        """/记忆 删 L<编号>：只能删他自己私聊会话里的；先回预览（会动哪一条），2 分钟内带「确认」再发才调它的 archive_memories"""
        mid = lm_id(arg)
        if mid is None:
            return "（系统提示）用法：/记忆 删 L<编号>（L 开头的编号在私聊里发 /记忆 我的 看）"
        toks = [str(x or "").strip() for x in (extra if isinstance(extra, (list, tuple)) else [extra])]
        sure = "确认" in toks or "确认" in str(getattr(event, "message_str", "") or "").split()
        if [t for t in toks if t and t != "确认"]:
            return "（系统提示）LivingMemory 里的私聊记忆只能本人在私聊里删（不能指别人）。"
        if not self._private_umo(event):
            return "（系统提示）LivingMemory 记的私聊记忆只能在私聊里删：私聊机器人发 /记忆 我的 看 L 开头的编号。"
        ok, why = self.private_caps()
        if not ok:
            return f"（系统提示）现在删不了 LivingMemory 记的（{why}）；要删请管理员用它自己的指令（/lmem）或者它的 WebUI。"
        engine, umo, me = self._engine(), fk.umo_of(event), fk.sender_id_of(event)
        try:
            item = await self._find_item(engine, umo, mid)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 查 LivingMemory 的私聊记忆出错（这次没删）：{e!r}")
            return "（系统提示）LivingMemory 那边出错了，这次没删；过一会儿再试。"
        key = (me, mid)
        now = time.time()
        for k in [k for k, t in self.confirm.items() if t < now]:
            self.confirm.pop(k, None)
        if item is None:
            self.confirm.pop(key, None)
            return f"（系统提示）没有 L{mid}（或者不是你私聊里的、已经归档过了）。先发 /记忆 我的 看编号。"
        if not sure or self.confirm.get(key, 0) < now:
            self.confirm[key] = now + CONFIRM_SEC
            return (f"（系统提示）要把 LivingMemory 记的 L{mid}「{self._show(item['text'], 40)}」归档吗？归档是它自己的软删："
                    f"以后不再想起，管理员能在它的 WebUI 里恢复。确认就在 2 分钟内发「/记忆 删 L{mid} 确认」。")
        self.confirm.pop(key, None)
        try:
            n = await asyncio.wait_for(engine.archive_memories([mid], audit=dict(AUDIT)), CALL_TIMEOUT)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 归档 LivingMemory 的私聊记忆出错：{e!r}")
            return "（系统提示）LivingMemory 那边出错了，这次没归档；过一会儿再试。"
        if not n:
            return f"（系统提示）L{mid} 没归档成（它说这条已经归档过了，或者不在了）。"
        try:
            self.p.mem._audit(me, "本人", "归档了 LivingMemory 里自己的 1 条私聊记忆（它自己的软删，管理员能在它的 WebUI 里恢复）")
            self.p.save(force=True)
        except Exception:  # noqa: BLE001
            pass
        return f"（系统提示）归档了 L{mid}：以后它不会再想起（管理员能在 LivingMemory 的 WebUI 里恢复）。"

    def snapshot(self):
        st = dict(self.state)
        st["mode"] = self.mode()
        st["active"] = self.layer_active()
        st["errors"] = self.hook.errors
        st["write_on"] = truthy(self.sub().get("write_filter"), True)
        st["recall_on"] = truthy(self.sub().get("recall_fade"), False)
        st["installed"] = self.installed()
        pok, pwhy = self.private_caps() if st["installed"] else (False, "没装 / 没启用")
        st["private"] = {"ok": pok, "why": pwhy}
        # 别的长期记忆插件（第 9 批面板显示用）：只有插件名和让路表里的话，不带号码
        st["other_mode"] = self.other_mode()
        st["yielding"] = self.yielding()
        st["others"] = [{"key": e["key"], "name": e["name"], "why": e["why"], "off": e["off"], "parts": yields.parts_text(e)}
                        for e in self.others]
        return st
