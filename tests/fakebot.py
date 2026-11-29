#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e2e 共用的假环境（这个文件本身不是测试：名字不以 e2e / test_ 开头，CI 不会单独跑它；tests/e2e_flow.py、tests/e2e_peers.py 用它）。

  真的 AstrBot：临时目录（ASTRBOT_ROOT）、随机端口；astrbot 命令先找 python 旁边的，没有再找 PATH（统一做法五.2）
  假 QQ 端：假 NapCat 反向 WebSocket（私聊、群聊、@、引用、撤回通知；群里的身份 owner / admin / member 按每条消息给）
  假模型：OpenAI 兼容的 /v1/chat/completions（非流式、流式 SSE 都认）+ /v1/embeddings；提炼请求按规则表回、也能故意回错
对时间敏感的等待乘 E2E_SLOW（默认 1，CI / run_py.sh 设 2）。人名、号码都是编的（号码 5 位以内）；文件里不放 6 位以上的连续数字。"""

import asyncio
import base64
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import aiohttp
import jwt
import websockets
from aiohttp import web

SLOW = max(1.0, float(os.environ.get("E2E_SLOW", "1") or 1))
_WALL0, _MONO0 = time.time(), time.monotonic()


def now():
    """测试这边自己排先后用的钟：起点照墙上的钟，往后按 time.monotonic() 走（不会往回跳）。
    WSL2 校时会把墙上的钟往回拨一两秒（11-27 实测：AstrBot 日志里后一行比前一行早 1.7 秒，e2e_flow 的 D 一节因此数不到回复 ——
    回复记下的墙上时间比发问之前取的还早）。只用来比测试自己记的时间（假 QQ 收到的回复、假模型收到的请求、等待的截止时间），
    不拿去跟 AstrBot / 插件存档里的时间比（那边是墙上的钟）"""
    return _WALL0 + (time.monotonic() - _MONO0)


SECRET = "e2e-secret-memhyg-fakebot-abcdefghijklmnopqrstuvwxyz"   # 面板 jwt 的密钥（测试用）
TAG = "[记忆卫生]"
ERROR_HEADS = ("LLM 响应错误", "LLM response error", "Error occurred", "LLM 请求失败", "LLM request failed", "All chat models failed",
               "bad request", "server error")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# AstrBot 起来时端口被占了（它自己的日志里这么写：反向 WebSocket 是 OSError「Address already in use」，面板是「错误：端口 N 已被占用」）
CLASH = ("Address already in use", "已被占用")


class PortClash(RuntimeError):
    """AstrBot 起来时端口被别的程序占了：free_port 选好、到 AstrBot 真去绑之间被别人拿走了（几个 e2e 在同一台机器上一起跑时偶尔撞上）"""


def find_astrbot():
    """先找 python 旁边的 astrbot（venv 里的那个），没有再找 PATH（统一做法五.2：只换 python 不改 PATH 时不会混用两个版本）"""
    p = Path(sys.executable).parent / "astrbot"
    if p.exists():
        return str(p)
    return shutil.which("astrbot") or str(p)


def astrbot_version():
    """装着的 AstrBot 版本（只读包信息，不 import astrbot.core：一 import 就会在当前目录建 data/）"""
    try:
        return importlib.metadata.version("AstrBot")
    except Exception:  # noqa: BLE001
        return ""


def is_430(v=None):
    m = re.match(r"(\d+)\.(\d+)", str(v if v is not None else astrbot_version()))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (4, 30)


def meta_version(plugin_dir):
    """插件 metadata.yaml 里的版本号（「v0.1.0」）：开机日志「[记忆卫生] v0.1.0 已启用」照这个找（不写死）"""
    try:
        t = (Path(plugin_dir) / "metadata.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^version:\s*['\"]?([^'\"\s]+)", t, re.M)
    v = m.group(1) if m else ""
    return v if not v or v.startswith("v") else "v" + v


class Results:
    def __init__(self):
        self.rows = []

    def check(self, cond, msg, why=""):
        self.rows.append((bool(cond), msg))
        print(("  [过]   " if cond else "  [没过] ") + msg + ("" if cond or not why else f"\n           {str(why)[:1200]}"), flush=True)
        return bool(cond)

    def bad(self):
        return [m for c, m in self.rows if not c]

    def summary(self, note=""):
        ok = sum(1 for c, _ in self.rows if c)
        bad = self.bad()
        print("\n" + "=" * 60)
        print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过") + (f"（{note}）" if note else ""))
        for m in bad:
            print("    -", m)
        print("=" * 60)
        return not bad


def text_of(m):
    """一条消息的字（content 是 list 的：各段 text 用换行拼起来，注入的临时段也在里面）"""
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for p in c:
            if isinstance(p, dict) and isinstance(p.get("text"), str):
                out.append(p["text"])
            elif isinstance(p, str):
                out.append(p)
        return "\n".join(out)
    return "" if c is None else json.dumps(c, ensure_ascii=False)


def find_line(user, needle):
    """提炼稿里含 needle 的那一行的行号（「[3] 11-27 14:05 阿木：……」）；没有 → None"""
    for m in re.finditer(r"^\[(\d+)\] [^\n]*?：([^\n]*)$", user or "", re.M):
        if needle in m.group(2):
            return int(m.group(1))
    return None


def draft_lines(user):
    """提炼稿里的聊天行 → [(行号, 说话人标签, 原话)]"""
    out = []
    for m in re.finditer(r"^\[(\d+)\] \d{2}-\d{2} \d{2}:\d{2} ([^\n：]*)：([^\n]*)$", user or "", re.M):
        out.append((int(m.group(1)), m.group(2), m.group(3)))
    return out


# ───────────── 假模型 ─────────────
class FakeLLM:
    """chat_rule(last, all, body) → None（照常回「收到第 N 句」）/ {"text", "delay", "status", "error", "tool_calls"}；
    tool_calls：[(工具名, 参数 dict), …] → 这一次回工具调用（finish_reason=tool_calls，非流式、流式都认），AstrBot 去调工具、再来要下一句；
    extract_rules：[(原话里的一截, 函数(行号) → 一条事实 dict / [dict…])]，按提炼稿里对得上的行给；
    extract_queue：下几次提炼怎么回（("raw", 文字) / ("status", 码)），空了按规则表；extract_fail：不是 0 就一律回这个状态码"""

    def __init__(self):
        self.port = free_port()
        self.extract_calls = []
        self.extract_times = []
        self.chat_calls = []
        self.tool_calls_sent = []   # 回过的工具调用（名字, 参数）
        self._tc_n = 0
        self.extract_rules = []
        self.extract_queue = []
        self.extract_fail = 0
        self.extract_ok = 0
        self.extract_usage = {"prompt_tokens": 1500, "completion_tokens": 60, "total_tokens": 1560,
                              "prompt_tokens_details": {"cached_tokens": 300}}
        self.chat_rule = None
        self.slow_done = []
        self.fail_calls = []
        self.lm_calls = []
        self.emb_calls = []
        self.runner = None

    def extract_json(self, user):
        facts = []
        for needle, fn in self.extract_rules:
            n = find_line(user, needle)
            if not n:
                continue
            got = fn(n)
            facts += got if isinstance(got, list) else [got]
        return {"facts": facts}

    def _reply(self, request, body, text, usage):
        if body.get("stream"):
            return self._sse(request, body, text, usage)
        return web.json_response({
            "id": "x", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": usage,
        })

    async def _sse(self, request, body, text, usage):
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
        await resp.prepare(request)
        base = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": body.get("model", "fake")}
        pieces = [text[i:i + 5] for i in range(0, len(text), 5)] or [""]

        async def put(d):
            await resp.write(("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode("utf-8"))

        for i, p in enumerate(pieces):
            delta = {"role": "assistant", "content": p} if i == 0 else {"content": p}
            await put(dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}]))
            await asyncio.sleep(0.02)
        await put(dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}]))
        await put(dict(base, choices=[], usage=usage))
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp

    def _reply_tools(self, request, body, calls, usage):
        """回工具调用（OpenAI 格式：message.tool_calls + finish_reason=tool_calls）"""
        tcs = []
        for name, args in calls:
            self._tc_n += 1
            tcs.append({"id": f"call_e2e_{self._tc_n}", "type": "function",
                        "function": {"name": str(name), "arguments": json.dumps(args or {}, ensure_ascii=False)}})
            self.tool_calls_sent.append((str(name), dict(args or {})))
        if body.get("stream"):
            return self._sse_tools(request, body, tcs, usage)
        return web.json_response({
            "id": "x", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": None, "tool_calls": tcs}, "finish_reason": "tool_calls"}],
            "usage": usage,
        })

    async def _sse_tools(self, request, body, tcs, usage):
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
        await resp.prepare(request)
        base = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": body.get("model", "fake")}

        async def put(d):
            await resp.write(("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode("utf-8"))

        for i, tc in enumerate(tcs):
            delta = {"tool_calls": [{"index": i, "id": tc["id"], "type": "function", "function": dict(tc["function"])}]}
            if i == 0:
                delta["role"] = "assistant"
            await put(dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}]))
        await put(dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]))
        await put(dict(base, choices=[], usage=usage))
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp

    async def chat(self, request):
        body = await request.json()
        msgs = body.get("messages") or []
        sysmsg = "\n".join(text_of(m) for m in msgs if m.get("role") == "system")
        last = text_of(msgs[-1]) if msgs else ""
        allc = "\n".join(text_of(m) for m in msgs)
        if "整理长期记忆" in sysmsg:
            self.extract_calls.append(last)
            self.extract_times.append(now())
            if self.extract_fail:
                return web.json_response({"error": {"message": "server error (e2e)", "type": "server_error"}}, status=self.extract_fail)
            if self.extract_queue:
                kind, val = self.extract_queue.pop(0)
                if kind == "status":
                    return web.json_response({"error": {"message": "server error (e2e)", "type": "server_error"}}, status=int(val))
                text = str(val)
            else:
                text = "好的，下面是 JSON：\n```json\n" + json.dumps(self.extract_json(last), ensure_ascii=False) + "\n```"
            self.extract_ok += 1
            return await self._maybe(self._reply(request, body, text, self.extract_usage))
        rule = self.chat_rule(last, allc, body) if self.chat_rule else None
        rule = rule or {}
        if rule.get("status"):
            self.fail_calls.append(last)
            return web.json_response({"error": {"message": rule.get("error") or "bad request (e2e)", "type": "invalid_request_error"}},
                                     status=int(rule["status"]))
        if rule.get("delay"):
            self.slow_done.append(now())
            await asyncio.sleep(float(rule["delay"]))
        role = str((msgs[-1] or {}).get("role") or "") if msgs and isinstance(msgs[-1], dict) else ""
        self.chat_calls.append({"last": last, "all": allc, "sys": sysmsg, "role": role, "stream": bool(body.get("stream")), "t": now()})
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if rule.get("tool_calls"):
            return await self._maybe(self._reply_tools(request, body, rule["tool_calls"], usage))
        text = rule.get("text") or f"收到第{len(self.chat_calls)}句"
        return await self._maybe(self._reply(request, body, text, usage))

    @staticmethod
    async def _maybe(r):
        return await r if asyncio.iscoroutine(r) else r

    async def embeddings(self, request):
        body = await request.json()
        inp = body.get("input")
        items = inp if isinstance(inp, list) else [inp]
        dim = int(body.get("dimensions") or 64)
        self.emb_calls.append(len(items))
        data = []
        for i, t in enumerate(items):
            h = hashlib.sha256(str(t).encode("utf-8")).digest()
            v = [((h[k % 32] + k * 7) % 255) / 255.0 - 0.5 for k in range(dim)]
            n = sum(x * x for x in v) ** 0.5 or 1.0
            v = [x / n for x in v]
            if body.get("encoding_format") == "base64":
                data.append({"object": "embedding", "index": i, "embedding": base64.b64encode(struct.pack(f"<{dim}f", *v)).decode()})
            else:
                data.append({"object": "embedding", "index": i, "embedding": v})
        return web.json_response({"object": "list", "data": data, "model": body.get("model", "fake-emb"),
                                  "usage": {"prompt_tokens": 1, "total_tokens": 1}})

    async def models(self, request):
        return web.json_response({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

    async def start(self):
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self.chat)
        app.router.add_post("/v1/embeddings", self.embeddings)
        app.router.add_get("/v1/models", self.models)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    async def stop(self):
        if self.runner is not None:
            await self.runner.cleanup()

    def chats_since(self, n0):
        return self.chat_calls[n0:]

    def last_chat(self, n0):
        return self.chat_calls[-1]["last"] if len(self.chat_calls) > n0 else ""


# ───────────── 假 QQ 端 ─────────────
class FakeQQ:
    def __init__(self, ws_port, self_id, cards=None, nicks=None, groups=None, roles=None):
        self.port = ws_port
        self.self_id = self_id
        self.ws = None
        self.mid = 1000
        self.sent = []   # (("g", 群) / ("p", QQ), 文字, 时间)
        self.store = {}
        self.cards = dict(cards or {})
        self.nicks = dict(nicks or {})
        self.groups = dict(groups or {})    # 群号 → 群名
        self.roles = dict(roles or {})      # (群号, QQ) → owner / admin（查群成员信息时给）
        self.new_sent = asyncio.Event()
        self._task = None
        self.asked_mid = None

    async def connect(self, tries=240, clash=None):
        """连 AstrBot 的反向 WebSocket（0.5 秒试一次）。clash()：AstrBot 的日志说端口被占了 → 不再傻等，抛 PortClash（调用方换端口重来）"""
        for _ in range(tries):
            if clash is not None and clash():
                raise PortClash("AstrBot 起来时端口被占了")
            try:
                self.ws = await websockets.connect(
                    f"ws://127.0.0.1:{self.port}/ws/", additional_headers={"X-Self-ID": str(self.self_id), "X-Client-Role": "Universal"}
                )
                break
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.5)
        if not self.ws:
            raise RuntimeError("连不上 AstrBot 的反向 WebSocket")
        self._task = asyncio.create_task(self.loop())
        await self.ws.send(json.dumps({"post_type": "meta_event", "meta_event_type": "lifecycle", "sub_type": "connect",
                                       "self_id": self.self_id, "time": int(time.time())}))

    async def close(self):
        try:
            if self.ws is not None:
                await self.ws.close()
        except Exception:  # noqa: BLE001
            pass

    async def loop(self):
        try:
            async for raw in self.ws:
                try:
                    d = json.loads(raw)
                except Exception:  # noqa: BLE001
                    continue
                if "action" not in d:
                    continue
                act, p, echo = d["action"], d.get("params") or {}, d.get("echo")
                data = {}
                if act in ("send_group_msg", "send_private_msg", "send_msg"):
                    self.mid += 1
                    msg = p.get("message")
                    if isinstance(msg, list):
                        text = "".join((s.get("data") or {}).get("text", "") for s in msg if isinstance(s, dict) and s.get("type") == "text")
                    else:
                        text = str(msg)
                    key = ("g", int(p["group_id"])) if p.get("group_id") else ("p", int(p.get("user_id") or 0))
                    self.sent.append((key, text, now()))   # 不用墙上的钟：WSL2 校时往回拨时，回复会记得比发问还早（now 的说明）
                    data = {"message_id": self.mid}
                    self.new_sent.set()
                elif act == "get_group_member_info":
                    uid, gid = int(p.get("user_id") or 0), int(p.get("group_id") or 0)
                    data = {"user_id": uid, "group_id": gid, "nickname": self.nicks.get(uid, str(uid)), "card": self.cards.get(uid, ""),
                            "role": self.roles.get((gid, uid), "member")}
                elif act == "get_group_info":
                    gid = int(p.get("group_id") or 0)
                    data = {"group_id": gid, "group_name": self.groups.get(gid, ""), "member_count": 5, "max_member_count": 200}
                elif act == "get_stranger_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "nickname": self.nicks.get(uid, str(uid))}
                elif act == "get_msg":
                    data = self.store.get(int(p.get("message_id") or 0)) or {}
                elif act == "get_login_info":
                    data = {"user_id": self.self_id, "nickname": "机器人"}
                elif act == "get_version_info":
                    data = {"app_name": "NapCat.Onebot", "app_version": "4.0.0", "protocol_version": "v11"}
                await self.ws.send(json.dumps({"status": "ok", "retcode": 0, "data": data, "echo": echo}, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass

    async def _send(self, ev):
        if ev.get("post_type") == "message":
            self.store[ev["message_id"]] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return ev.get("message_id")

    def _next(self):
        self.mid += 1
        return self.mid

    async def private(self, uid, text):
        mid = self._next()
        return await self._send({
            "post_type": "message", "message_type": "private", "sub_type": "friend", "message_id": mid,
            "user_id": uid, "self_id": self.self_id, "time": int(time.time()), "font": 0, "raw_message": text,
            "message": [{"type": "text", "data": {"text": text}}],
            "sender": {"user_id": uid, "nickname": self.nicks.get(uid, str(uid))},
        })

    async def group(self, gid, uid, text, at_bot=False, role="member", at=None, reply=None, card=None):
        """群消息：at_bot → 开头 @ 机器人；at → 末尾 @ 这个人；reply → 引用这条消息（id）；role → 这条消息的 sender.role（QQ 给的群身份）"""
        mid = self._next()
        segs = []
        if reply:
            segs.append({"type": "reply", "data": {"id": str(reply)}})
        if at_bot:
            segs.append({"type": "at", "data": {"qq": str(self.self_id)}})
            segs.append({"type": "text", "data": {"text": " " + text}})
        else:
            segs.append({"type": "text", "data": {"text": text}})
        if at:
            segs.append({"type": "at", "data": {"qq": str(at)}})
        ev = {
            "post_type": "message", "message_type": "group", "sub_type": "normal", "message_id": mid,
            "group_id": gid, "user_id": uid, "self_id": self.self_id, "time": int(time.time()), "font": 0, "raw_message": text,
            "message": segs, "group_name": self.groups.get(gid, ""),
            "sender": {"user_id": uid, "nickname": self.nicks.get(uid, str(uid)),
                       "card": self.cards.get(uid, "") if card is None else card, "role": role},
        }
        return await self._send(ev)

    async def recall_private(self, uid, mid):
        """好友撤回通知（OneBot v11 notice friend_recall）"""
        await self._send({"post_type": "notice", "notice_type": "friend_recall", "user_id": uid, "message_id": mid,
                          "self_id": self.self_id, "time": int(time.time())})

    async def recall_group(self, gid, uid, mid, operator=None):
        """群撤回通知（notice group_recall）：operator 是谁撤的（默认他自己）"""
        await self._send({"post_type": "notice", "notice_type": "group_recall", "group_id": gid, "user_id": uid,
                          "operator_id": operator or uid, "message_id": mid, "self_id": self.self_id, "time": int(time.time())})

    async def wait_reply(self, key, since, timeout=25.0):
        """等 key 收到 since（fakebot.now() 取的，不是 time.time()）以后的回复 → 那几条 / []"""
        end = now() + timeout
        while now() < end:
            got = [s for s in self.sent if s[0] == key and s[2] >= since]
            if got:
                return got
            self.new_sent.clear()
            try:
                await asyncio.wait_for(self.new_sent.wait(), max(0.05, end - now()))
            except asyncio.TimeoutError:
                pass
        return []

    async def ask(self, key, send, timeout=25.0, settle=0.3):
        """发一句，等回复（返回最后一条回复的文字，没回 → ""）；这句的消息 id 在 self.asked_mid"""
        t0 = now()
        self.asked_mid = await send
        await self.wait_reply(key, t0, timeout * SLOW)
        await asyncio.sleep(settle)
        got = [s for s in self.sent if s[0] == key and s[2] >= t0]
        return got[-1][1] if got else ""

    def sent_since(self, key, t0):
        """t0 是 fakebot.now() 取的（不是 time.time()）"""
        return [s[1] for s in self.sent if s[0] == key and s[2] >= t0]


# ───────────── 真 AstrBot ─────────────
class Bot:
    """一个临时目录里的 AstrBot：setup → start → （stop → 改配置 → start）…；日志追加到同一个文件"""

    def __init__(self, plugin_src, prefix, llm_port, admins=(), self_id=99999):
        self.src = Path(plugin_src).resolve()
        self.pname = self.src.name
        self.root = Path(tempfile.mkdtemp(prefix=f"astrbot-e2e-{prefix}-"))
        self.ws_port, self.dash_port = free_port(), free_port()
        self.llm_port = llm_port
        self.admins = [str(a) for a in admins]
        self.self_id = self_id
        self.astrbot = find_astrbot()
        self.proc = None
        self.logf = None
        self.extra_plugins = set()   # add_plugin_dir 放过的别的插件（后来删了目录的也算：它们的 plugin_data 还在）
        self.started_at = 0   # 这一次启动之前日志有多长（只看这一次启动以后的日志：撞端口重来过的那次的行不算）
        self.env = dict(os.environ, ASTRBOT_ROOT=str(self.root), DASHBOARD_PORT=str(self.dash_port), PYTHONUNBUFFERED="1")
        self.token = jwt.encode({"username": "astrbot", "exp": int(time.time()) + 4 * 3600}, SECRET, algorithm="HS256")
        if isinstance(self.token, bytes):
            self.token = self.token.decode()

    # ── 准备 ──
    def setup(self, plugin_cfg=None, cmd_edit=None):
        subprocess.run([self.astrbot, "init", "-y"], cwd=self.root, env=self.env, check=True, capture_output=True)
        shutil.copytree(self.src, self.root / "data" / "plugins" / self.pname,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "tests"))
        code = f"from astrbot.core.config.astrbot_config import AstrBotConfig;AstrBotConfig(config_path=r'{self.root / 'data' / 'cmd_config.json'}')"
        subprocess.run([sys.executable, "-c", code], cwd=self.root, env=self.env, check=True, capture_output=True)

        def base(cfg):
            cfg["platform"] = [{"id": "napcat", "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                                "ws_reverse_port": self.ws_port, "ws_reverse_token": ""}]
            cfg["provider"] = [
                {"id": "fake", "type": "openai_chat_completion", "provider_type": "chat_completion", "enable": True, "key": ["sk-fake"],
                 "api_base": f"http://127.0.0.1:{self.llm_port}/v1", "model": "fake-model", "timeout": 30}
            ]
            cfg.setdefault("provider_settings", {})["default_provider_id"] = "fake"
            cfg["admins_id"] = list(self.admins)
            cfg["platform_settings"]["rate_limit"]["count"] = 1000
            cfg.setdefault("dashboard", {})["port"] = self.dash_port
            cfg["dashboard"]["host"] = "127.0.0.1"
            cfg["dashboard"]["jwt_secret"] = SECRET
            if cmd_edit:
                cmd_edit(cfg)

        self.edit_cmd(base)
        for group, kw in (plugin_cfg or {}).items():
            self.set_plugin(group, **kw)

    def edit_cmd(self, fn):
        p = self.root / "data" / "cmd_config.json"
        cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        fn(cfg)
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def set_plugin(self, group, name=None, **kw):
        """改插件配置（AstrBot 没在跑的时候改；分组的写 group，最外层的 group=None）"""
        p = self.root / "data" / "config" / f"{name or self.pname}_config.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        cfg = json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
        if group is None:
            cfg.update(kw)
        else:
            cfg.setdefault(group, {}).update(kw)
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def add_plugin_dir(self, name, files):
        """临时目录里放一个假插件（files：{相对路径: 内容}）"""
        self.extra_plugins.add(name)
        d = self.root / "data" / "plugins" / name
        for rel, body in files.items():
            f = d / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body, encoding="utf-8")
        return d

    def remove_plugin_dir(self, name):
        shutil.rmtree(self.root / "data" / "plugins" / name, ignore_errors=True)

    # ── 起停 ──
    def start(self):
        if self.logf is None:
            self.logf = open(self.root / "astrbot_stdout.log", "a", encoding="utf-8")
        self.logf.flush()
        self.started_at = len(self.log_text())
        self.proc = subprocess.Popen([self.astrbot, "run"], cwd=self.root, env=self.env, stdout=self.logf, stderr=subprocess.STDOUT)

    def since_start(self):
        """这一次启动以后的日志"""
        return self.log_text()[self.started_at:]

    def port_clash(self):
        t = self.since_start()
        return any(c in t for c in CLASH)

    def repick_ports(self):
        """撞端口了：换一组（反向 WebSocket、面板），写进 cmd_config.json，下一次启动用"""
        self.ws_port, self.dash_port = free_port(), free_port()
        self.env["DASHBOARD_PORT"] = str(self.dash_port)

        def fn(cfg):
            for pl in cfg.get("platform") or []:
                if isinstance(pl, dict) and pl.get("id") == "napcat":
                    pl["ws_reverse_port"] = self.ws_port
            cfg.setdefault("dashboard", {})["port"] = self.dash_port

        self.edit_cmd(fn)

    async def launch(self, make_qq, tries=3):
        """起 AstrBot、连上假 QQ（make_qq(反向 WebSocket 端口) → 还没连的 FakeQQ）→ 连上的 FakeQQ。
        撞端口了（AstrBot 的日志写 Address already in use：几个 e2e 在同一台机器上一起跑时偶尔撞上）→ 停掉、换一组端口重来，最多 tries 次"""
        for i in range(tries):
            self.start()
            qq = make_qq(self.ws_port)
            try:
                await qq.connect(clash=self.port_clash)
                # 面板在平台之后才起：等它说「WebUI is ready」（或者说端口被占了），最多 15 秒（乘 E2E_SLOW）
                await wait_for(lambda: self.port_clash() or "WebUI is" in self.since_start() or "WebUI disabled" in self.since_start(), 15, 0.3)
                if not self.port_clash():
                    return qq
                await qq.close()
            except PortClash:
                pass
            print(f"  （AstrBot 起来时端口被别的程序占了：换一组端口重来，第 {i + 2} 次）", flush=True)
            self.stop()
            self.repick_ports()
        raise RuntimeError(f"连着 {tries} 次端口都被占了")

    def stop(self, timeout=30):
        """停 AstrBot：先发 SIGINT（跟 Ctrl+C 一样：两版都会走 core_lifecycle.stop()，插件的 terminate 会跑、最后存一次档）；
        停不下来再 SIGTERM（两版都没装 SIGTERM 的处理：进程直接没了，terminate 不跑）、最后 kill"""
        if self.proc is None:
            return
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
            try:
                self.proc.send_signal(sig)
                self.proc.wait(timeout if sig == signal.SIGINT else 10)
                break
            except subprocess.TimeoutExpired:
                continue
            except Exception:  # noqa: BLE001
                break
        self.proc = None

    def close(self):
        self.stop()
        if self.logf is not None:
            self.logf.close()
            self.logf = None

    # ── 看文件 ──
    def log_text(self):
        try:
            return (self.root / "astrbot_stdout.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def our_lines(self, text=None):
        """本插件打的日志行（[记忆卫生] 开头的那些；AstrBot 自己打的「Prepare to send - 名字/号」这类管不到）"""
        return [ln for ln in (self.log_text() if text is None else text).splitlines() if TAG in ln]

    def data_dir(self):
        return self.root / "data" / "plugin_data" / self.pname

    def plugin_data_strays(self):
        """data/plugin_data 下既不是本插件、也不是这次测试装过的别的插件的那些 → [名字]
        （v0.2.1，插件市场规则：本插件只写自己的 data/plugin_data/<插件名>/，不再建 fatfish_common 之类的共用目录）"""
        return plugin_data_strays(self.root, self.pname, self.extra_plugins)

    def mem_json(self):
        p = self.data_dir() / "memory.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def pend_json(self):
        p = self.data_dir() / "pending.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def pend_raw(self):
        try:
            return (self.data_dir() / "pending.json").read_text(encoding="utf-8")
        except OSError:
            return ""

    def pend_lines(self, scope):
        return ((self.pend_json().get("scopes") or {}).get(scope) or {}).get("lines") or []

    def facts(self, status=None):
        fs = self.mem_json().get("facts") or []
        return [f for f in fs if status is None or f.get("status", "active") == status]

    # ── 面板 / 后台接口 ──
    @property
    def hdr(self):
        return {"Authorization": f"Bearer {self.token}"}

    def ext_url(self, ep):
        return f"http://127.0.0.1:{self.dash_port}/api/v1/plugins/extensions/{self.pname}/{ep}"

    async def panel(self, ep, params=None, body=None, auth=True):
        """调本插件的面板接口 →（HTTP 状态码, JSON）"""
        async with aiohttp.ClientSession() as s:
            if body is None:
                async with s.get(self.ext_url(ep), headers=self.hdr if auth else {}, params=params) as r:
                    return r.status, await r.json(content_type=None)
            async with s.post(self.ext_url(ep), headers=self.hdr if auth else {}, json=body) as r:
                return r.status, await r.json(content_type=None)

    async def api(self, method, path, json_body=None, params=None):
        """调 AstrBot 自己的后台接口（/api/v1/…）→（状态码, JSON 或字）"""
        url = f"http://127.0.0.1:{self.dash_port}{path}"
        async with aiohttp.ClientSession() as s:
            async with s.request(method, url, headers=self.hdr, json=json_body, params=params) as r:
                try:
                    return r.status, await r.json(content_type=None)
                except Exception:  # noqa: BLE001
                    return r.status, await r.text()


async def wait_for(fn, timeout=30.0, step=0.3):
    """等 fn() 为真（超时乘 E2E_SLOW；截止时间按 now() 算，墙上的钟往回拨也不会多等）→ 那个值 / None"""
    end = now() + timeout * SLOW
    while now() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(step)
    return None


def our_tracebacks(text):
    """本插件的 Traceback：栈里有本插件代码的那几段（只看「  File …」那几行）"""
    out = []
    for c in text.split("Traceback (most recent call last):")[1:]:
        frames = [ln for ln in c[:6000].splitlines() if ln.lstrip().startswith("File ")]
        if any("fatfish_memhyg" in ln for ln in frames):
            out.append(c[:1500])
    return out


def leaks(text, nums=(), names=()):
    """隐私守护：text 里出现的测试号码（按数字边界）、名字、群名 → [命中的]"""
    s = str(text or "")
    hit = [n for n in nums if re.search(rf"(?<!\d){n}(?!\d)", s)]
    hit += [n for n in names if n and n in s]
    return hit


def plugin_data_strays(root, pname, extra=()):
    """临时 AstrBot（root）的 data/plugin_data 下，既不是本插件（pname）、也不是装着的 / 测试里装过的别的插件（extra、data/plugins 下的目录名
    和它们 metadata.yaml 里的 name）的那些 → [名字]。AstrBot 自己不往 plugin_data 里建东西（两版的源码里只有 StarTools.get_data_dir 建）"""
    root = Path(root)
    known = {pname, *extra}
    try:
        for d in (root / "data" / "plugins").iterdir():
            known.add(d.name)
            mf = d / "metadata.yaml"
            if mf.is_file():
                m = re.search(r"^name:\s*['\"]?([^'\"\s]+)", mf.read_text(encoding="utf-8", errors="replace"), re.M)
                if m:
                    known.add(m.group(1))
    except OSError:
        pass
    try:
        return sorted(x.name for x in (root / "data" / "plugin_data").iterdir() if x.name not in known)
    except OSError:
        return []


def strip_keys(x, keys=("id",)):
    """面板 JSON 里拿掉内部 id（十六进制，可能凑出长数字）再搜号码"""
    if isinstance(x, dict):
        return {k: strip_keys(v, keys) for k, v in x.items() if k not in keys}
    if isinstance(x, list):
        return [strip_keys(v, keys) for v in x]
    return x
