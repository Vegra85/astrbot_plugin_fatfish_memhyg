# -*- coding: utf-8 -*-
"""装了 LivingMemory 时当它的卫生层（AstrBot 这一层；怎么挂、怎么核对在 core/lmhook.py，洗什么在 core/lmlayer.py）。

开机、所有插件加载完、之后每 30 秒看一眼：它装没装、开没开、版本对不对、记忆处理器初始化好了没有（它是后台慢慢初始化的）。
  - 写入前过滤（默认开）：挂在它的 process_conversation 上，它写库之前洗一道；
  - 召回后按遗忘曲线（默认关）：这一轮请求里它注入的那段，模糊的标出来、想不起来的拿掉。只动这一轮的文字。
对不上（版本、签名、注入格式）就不挂，日志说一声、面板上写为什么；我们自己的提炼和想起事实照旧暂停（不跟它抢着记），
禁忌、防冒充、/记忆 指令照常。想让本插件自己记：配置 → LivingMemory → 设成「不管它」。"""

import sys
import time

from astrbot.api import logger

try:
    from astrbot.core.agent.message import TextPart
except Exception:  # pragma: no cover
    TextPart = None

from ..core import lmhook, lmlayer
from ..core.conf import Sub, truthy

TAG = "[记忆卫生]"


