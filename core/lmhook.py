# -*- coding: utf-8 -*-
"""挂到 LivingMemory 上（不 import 它，只用 duck typing；它没有事件 / 回调可挂，只能包一层它的方法）。

挂在哪：它每总结完一段对话，都调 `initializer.memory_processor.process_conversation(messages, is_group_chat, persona_id)`
拿 (content, metadata, importance)，再拿 metadata 里的 key_facts 拆原子、写库。我们在**这个实例**上包一层：
它算完、还没写库之前，把结果洗一道再交回去。只包实例（不改它的类、不改它的文件），卸下来就是删掉实例上那一层。

安全：
  - 先核对：插件名对、启用着、版本在测过的范围（2.9.x ~ 2.x）、方法是协程、参数是 messages / is_group_chat / persona_id —— 有一样对不上就不挂，说为什么；
  - 它自己的报错原样往上抛（它有自己的重试），我们的洗那一步出错就把它原来的结果原样还回去；
  - 洗出来的结构跟原来一样（还是三元组、metadata 还是 dict），内容洗空了就退回只洗号码和日期；
  - 别人在我们外面又包了一层：卸的时候删不掉，就把我们那层关掉（原样透传）。"""

import functools
import inspect
import re

NAME = "astrbot_plugin_livingmemory"
TESTED_MIN = (2, 9, 0)   # 读过代码、e2e 里装着跑过的：2.9.1
TESTED_BELOW = (3, 0, 0)
PARAMS = ("messages", "is_group_chat", "persona_id")
MARK = "__fatfish_memhyg__"


def parse_version(v):
    m = re.match(r"\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(v or ""))
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def version_ok(v):
    t = parse_version(v)
    if t is None:
        return False, f"认不出版本号（{v!r}）"
    if not (TESTED_MIN <= t < TESTED_BELOW):
        return False, f"版本 {v} 不在测过的范围（2.9.0 ~ 3.0 以下）"
    return True, ""


def find(context):
    """→ (插件的 metadata, "") 或 (None, 为什么没有)"""
    try:
        md = context.get_registered_star(NAME)
    except Exception as e:  # noqa: BLE001
        return None, f"查插件出错：{e!r}"[:120]
    if md is None:
        return None, "没装"
    if getattr(md, "activated", True) is False or getattr(md, "star_cls", None) is None:
        return None, "装了没启用"
    return md, ""


def processor_of(md):
    """它的记忆处理器实例（它是开机后台慢慢初始化的：没好之前是 None）"""
    try:
        return getattr(getattr(md.star_cls, "initializer", None), "memory_processor", None)
    except Exception:  # noqa: BLE001
        return None


def signature_ok(fn):
    if fn is None:
        return False, "没有 process_conversation"
    target = getattr(fn, "__wrapped__", fn) if getattr(fn, MARK, False) else fn
    if not inspect.iscoroutinefunction(target):
        return False, "process_conversation 不是协程了"
    try:
        ps = list(inspect.signature(target).parameters)
    except (TypeError, ValueError) as e:
        return False, f"看不到参数：{e!r}"
    if tuple(ps[: len(PARAMS)]) != PARAMS:
        return False, f"参数变了：{ps[:5]}"
    return True, ""


def in_chain(fn, target, depth=8):
    """target 在不在 fn 这一串包装里（别人在我们外面又包了一层：我们那层还在里面干活）"""
    while fn is not None and depth > 0:
        if fn is target:
            return True
        fn = getattr(fn, "__wrapped__", None)
        depth -= 1
    return False


class WriteHook:
    """写入前过滤。clean(result, messages) → (新结果, 统计 or None)；on_stats(统计)；warn(文字)
    alive() → 挂它的那个插件实例还活着没有（停用 / 重载以后旧实例就不算了：由新实例接管，旧的不许再挂）"""

    def __init__(self, clean, on_stats=None, warn=None, alive=None):
        self.clean = clean
        self.on_stats = on_stats or (lambda st: None)
        self.warn = warn or (lambda m: None)
        self.alive = alive or (lambda: True)
        self.enabled = False
        self.closed = False
        self.proc = None          # 挂在哪个实例上
        self.wrapper = None       # 卸下以后也留着：认「链上那一层是不是我挂的」要用
        self.errors = 0

    def stale(self):
        """这一层已经没人管了：关了，或者挂它的插件实例停了"""
        if self.closed:
            return True
        try:
            return not self.alive()
        except Exception:  # noqa: BLE001
            return True

    def installed_on(self, proc):
        return (
            proc is not None
            and self.proc is proc
            and self.enabled
            and not self.stale()
            and self.wrapper is not None
            and in_chain(getattr(proc, "process_conversation", None), self.wrapper)
        )

    def install(self, proc):
        """→ (挂上了没有, 为什么没挂)；已经挂在这个实例上 → (True, "")"""
        if self.stale():
            return False, "本插件这个实例已经停了（停用 / 重载过），不再挂"
        if proc is None:
            return False, "它还没初始化好"
        if self.installed_on(proc):
            return True, ""
        # 链上有我们（别的插件实例）挂的那一层：挂它的实例还活着 → 不重复挂；已经停了 → 拆掉它（拆不掉就关成透传），我们接管
        for fn in _chain(getattr(proc, "process_conversation", None)):
            owner = _owner(fn)
            if owner is None or owner is self:
                continue
            if not owner.stale():
                return False, "它上面已经有一层本插件的过滤，挂它的那个实例还在用 —— 不重复挂"
            owner.enabled = False
            owner.closed = True
            _unlink(proc, fn)
        cur = getattr(proc, "process_conversation", None)
        if self.wrapper is not None and in_chain(cur, self.wrapper):
            self.proc, self.enabled = proc, True  # 我们以前挂的、关了：重新打开
            return True, ""
        ok, why = signature_ok(cur)
        if not ok:
            return False, why
        self.uninstall()
        orig = cur
        hook = self

        @functools.wraps(orig)
        async def wrapped(*args, **kwargs):
            res = await orig(*args, **kwargs)
            if not hook.enabled or hook.stale() or wrapped is not hook.wrapper:
                return res
            try:
                msgs = kwargs["messages"] if "messages" in kwargs else (args[0] if args else None)
                new, st = hook.clean(res, msgs)
                if st:
                    hook.on_stats(st)
                return new
            except Exception as e:  # noqa: BLE001  我们这一层出错：它原来的结果原样还回去
                hook.errors += 1
                hook.warn(f"洗 LivingMemory 的总结时出错（这条按它原样写进去了）：{e!r}"[:200])
                return res

        setattr(wrapped, MARK, True)
        setattr(wrapped, OWNER, self)   # 记下是谁挂的（别人用 functools.wraps 包我们，会把这个也抄过去 —— 所以认的时候还要对上 owner.wrapper）
        try:
            proc.process_conversation = wrapped
        except Exception as e:  # noqa: BLE001
            return False, f"挂不上：{e!r}"[:120]
        self.proc, self.wrapper, self.enabled = proc, wrapped, True
        return True, ""

    def uninstall(self):
        """卸下：实例上最外面那一层是我们的就拆掉；被别人又包了一层拆不掉 → 只关掉（原样透传）"""
        self.enabled = False
        proc, w = self.proc, self.wrapper
        self.proc = None
        if proc is None or w is None:
            return False
        return _unlink(proc, w)

    def close(self):
        """插件停用 / 重载：卸下，而且以后再也不挂（面板轮询之类调到旧实例也不会再挂回去）"""
        self.closed = True
        return self.uninstall()


OWNER = "__fatfish_memhyg_owner__"


def _chain(fn, depth=8):
    out = []
    while fn is not None and depth > 0:
        out.append(fn)
        fn = getattr(fn, "__wrapped__", None)
        depth -= 1
    return out


def _owner(fn):
    """fn 是不是真是某个 WriteHook 挂的那一层（不是别人 functools.wraps 抄过去的标记）→ 那个 WriteHook / None"""
    d = getattr(fn, "__dict__", None)
    owner = d.get(OWNER) if isinstance(d, dict) else None
    return owner if owner is not None and getattr(owner, "wrapper", None) is fn else None


def _unlink(proc, w):
    """把 w 这一层从实例上拿掉：它是最外面那层才拿得掉（里面是它自己的方法 → 删掉实例属性；里面还有别人的一层 → 换成里面那层）"""
    try:
        if getattr(proc, "__dict__", {}).get("process_conversation") is not w:
            return False
        inner = getattr(w, "__wrapped__", None)
        own = getattr(type(proc), "process_conversation", None)
        if inner is None or (getattr(inner, "__self__", None) is proc and getattr(inner, "__func__", None) is own):
            del proc.process_conversation
        else:
            proc.process_conversation = inner
        return True
    except Exception:  # noqa: BLE001
        return False


def recall_format_ok(md, sys_modules):
    """召回那部分：它注入的格式还是不是我们认得的那个（读它自己的常量，不猜）→ (对不对, 为什么)"""
    try:
        base = type(md.star_cls).__module__.rsplit(".", 1)[0]
    except Exception:  # noqa: BLE001
        return False, "认不出它的模块"
    mod = sys_modules.get(base + ".core.base.constants")
    if mod is None:
        return False, "找不到它的常量模块（改版了？）"
    h, f = getattr(mod, "MEMORY_INJECTION_HEADER", None), getattr(mod, "MEMORY_INJECTION_FOOTER", None)
    if (h, f) != ("<RAG-Faiss-Memory>", "</RAG-Faiss-Memory>"):
        return False, f"注入的头尾变了：{h!r} / {f!r}"
    return True, ""