class LMMod:
    def __init__(self, plugin):
        self.p = plugin
        # alive：插件实例停了（停用 / 重载）就不算活着 —— 旧实例挂的那层变成透传，新实例来了直接接管
        self.hook = lmhook.WriteHook(self._clean, self._on_stats, lambda m: logger.warning(f"{TAG} {m}"), alive=lambda: not self.p._closed)
        self.md = None
        self.state = {"found": False, "why": "还没看", "version": "", "write": False, "write_why": "", "recall": False, "recall_why": ""}
        self._last_log = None
        self._checked = 0.0

    def sub(self):
        return Sub(self.p.config, "livingmemory")

    def mode(self):
        m = str(self.sub().get("mode") or "auto")
        return m if m in ("auto", "ignore") else "auto"

    def layer_active(self):
        """装着、开着、没设成「不管它」→ 我们当它的卫生层（自己的提炼和想起事实暂停）"""
        if self.p._closed or self.mode() == "ignore" or not self.p.mem.on():
            return False
        if time.time() - self._checked > 30:
            self.check()
        return bool(self.state["found"])

    # ───────── 看一眼、挂 / 卸 ─────────
    def installed(self):
        """LivingMemory 装着、开着没有（不管我们设没设「不管它」：它自己照样在记）"""
        try:
            return lmhook.find(self.p.context)[0] is not None
        except Exception:  # noqa: BLE001
            return False

    def check(self):
        if self.p._closed:  # 停了的实例什么都不做（面板轮询、定时器调到旧实例也一样）
            return
        self._checked = time.time()
        try:
            self._check()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 看 LivingMemory 时出错（不挂，不影响它）：{e!r}"[:200])
            self.hook.uninstall()
            self.state.update(write=False, write_why="出错了", recall=False)

    def _check(self):
        md, why = lmhook.find(self.p.context)
        st = self.state
        if md is None or self.mode() == "ignore" or not self.p.mem.on():
            self.hook.uninstall()
            st.update(found=False, why=why if md is None else ("设成了不管它" if self.mode() == "ignore" else "本插件总开关关着"),
                      version=str(getattr(md, "version", "") or "") if md else "", write=False, write_why="", recall=False, recall_why="")
            self._log()
            return
        self.md = md
        ver = str(getattr(md, "version", "") or "")
        st.update(found=True, why="", version=ver)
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
                logger.info(f"{TAG} LivingMemory 没在用了（{st['why']}）：本插件自己记、自己想起来")
            return
        w = "写入前过滤：挂上了" if st["write"] else f"写入前过滤：没挂（{st['write_why']}；本插件自己的提炼照样暂停，不两套一起记 —— 想让本插件自己记：配置 → 装了 LivingMemory 时 → 设成「不管它」）"
        r = "召回后按遗忘曲线：开" if st["recall"] else f"召回后按遗忘曲线：不做（{st['recall_why']}）"
        logger.info(f"{TAG} 检测到 LivingMemory {st['version']}：当它的卫生层 —— {w}；{r}。本插件自己的提炼和想起事实暂停（不跟它抢着记），禁忌、防冒充、/记忆 照常")

    def uninstall(self):
        """插件停用 / 重载：卸下，以后这个实例再也不挂"""
        try:
            self.hook.close()
        except Exception:  # noqa: BLE001
            pass

    # ───────── 写入前 ─────────
    def _clean(self, res, messages):
        return lmlayer.clean_result(res, messages, self.p.mem.tz())

    def _on_stats(self, st):
        store = self.p.mem.store
        for k in ("dropped", "qq", "dates", "speaker"):
            if st.get(k):
                store.bump(k, int(st[k]), sub="lm")
        store.bump("cleaned", 1, sub="lm")
        bits = [f"拿掉判断 {st['dropped']} 句" if st.get("dropped") else "", f"洗掉号码 {st['qq']} 处" if st.get("qq") else "",
                f"日期改写 {st['dates']} 处" if st.get("dates") else "", f"补说话人 {st['speaker']} 条" if st.get("speaker") else ""]
        bits = [b for b in bits if b]
        if bits:
            msg = "LivingMemory 写入前洗了一道：" + "、".join(bits) + ("（整条都是判断，退回只洗号码 / 日期）" if st.get("fallback") else "")
            logger.info(f"{TAG} {msg}")
            store.event(msg)
        self.p.save()

    # ───────── 召回后 ─────────
    def on_llm_request(self, event, req):
        if self.p._closed or not self.state.get("recall") or not self.layer_active() or TextPart is None:
            return
        parts = getattr(req, "extra_user_content_parts", None)
        if not parts:
            return
        query = str(getattr(req, "prompt", "") or event.message_str or "")
        seen = self.p.mem.store.data.setdefault("lm_seen", {})
        cv = self.p.mem.curve()
        now = time.time()
        for i in range(len(parts) - 1, -1, -1):
            part = parts[i]
            t = getattr(part, "text", None)
            if not isinstance(t, str) or lmlayer.HEADER not in t or not getattr(part, "_no_save", False):
                continue
            new, st = lmlayer.fade_block(t, cv, seen, query, now)
            if new is None:
                continue
            if new == "":
                parts.pop(i)
            elif new != t:
                parts[i] = TextPart(text=new).mark_as_temp()
            if st.get("fuzzy") or st.get("faint_dropped") or st.get("faint_kept"):
                logger.info(
                    f"{TAG} LivingMemory 想起来的 {sum(st.get(k, 0) for k in ('clear', 'fuzzy', 'faint_kept')) + st.get('faint_dropped', 0)} 条："
                    f"清楚 {st.get('clear', 0)}、记得不太清 {st.get('fuzzy', 0)}、想不起来拿掉 {st.get('faint_dropped', 0)}"
                )
                self.p.mem.store.bump("faded", st.get("faint_dropped", 0), sub="lm")
        if len(seen) > 2000:  # 只留最近想起过的
            for k in sorted(seen, key=lambda k: float(seen[k].get("lr") or 0))[: len(seen) - 2000]:
                seen.pop(k, None)
        self.p.mem.store.mark()

    def snapshot(self):
        st = dict(self.state)
        st["mode"] = self.mode()
        st["active"] = self.layer_active()
        st["errors"] = self.hook.errors
        st["write_on"] = truthy(self.sub().get("write_filter"), True)
        st["recall_on"] = truthy(self.sub().get("recall_fade"), False)
        return st
