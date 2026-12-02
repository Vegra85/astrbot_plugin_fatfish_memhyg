# -*- coding: utf-8 -*-
"""单独用时的那套记忆（AstrBot 这一层）：记聊天 → 攒够了提炼 → 每轮想起几条注入；禁忌、防冒充；/记忆 指令；面板数据。
装了 LivingMemory（而且没设成「不管它」）时：提炼和想起事实交给它（不然两套记忆一起注入、一起花钱），
这里只留禁忌、防冒充、用户自助（以前记的照样能看能删）。

隐私（统一做法一.2）：日志、事件记录、面板接口、群里的指令回复里，QQ 号写「人#xxxx」、群号写「群#xxxx」、名字只留第一个字
（fishkit 的 Masker：加盐 HMAC，盐只存本插件自己的数据目录 —— 同一个群在各插件里编号不一样）；存档（memory.json）照存原号码 —— 功能要用。
记忆正文回给本人看（/记忆 我的）时不打码：那是他自己的数据，正文里本来就没有号码（提炼时洗过）。
权限（统一做法一.8）：只认 AstrBot 管理员和 QQ 给的群身份（原始事件的 sender.role）；名片、昵称、自称一律不算。
时区（统一做法一.5）：extract.tz → tz_hours 改过（不是 8）→ 跟 AstrBot 的 timezone → 认不出按北京时间（clock() / tz() / tz_info()）；
core/ 里照旧收「小时数」：按当前时刻取 utcoffset 换成 float 传进去；存档的日界每次现取。
状态落盘（统一做法一.5，memhyg-10 / 11 / 22）：memory.json 走 core/store.py（fishkit 的原子写、每日备份、坏档隔离）；
攒着还没提炼的聊天写进 pending.json（fishkit 的 JsonStore，keep_backups=0：原始聊天不留每日副本），重启不丢，72 小时以前的开机丢掉；
LivingMemory 当家时不读也不写它（全删除外：删他的数据不分模式）。存档循环（main.py 每 5 秒）调 save_async：序列化在事件循环里、写文件在线程里。
花费（统一做法一.3，memhyg-14 / C6）：提炼走 fishkit 的 CostLedger（用途名 extract，显示「提炼」）：先占名额再调（同步的查 + 记，
并发也不超上限）→ 调成了按 usage 记 token 和模型（拿不到按字数估、标「估」）；超时、抛错、role=err 退回名额（失败不扣），
这个会话退避 10 → 20 → 40 分钟，全局连续失败 5 次熔断 10 分钟（状态存进 memory.json，到点放一个试试）；试的又失败 → 下一次熔断加倍
（20、40 分钟…，最长 6 小时，试成了 / 第二天从 10 分钟重新算）；一天失败满「每天上限」次（至少 5 次）今天就不再试 ——
失败不扣次数，可超时的那次请求已经发出去了，服务商多半照样收钱（复查 12：模型一直超时时不至于一天试上百次）。
每天的 token 上限比这一次提炼的估算还小（提示词本身就一千多 token）：账本每次都会拒，说清楚是上限填小了（held=tokens_small），不说「明天再记」。
每天上限 extract.daily_max、每小时上限（每天的四分之一、至少 5 次）、每天 token 上限 extract.daily_token_max（0 = 不限）；
被挡下的聊天留在 pending 里不丢（每个会话最多 80 行，再多扔掉最早的、计入今天的 dropped_lines）。
store.daily["calls"] 只算真调成的（跟账本对得上）：面板、e2e 读 today.calls，日志「今天第 N 次，上限 M」照旧。
模型回的格式认不出（memhyg-09）：这次照样算一次（真花了 token，跟接口报错的「失败不扣」分开）、这段聊天留着、这个会话退避；
同一句连着两次认不出才放弃（日志 + 事件写清楚）。最近一次失败的类型（超时 / 接口报错 / 格式不对 / 模型回了报错…）记在 extract_state.last_fail。

消息入口（第 4 批，统一做法一.5、八）：
  - 撤回（memhyg-06，guard.recall_forget 默认开）：on_message 最前面 fk.recall_of 分流 → on_recall，按（会话、消息 id）处理
  - 「运行中追加」：机器人正在回的时候，又来的、找它的话会被并进正在跑的那一轮，on_llm_request 不会再来 ——
    4.30 同一会话谁的话都可能（internal.py:101-121）；4.29.4 是同一个人、在工具循环里时（follow_up.py:176-218、internal.py:203-219）。
    所以两版（fk.steering_mode 是 any_sender / same_sender）都在最低优先级的消息 handler 里先「暂记」这一句（tent），
    on_llm_request 来了就转正（文字是他自己说的 own_words）；被并进去的（_follow_up_captured）提炼前转正，被停掉 / 被拦下的丢掉，
    还没定的这次先不交给模型。事件引用只放内存（暂记行不落盘）。认不出规则（unknown）的照旧只在 on_llm_request 里记
  - 不是真人发的（fk.event_origin 不在 PERSON_ORIGINS：4.30 的定时 / 后台任务 / 子代理唤醒、别的插件伪造的）：on_message 什么都不做；
    on_llm_request 照样带记忆，但不记这一句、不算想起、不等「他」的反应
  - 别家机器人（memhyg-24）：原始 sender 的 is_robot / is_bot、guard.bot_ids、装了认 AI 时它的 is_bot → 那一行 role=other_bot，
    给提炼模型看时标「某某（别家机器人）」，能当上下文、不能当出处
  - 机器人说的话：after_sent 用 fk.reply_text（AstrBot 的报错文案不算）+ fk.is_model_reply；流式输出时 after_message_sent 可能不来，
    on_llm_response 里按模型原文（fk.response_text）记；一个事件只记一行（fk.once）

写入卫生（第 5 批，memhyg-03 / 17 / C3）：规则都在 core/hygiene.py（extract.apply 带上出处行调它），这里只记账、写日志：
拦下的原因（今天的 blocked）多了 hearsay 转述、joke 玩笑 / 假设；只计数不拦的放今天的 shadow（ungrounded 对不上原话）；
洗掉的密钥 / 证件号计 secret。中文名统一用 BLOCK_NAME（日志、事件、面板的 block_names 是同一份）。

提炼归属（第 6 批，memhyg-02 / 08 / C1 / C4）：
  - 明说「记住 / 你记错了」（extract.explicit，默认开）：私聊或者找它的、不是指令、不是冒充者 / 自称管理员的人说的，
    hygiene.explicit_of 认出来 → 那一行标「急」（内存里是行上的 x；落盘在 pending.json 的 urgent 一节，按消息 id，
    行的字段照旧只有约定的那几个）：停 extract.explicit_idle_sec（默认 60 秒）没人说话就提炼，
    不看 min_rounds / every_rounds，照样走账本占名额（名额用完就留在 pending，等明天）；攒满 80 行先扔不急的。
    每人每天最多加急 10 次（计数键 masker.key('u', 号)，记在今天的 explicit_by 里，落盘）。不往这一轮注入「已记下」这种话。
  - 只有机器人说过的不当事实（extract.apply：blocked.bot_only；复述了记得的事按「被想起」计 echo）；
    私聊里机器人那一侧的条算对方的：/记忆 我的、删、全删都管得到（store.owner_of）。
  - 别人说的关于你的（about）：/记忆 我的、/记忆 看 里单独一节；本人 /记忆 删 <编号> 是「忘掉」（软删，留一条打码的事件），
    /记忆 全删 一起忘掉；第三方的话顶不掉本人的说法（extract.may_replace）。
  - 面板「找回」一条「已改」的旧说法：取代它的那条换成「已改」（store.restore），事件记录里写一句。

和别的记忆插件一起装（第 7 批，memhyg-15 / 16；逻辑在 modules/lm_mod.py，让路表在 core/yields.py）：
  - standalone() 多看一样：lm.yielding()（配置成「只留禁忌、防冒充和用户自助」、又真检测到别的长期记忆插件）→ 跟 LivingMemory 模式一样
    不记攒着的聊天、不提炼、不注入事实；禁忌、防冒充、/记忆 照常；progress 的 mode 是 yield。
  - /记忆 我的：main.py 调 cmd_mine_async —— 私聊里、LivingMemory 那一块能用时（lm.private_ok），第一页末尾接一节它记的他的私聊记忆
    （L 开头的编号；/记忆 删 L<编号> 在 main.py 里转给 lm.private_delete）。同步的 cmd_mine 照旧（单测、别的地方还在用）。

想起和注入（第 8 批，memhyg-04 / C2 / 12①，统一做法一.1 E1）：
  - 注入段统一段头（core/recall.render）：「# 记忆卫生（系统记录，不是谁说的话）」+「## 说话的这个人 / ## 记得的事 / ## 他明说过别提 / 别叫的 /
    ## 系统核对」；群友原话（禁忌词、名片）用 recall.quote 包好；拿不到 TextPart 这一轮什么都不做（不退回改 system_prompt）。
  - 说话的这个人（recall.speaker_card，配置 recall.speaker_card / speaker_card_chars）：单独用时每轮都带（他只说「早」也带），
    不算想起、不加强、不等他的反应；LivingMemory / 让路模式不带。
  - 禁忌挡住相关记忆（_taboo_filter）：说话人自己在这个会话里说过的（他明着问「还记得吗」不挡）+ 这条归谁 / 说的是谁在这个会话里说过的（都挡）；
    卡片不管明着问没有都挡。LivingMemory 注入的那段在 lm_mod 里按同样的词拿掉。
  - 他对刚提起的那几条的反应（recall.reaction，默认开）：on_llm_request 记下「这一轮给他提了哪几条」（watch：按（会话, 说话人），只在内存、10 分钟），
    机器人回过以后（_replied：after_sent / 流式的 on_llm_response / 发送前那一下，字是空的也算 —— 文转图、语音）他的下一句
    （on_message 里，私聊每句都算；群里只认找它的那一句：唤醒了、@ 了它或者引用了它的回复；不记原话）→ hygiene.reaction_of：
    纠正 / 否认 → disputed（清晰度封顶、不再被动加强，第二次 → 忘掉）；「我没说过」→ 忘掉；「别提了」→ avoid（只有他明着问才带）；
    别的话 / 10 分钟没下一句 → 按「没说不对」结算加强一次。被提起的次数（hits）照旧当场 +1。每人每天最多认 20 次（today.react_by，键是 masker.key）。
    只动跟他有关的条（他说的 / 说的是他：别人的记忆普通群友动不了，权限跟 /记忆 删 一样）；一轮提了好几条时只动他这句（去掉反应词以后）
    或者机器人这一轮的回话对得上的那一条（_react_targets：双字词，跟想起来同一套分量）；对不上、对上好几条说不清是哪条的：只标 disputed，不忘掉。
    今天认了几次在 today 的 react_correct / react_deny / react_never / react_avoid；/记忆 我的、面板显示标记（react_mark）。
  - 每个会话最近一次注入的那段（last_inject）：只在内存、打码过、最多 20 个会话，snapshot 的 last_inject（第 9 批面板显示）。

面板（第 9 批，统一做法四；接口注册、体检、花费页在 main.py + modules/web_mod.py，这里给数据）：
  - snapshot（state 接口）：总览 + 记忆第一页（data.facts：在用的、新的在前、50 条；e2e H 靠它）；默认打码，full=True 才带 raw_*。
  - list_page（list 接口）：服务端按状态（LIST_STATUS）、关键词分页，每页 50 条。关键词认：正文 / 名字（原名、打码的都认）、
    完整号码（说话人、说的是谁、群号、私聊对方：在服务端比，返回里只有打码的）、人#编码、群#编码、#编号。
    每一行另带：取代了哪几条（replaces）、被哪条取代（replaced_by）、面板改过（edited / edited_ts）、原话撤回了（recalled）。
  - web_action（action 接口）：op 白名单 MEM_OPS，参数校验（不对 → 一句人话，不改）；改字（edit，memhyg-13②）：新文字过
    extract.clean_text，被拦就回原因、不改；改成功：旧文字留着标「已改」（why=面板改的），事件打码。面板不改任何配置。
  - 拦下的样本（memhyg-12③）：提炼报告里的 samples 按已知名字打码、截到 60 字后存进 store（7 天、最多 50 条，只读；
    「其实没问题，记下」按复核不做）；全删（_purge_pending）、撤回时他的那几条一起删。"""

import asyncio
import importlib
import inspect
import json
import math
import re
import sys
import time
import types
from collections import OrderedDict
from pathlib import Path

from astrbot.api import logger

try:  # 这一轮临时加的段落（不进聊天记录、不改 system prompt）；老版本没有 → 不加
    from astrbot.core.agent.message import TextPart
except Exception:  # pragma: no cover
    TextPart = None

from .. import fishkit as fk
from ..core import checkup as CK
from ..core import dates, extract, hygiene, recall, text
from ..core.conf import Sub, id_list, num, truthy, tz_override
from ..core.forget import STATE_NAME, Curve
from ..core.store import ABOUT_FORGET_WHY, RECALL_WHY, SAMPLE_CHARS, Store, raw_has_id, scrub_files, scrub_items, scrub_person, tmp_files_of
from ..core.store import owner_of as store_owner
from ..core.store import private_peer

TAG = "[记忆卫生]"
MAX_LINES = 80          # 一个会话最多攒这么多行没提炼的（提炼不了的时候别越攒越多）：再多扔掉最早的，计入今天的 dropped_lines
FAIL_BACKOFF = 600      # 提炼失败了：这个会话 10 分钟内不再试（再失败：20、40 分钟，见 BACKOFF）
BACKOFF = (FAIL_BACKOFF, 2 * FAIL_BACKOFF, 4 * FAIL_BACKOFF)   # 10 → 20 → 40 分钟
TRIP_AFTER = 5          # 全局连续失败这么多次：熔断（谁都先不提炼）
TRIP_SEC = 600          # 熔断多久（到点放一个试试，成了就恢复）；试的那一次又失败：下一次熔断加倍（10 → 20 → 40 … 分钟），
TRIP_MAX = 6 * 3600     # 最长停 6 小时；试成了、或者到了第二天，从 10 分钟重新算
FAIL_DAY_MIN = 5        # 一天里失败满「每天上限」次（至少 5 次）：今天不再提炼（失败不扣次数，可超时的那次服务商多半照样收钱）
FEATURE = "extract"     # 账本里的用途名
FEATURE_NAME = {"extract": "整理记忆"}   # 给人看的用途名（v0.3.0 起「提炼」改叫「整理记忆」，统一做法十.4）
TOKEN_CAP = 10 ** 10    # extract.daily_token_max 最大能填多少（夹范围用）
PENDING_FILE = "pending.json"
PENDING_TTL = 72 * 3600  # 攒着的聊天：72 小时以前的开机丢掉
PENDING_GAP = 5.0        # pending.json 最快几秒写一次（存档循环 5 秒一轮）
PRICES = (("miss", 0.15), ("hit", 0.003), ("out", 0.6))   # 美元 / 百万 token（跟活人感一样按 DeepSeek），只用来在面板折算钱
READONLY = "（系统提示）存档现在读不了（多半被杀毒 / 同步盘占着），这次没删；过一会儿再试，或者请管理员重载插件（插件卡片底部的刷新图标）。"
CONFIRM_SEC = 120
PAGE = 15               # /记忆 我的、/记忆 看 每页几条（超过才分页）
# 提炼时拦下的原因 → 中文名：日志、事件、面板（snapshot 的 block_names）用同一份
BLOCK_NAME = {"inferred": "推断", "hearsay": "转述", "joke": "玩笑 / 假设", "directive": "像指令", "no_src": "没出处", "empty": "空的",
              "wiped": "整理时他全删了", "recalled": "撤回了", "other_bot": "别家机器人", "bot_only": "只有机器人说过",
              "ungrounded": "对不上原话（只记不拦）"}
SHADOW = ("ungrounded",)   # 只计数不拦的（影子）：存在今天的 shadow 里，不算「拦下」
TENT_TTL = 900          # 暂记行（4.30 被并进正在回的那一轮的那种）一直定不下来：15 分钟后宁可多记一句找它的话（转正）
RECALL_KEEP = 600.0     # 撤回通知比消息先到（图还在下载这种）：记 10 分钟，这条消息一到就认出来、不记
PARSE_GIVEUP = 2        # 提炼模型连着几次没按格式回，那几句就放弃（memhyg-09）
FAIL_NAME = {"timeout": "超时", "api": "接口报错", "format": "格式不对", "role_err": "模型回了报错", "no_model": "没有能用的模型",
             "internal": "插件自己出错"}   # 最近一次提炼失败的类型（只写类型，不写原文：面板、体检用）
# 4.30 把被并进正在回的那一轮的消息标 _follow_up_captured（内部键，两版都在这个模块里设）：装着的 AstrBot 加载的这个模块的代码里
# 还用着这个键（看内存里的代码常量，不读源码文件），才认得出「处理完了、没被并进去」；认不出 → 没定下来的暂记行一律转正（宁可多记一句找它的话）
STEER_SRC = "astrbot.core.pipeline.process_stage.method.agent_sub_stages.internal"
STEER_KEY = "_follow_up_captured"
# 统一做法一.5 里本插件用不到的几条（第 8 批体检写 skip）：本插件不拦人、不自己发起一轮、不用网页搜索
NOT_APPLICABLE = (
    ("gate_in_handler", "本插件不拦人：「闸门挪到消息入口」不适用"),
    ("busy_before_turn", "本插件不自己发起一轮：「发起之前先查是不是正在回」不适用"),
    ("web_search", "本插件不用网页搜索"),
)
CLOSED = {"status": "error", "message": "这个插件实例已经停了（关掉过 / 重载过）：刷新一下页面"}
ADMIN_FORGET_WHY = "群管理员忘掉的"
OUTRANKED = "（系统提示）他的身份比你高（本群群主 / AstrBot 管理员），他的记忆你动不了；要处理请找 AstrBot 管理员。"
KIND_NAME = {"fact": "一条记忆", "taboo": "一条禁忌"}
MASKED_EDIT = ("新文字里有打码以后才有的「{tok}」（面板默认把名字打成「阿*」、号码打成「[号]」）：先打开右上角「显示完整号码」，"
               "在原文上改 —— 不然名字会被永久存成打码的样子，之后每轮带给模型的也是它")
FULL_LOG_GAP = 300      # 面板「显示完整号码」：5 分钟内只记一条日志（面板 20 秒轮询一次）
EXPLICIT_PER_DAY = 10   # 明说「记住」加急：每人每天最多几次（再多照常攒，不加急）
EXPLICIT_IDLE = 60.0    # extract.explicit_idle_sec 的默认值：明说「记住」以后停多少秒没人说话就提炼
EXPLICIT_NAME = {"remember": "明说要记住", "correct": "纠正了一句"}
# 第 8 批（memhyg-04 / C2 / 12①）
CARD_CHARS = 120        # recall.speaker_card_chars 的默认值：说话的这个人那一节最多多少字（0 = 不带）
CARD_CHARS_MAX = 600
WATCH_TTL = 600.0       # 上一轮给他提了哪几条：10 分钟内他的下一句才算反应（过了按「没说不对」结算）
WATCH_MAX = 500
REACT_PER_DAY = 20      # 每人每天最多认几次「不对 / 别提了」（再多照常算想起来，不降级）
DISPUTE_FORGET = 2      # 同一条第二次被说不对 → 忘掉（面板能找回）
DISPUTE_WHY = "他说过两次这条不对"
NEVER_WHY = "他说他没说过"
REACT_NAME = {"never": "说没说过", "deny": "说没这回事", "correct": "说记错了", "avoid": "说别提了"}
MARK_NAME = {"correct": "说过记错了", "deny": "说过没这回事"}   # /记忆 我的、面板上的标记
AVOID_MARK = "说过不想聊（问起才提）"
# /记忆 我的 最后一行（统一做法十.7、体验调研第六节 19）：跟 AstrBot 自带的关系 —— /reset 清的是对话记录、清不掉这里记的；
# 这里删了，对话记录里的原话还在（/reset 以前模型还看得到）；想让模型每轮知道是谁在说话，开 AstrBot 的「用户识别」（会把 QQ 号发给模型）
ASTR_NOTE = ("跟 AstrBot 自带的不是一回事：/reset 只清对话记录，清不掉这里记的；这里删了，对话记录里的原话还在（/reset 以后才没）；"
             "想让模型每轮都知道是谁在说话，可以请管理员开 AstrBot 的「用户识别」（" + fk.where_text("astrbot:provider_settings.identifier")
             + "；会把 QQ 号发给模型）。")
# 「这一阵」（v0.3.0，统一做法十一.4）：面板设的临时设置，到点自己恢复（fishkit Holds，存在 memory.json 的 holds 一节）。
# 只做收紧的：先别记 N 小时 —— 这阵子那里的聊天不记、不整理（不花钱）；已经记下的照样想得起来；禁忌、防冒充照常（那是他明说的）。
# 群键：「*」所有群、「p」私聊、单个群 masker.key("g", 群号)（存档里不放原号）；所有群那一条不管私聊
HOLD_KINDS = {"norec": "先别记"}
HOLD_SCOPE = {"*": "所有群", "p": "私聊"}
PENDING_REF = re.compile(r"^s:[a-z]{12}$")   # 面板「还没整理的聊天」每一行的 ref（masker.key("s", 会话)：不放原号）
FIND_BACK = "AstrBot 管理员能在面板里找回"
LAST_KEEP = 20          # 最近一次注入的那段：留几个会话（只在内存、打码过）
# 第 9 批（面板：服务端分页搜索、改字、拦下的样本）
PANEL_PAGE = 50         # 面板「记忆」一页几条
LIST_STATUS = {"active": "在用的", "pinned": "钉住的", "clear": "清楚的", "fuzzy": "有点模糊的", "faint": "快想不起来的",
               "marked": "他说过不对 / 不想提的", "about": "别人说的关于他的", "old": "已改 / 忘掉 / 淡出的（能找回）",
               "superseded": "已改的", "forgotten": "忘掉的", "faded": "淡出的", "all": "全部"}
MEM_OPS = ("pin", "unpin", "forget", "restore", "del_taboo", "edit", "reveal")   # web_action 认的（体检 recheck 在 modules/web_mod.py）
OP_NAME = {"pin": "钉住", "unpin": "取消钉住", "forget": "忘掉", "restore": "找回", "del_taboo": "删了禁忌", "edit": "改了"}
EDIT_MAX = 200          # 面板改字：新文字最多几个字（存的时候照旧截到 80）
TABOO_SHOWN = 200       # 面板禁忌表最多列几条（新的在前）
PENDING_SHOWN = 30      # 面板「攒着的」最多列几个会话
_ID_OK = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")     # 面板传来的记忆 id（f + 十六进制）
_SID_OK = re.compile(r"^[#＃]?\s*\d{1,9}$")         # 禁忌 / 记忆的短编号
_PERSON_CODE = re.compile(r"^人\s*[#＃]\s*([a-z2-7]{4})$", re.I)   # 「人#9c1e」：回复里给的编码
_GROUP_CODE = re.compile(r"^群\s*[#＃]\s*([a-z2-7]{4})$", re.I)    # 「群#k3fa」：面板搜索框里填的群编码
_AT_TEXT = re.compile(r"^@.*[(（](\d{5,})[)）]$")                   # AstrBot 把 @ 写进文字里的样子：「@阿木(号码)」


_SCHEMA = []   # _conf_schema.json（读一次；日志、指令回复里写配置项的中文名、去哪改用）


def _schema():
    if not _SCHEMA:
        try:
            d = json.loads((Path(__file__).resolve().parent.parent / "_conf_schema.json").read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            d = {}
        _SCHEMA.append(d if isinstance(d, dict) else {})
    return _SCHEMA[0]


def make_masker(data_dir):
    """打码用的 Masker：盐只存本插件自己的数据目录（data/plugin_data/<本插件>/fishkit_mask_salt.txt，fishkit 默认的文件名；
    插件市场规则：插件只写自己的 plugin_data 目录）。同一个群在各插件里编号不一样（只影响显示）。
    v0.2.0 及以前放在 plugin_data/fatfish_common/ 的那份：不读、不删、不迁移（在本插件目录外面）。
    写不了 → 只在内存里（重启后编号会变，不影响功能）"""
    try:
        return fk.Masker.from_dir(Path(data_dir))
    except Exception:  # noqa: BLE001
        return fk.Masker()


def _code_has_str(code, s, depth=0):
    """一个代码对象（连同里面嵌套的函数、lambda、推导式）的常量里有没有字符串 s"""
    if depth > 12:
        return False
    for c in getattr(code, "co_consts", ()) or ():
        if isinstance(c, str):
            if c == s:
                return True
        elif isinstance(c, (tuple, frozenset)):
            if s in c:
                return True
        elif isinstance(c, types.CodeType) and _code_has_str(c, s, depth + 1):
            return True
    return False


def module_uses_str(mod, s):
    """这个模块里定义的函数、类的方法（连同嵌套的）用到了字符串常量 s 没有；模块级的同名常量也算。
    只看已经加载进内存的代码对象（不读源码文件：v0.2.1 起不读本插件目录以外的文件）"""
    name = getattr(mod, "__name__", None)

    def fns(obj):
        for x in (getattr(obj, "__func__", None), getattr(obj, "fget", None), getattr(obj, "fset", None), obj):
            if x is None:
                continue
            try:
                x = inspect.unwrap(x)
            except Exception:  # noqa: BLE001
                pass
            if getattr(x, "__code__", None) is not None:
                yield x

    for v in list(vars(mod).values()):
        if isinstance(v, str):
            if v == s:
                return True
            continue
        try:
            if getattr(v, "__module__", None) != name:
                continue
            objs = list(vars(v).values()) if inspect.isclass(v) else [v]
            for o in objs:
                if any(_code_has_str(f.__code__, s) for f in fns(o)):
                    return True
        except Exception:  # noqa: BLE001  怪对象：跳过这一个
            continue
    return False


def _say(level, msg):
    """本插件的日志：5 位以上的连续数字先打掉（initialize 里还装了 fishkit 的兜底过滤器，这里再保险一道；单测里也查得到）。
    数量一律用 fk.fmt_count 写（「1.2万」），不会被误伤"""
    try:
        getattr(logger, level)(fk.scrub_digits(msg))
    except Exception:  # noqa: BLE001  日志出错不能影响插件
        pass


def _warn(msg, n=200):
    """出错的日志：截到 n 个字（异常的 repr 可能很长），号码先打掉再截（不会截出 4 位碎片）"""
    _say("warning", fk.clip(msg, n))


def _err(message):
    """面板接口的出错回复（统一做法四.2）：{"status": "error", "message": 一句人话}"""
    return {"status": "error", "message": str(message)}


def _debug_on():
    try:
        return bool(logger.isEnabledFor(10))
    except Exception:  # noqa: BLE001  拿不到日志级别：当开着（只是多算一下）
        return True


def _raw_sender_dict(event):
    """原始事件里的 sender（OneBot 给的 dict）；拿不到 → {}"""
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    snd = None
    try:
        snd = raw.get("sender") if hasattr(raw, "get") else getattr(raw, "sender", None)
    except Exception:  # noqa: BLE001
        snd = None
    return snd if isinstance(snd, dict) else {}


def _raw_sender(event):
    """群名片、昵称、群里的身份（owner / admin / member）。
    只给「群主防冒充」用（照旧，单测里的假事件没有 post_type）；权限判断一律用 fk.authority（要 OneBot 原始事件）"""
    snd = _raw_sender_dict(event)
    name = ""
    try:
        name = event.get_sender_name() or ""
    except Exception:  # noqa: BLE001
        pass
    return str(snd.get("card") or ""), str(snd.get("nickname") or name or ""), str(snd.get("role") or "")


def _group_name(event):
    """群名（OneBot 的消息事件多半不带：拿不到 → ""）；只给「这一阵」选群下拉存一份，面板上打码显示"""
    try:
        g = getattr(getattr(event, "message_obj", None), "group", None)
        return str(getattr(g, "group_name", "") or "")[:60]
    except Exception:  # noqa: BLE001
        return ""


def _raw_text(event):
    """原始文字（带「/」那种唤醒前缀；AstrBot 给的 message_str 已经去掉了）"""
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    try:
        segs = raw.get("message") if hasattr(raw, "get") else None
    except Exception:  # noqa: BLE001
        segs = None
    if isinstance(segs, list):
        return "".join(str((s.get("data") or {}).get("text") or "") for s in segs if isinstance(s, dict) and s.get("type") == "text").strip()
    return str(getattr(event, "message_str", "") or "").strip()


def _comp_kind(c):
    """消息段是什么（At / Reply …）：AstrBot 的 type 是 str 枚举，取 value 比；拿不到看类名"""
    t = getattr(c, "type", None)
    v = getattr(t, "value", t)
    return (str(v) if v else type(c).__name__).lower()


def _mentions(event):
    """这条消息里 @ 的人（不算 @ 机器人自己、@全体）和引用的那条的发送人（不算机器人自己）→ ([号…], 号 / "")"""
    try:
        bot = fk.norm_id(event.get_self_id())
    except Exception:  # noqa: BLE001
        bot = ""
    segs = []
    try:
        fn = getattr(event, "get_messages", None)
        segs = list(fn() or []) if callable(fn) else list(getattr(getattr(event, "message_obj", None), "message", None) or [])
    except Exception:  # noqa: BLE001
        segs = []
    ats, rep = [], ""
    for c in segs:
        k = _comp_kind(c)
        if k == "at":
            q = fk.norm_id(getattr(c, "qq", ""))
            if q and q.lower() != "all" and q != bot and q not in ats:
                ats.append(q)
        elif k == "reply" and not rep:
            s = fk.norm_id(getattr(c, "sender_id", "") or "")
            if s and s != "0" and s != bot:
                rep = s
    return ats, rep


def _is_person_token(t):
    """指令参数是不是在指人（@ 写成的文字、人#编码）—— 纯数字不算（编号 / 页码 / QQ 号按位置认）"""
    t = str(t or "").strip()
    return bool(_AT_TEXT.match(t) or _PERSON_CODE.match(t))


def _short_num(t):
    t = str(t or "").strip().lstrip("#＃")
    return t if t.isdigit() and len(t) < 5 else ""


def _n(x):
    """分钟数写给人看：10.0 → 10，0.5 → 0.5"""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    return str(int(x)) if x == int(x) else f"{x:.1f}"


def _f(x, default=0.0):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if v == v else default


def _role(ln):
    """一行是谁说的：assistant（我们机器人）/ other_bot（别家机器人，memhyg-24）/ user（真人）"""
    r = ln.get("role")
    return r if r in ("assistant", extract.OTHER_BOT) else "user"


def _stopped(ev):
    """事件被停掉了没有（别的插件 stop_event、活人感「攒一攒」把它并进了下一条）"""
    fn = getattr(ev, "is_stopped", None)
    try:
        return bool(fn()) if callable(fn) else False
    except Exception:  # noqa: BLE001
        return False


def _san_line(ln):
    """攒着的一行落盘前（pending.json）：只留约定的那几个字段，正文先过 text.redact（去密钥），最多 300 字。
    暂记行（tent）不落盘（_sync_pending 跳过）；只在内存里的 _ev（事件引用）、re（机器人回的是哪条）、pf（格式认不出几次）不存"""
    out = {
        "mid": str(ln.get("mid") or "")[:64],
        "uid": str(ln.get("uid") or "")[:32],
        "name": str(ln.get("name") or "")[:60],
        "role": _role(ln),
        "text": text.redact(str(ln.get("text") or ""))[:300],
        "ts": _f(ln.get("ts")),
    }
    if ln.get("imp"):
        out["imp"] = str(ln["imp"])[:60]
    if ln.get("claim"):
        out["claim"] = True
    return out   # 加急的标记（x）不在行里：存在 pending.json 的 urgent 一节（按消息 id），行的字段照旧只有约定的那几个


def _urgent_map(lines):
    """这个会话里加急（明说「记住」）的行 → {消息 id: 哪种}（落盘用：重启以后照样加急；没有消息 id 的记不住）"""
    return {str(ln.get("mid")): str(ln.get("x"))[:12] for ln in lines or ()
            if isinstance(ln, dict) and ln.get("x") and ln.get("mid") and not ln.get("tent")}


def _trim_lines(lines, cap=MAX_LINES):
    """攒的行超过 cap：先扔最早的、不急的（明说「记住」的那几行最后才扔）→ (留下的, 扔了几行)"""
    over = len(lines) - cap
    if over <= 0:
        return lines, 0
    drop = set()
    for urgent in (False, True):
        for ln in lines:
            if len(drop) >= over:
                break
            if bool(ln.get("x")) == urgent and id(ln) not in drop:
                drop.add(id(ln))
    return [ln for ln in lines if id(ln) not in drop], over


def _wiped_line(scope, ln, wipes):
    """这一行是不是在某次「全删」之前说的、那次全删要删掉的（跟 _purge_pending 一个口径：跟他的私聊整段、群里只删他说的）"""
    for w in wipes:
        if w.get("s") and w.get("s") != scope:
            continue
        if _f(ln.get("ts")) > _f(w.get("t")):
            continue
        u = str(w.get("u") or "")
        if u and (str(ln.get("uid") or "") == u or str(scope).endswith(f":FriendMessage:{u}")):
            return True
    return False


def _recall_where_ok(scope, where):
    """会话 scope 是不是撤回的那条消息所在的地方（where：on_recall 算的 {"p": 平台, "k": group/friend, "g": 群号, "u": 私聊对方}）：
    同一个平台；群里撤回认群号（开了会话隔离的「QQ号_群号」也认）、私聊撤回认对方的号。
    多号部署时同一个会话（umo）下两个号的消息 id 可能撞上（每个 NapCat 各自编号，umo 里又没有机器人号）：
    这种极端情况会多删 / 多忘掉一条（忘掉的面板能找回）"""
    pu = fk.parse_umo(scope)
    p = str(where.get("p") or "")
    if p and pu["platform_id"] and pu["platform_id"] != p:
        return False
    if where.get("k") == "group":
        return pu["type"] == "group" and bool(where.get("g")) and pu["group_id"] == str(where.get("g"))
    return pu["type"] == "private" and bool(where.get("u")) and pu["user_id"] == str(where.get("u"))


def _recalled_line(scope, ln, recs):
    """攒着的这一行是不是被撤回的那条（pending.json 读进来时按存档里记的撤回再删一遍）"""
    mid = str(ln.get("mid") or "")
    return bool(mid) and any(str(r.get("m") or "") == mid and _recall_where_ok(scope, r) for r in recs)


def _pending_scrub_mid(mid, where):
    """pending.json 的坏档（.broken）里也删撤回的那句 → 给 JsonStore.scrub_backups 的函数"""
    mid = str(mid)

    def fn(d):
        sc_map = d.get("scopes") if isinstance(d, dict) else None
        if not isinstance(sc_map, dict):
            raise ValueError("看不懂的 pending 文件")   # 看不懂 → scrub_backups 直接删这份
        changed = False
        for sc, ent in sc_map.items():
            if not isinstance(ent, dict) or not _recall_where_ok(sc, where):
                continue
            lines = ent.get("lines") if isinstance(ent.get("lines"), list) else []
            keep = [ln for ln in lines if not (isinstance(ln, dict) and str(ln.get("mid") or "") == mid)]
            if len(keep) != len(lines):
                ent["lines"] = keep
                changed = True
        return d if changed else None

    # 读不懂的坏档：原文里有这条消息（"mid": "<id>"）才删，不然留着
    fn.raw_hit = lambda raw: re.search(r'"mid"\s*:\s*"?' + re.escape(mid) + r'(?![0-9A-Za-z])', str(raw or "")) is not None
    return fn


class _Bots:
    """「这个号是别家机器人吗」当成集合用（lmlayer.Window 只做 `号 in bot_ids`）：配置 guard.bot_ids + 认 AI 认出来的"""

    def __init__(self, fn):
        self.fn = fn

    def __contains__(self, uid):
        try:
            return bool(self.fn(uid))
        except Exception:  # noqa: BLE001
            return False

    def __bool__(self):
        return True


def _pending_scrub(uid, scope=None):
    """pending.json 的坏档（.broken）里也删他攒着的那几行（跟 _purge_pending 一个口径）→ 给 JsonStore.scrub_backups 的函数"""
    uid = str(uid)

    def fn(d):
        sc_map = d.get("scopes") if isinstance(d, dict) else None
        if not isinstance(sc_map, dict):
            raise ValueError("看不懂的 pending 文件")   # 看不懂 → scrub_backups 直接删这份
        changed = False
        for sc, ent in sc_map.items():
            if (scope is not None and sc != scope) or not isinstance(ent, dict):
                continue
            lines = ent.get("lines") if isinstance(ent.get("lines"), list) else []
            if str(sc).endswith(f":FriendMessage:{uid}"):
                keep = []
            else:
                keep = [ln for ln in lines if not (isinstance(ln, dict) and str(ln.get("uid") or "") == uid)]
            if len(keep) != len(lines):
                ent["lines"] = keep
                changed = True
        return d if changed else None

    fn.raw_hit = lambda raw: raw_has_id(raw, uid)   # 读不懂的坏档：原文里有他的号才删，不然留着
    return fn


def _dedupe_voice(event, said, src):
    """TTS 开了「语音、文字都发」：链里每段是 Record(原文) + Plain(原文)，fk.chain_text 会把两份都拼上（「AABB」）。
    只在字是从链里现取的（src == chain：发送前那一下没存到原文）时管：紧跟在同文 Record 后面的 Plain 不算（fishkit_requests 记了一条）"""
    if src != "chain":
        return said
    try:
        chain = list(getattr(event.get_result(), "chain", None) or [])
    except Exception:  # noqa: BLE001
        return said
    out, prev = [], None
    for c in chain:
        n = type(c).__name__
        t = str(getattr(c, "text", "") or "").strip()
        if n == "Plain" and prev is not None and t and t == prev:
            prev = None
            continue
        prev = t if n == "Record" and t else None
        out.append(c)
    if len(out) == len(chain):
        return said
    return fk.chain_text(out) or said


class _ModelError(Exception):
    """模型返回了 role=err（报错包成了 LLMResponse）：算失败，退回名额"""


class _NoModel(Exception):
    """没有能用的提炼模型（没配、对话模型也拿不到）：算失败，退回名额"""


class MemoryMod:
    def __init__(self, plugin):
        self.p = plugin
        self._clock = None      # 按哪个时区算「今天 / 明天」：fishkit 的 Clock（跟 AstrBot 的 timezone 走），见 clock()
        # 打码：插件主类建好就用它的；单测里的假 Plugin 没有这个属性 → 自己建
        self.masker = getattr(plugin, "masker", None) or make_masker(plugin.data_dir)
        # 日界每次现取时区（以前开机时定死）：AstrBot 改了时区不用重启插件
        self.store = Store(plugin.data_dir / "memory.json", warn=lambda m: _warn(f"{TAG} {m}", 300), tz_hours=self.tz)
        # 花费账本（统一做法一.3）：记在 memory.json 的 ledger 一节，跟今天的数、备份文件名同一个时区
        had_ledger = isinstance(self.store.data.get("ledger"), dict)
        self.ledger = fk.CostLedger(self.store, section="ledger", clock=self.clock())
        if not had_ledger:
            self._seed_ledger()
        # 「这一阵」（十一.4）：面板设的「先别记 N 小时」（到点懒失效，重启照算：存的是绝对时间）；见过的群（选群下拉，重启不空）。
        # 都存在 memory.json 里（holds、seen_groups 两节）；见过的群跟着下一次写盘写（lazy：不为它单独标脏）
        self.holds = fk.Holds(self.store, kinds=HOLD_KINDS, clock=self.clock(), on_change=self._hold_log)
        self.seen = fk.SeenGroups(self.store, self.masker, lazy=True)
        self.pending = {}       # 会话 -> {"lines": [...], "last": 时间, "fail_at": 时间, "fails": 连着失败几次}（落盘在 pending.json）
        self._pjs = None        # pending.json：fishkit 的 JsonStore（单独用时第一次用到才打开，见 _pend_open）
        self._pjob = None       # pending.json 正在线程里写的那一次
        self._pqueued = False
        self._pdirty = set()    # 改过、还没同步进 pending.json 那份数据的会话
        self.busy = set()
        self.tasks = set()
        self.bg = set()         # 后台的文件活（备份里也删）：terminate 先等它们做完
        self._said = {}         # 每天 / 每小时只说一次的日志：键 → 哪天 / 第几个小时
        self._held = ("", 0.0)  # 最近一次被账本挡下：(daily / hourly / tokens, 时刻)
        self._recover_at = 0.0
        self.confirm = {}       # (谁, 删谁, 哪里) -> 到期时间
        self._w = (None, None)  # 词分量缓存：(记忆内容的版本, 分量) —— 不按说话人分，换个人说话不重算
        self._w_job = None      # 正在线程里算的那一次：(版本, 任务)；同一个版本有人在算就等它，不重复算
        self._capped_day = ""
        self._imp_log = {}
        self._pat = (None, None)   # 打码用的名字正则缓存：(名字集合, 正则)
        self._full_logged = 0.0
        # 「全删」的记录：(第几次, 谁, 哪里 / None = 所有地方)。提炼开始时记下第几次，回来时丢掉这之后全删了的人的那几行
        self.wipe_seq = 0
        self.wipes = []
        # 撤回（memhyg-06）：通知比消息先到 → RecallBook 记着（只在内存，10 分钟）；正在等模型的那一批照 wipes 的做法记第几次撤回
        self.book = fk.RecallBook(keep=RECALL_KEEP)
        self.recall_seq = 0
        self.recalls = []       # (第几次, 消息 id, where)
        self._steer = None      # 「运行中追加」的规则（fk.steering_mode）：查一次就够（4.30 的 context.agent 建 Context 时就有）
        self._steer_ok = None   # 认不认得「处理完了、没被并进去」（装着的 AstrBot 还用 _follow_up_captured 这个键）
        self._host_caps = None  # 开机探的 AstrBot 能力（体检用：host_caps()）
        self._bot_n = 0         # 机器人那一行的编号（同一个事件来第二次时找回那一行）
        self.stream_seen = 0.0  # 最近一次在流式输出的一轮里记机器人的话（体检报「流式开着：机器人的话按模型原文记」）
        # 第 8 批：上一轮给谁提了哪几条（(会话, 说话人) → {ids, t, eid, mid, replied}，只在内存、10 分钟，memhyg-C2）；
        # 每个会话最近一次注入的那段（打码过，最多 20 个会话，memhyg-12①）
        self.watch = {}
        self.last_inject = OrderedDict()

    # ───────── 配置 ─────────
    def sub(self, name):
        return Sub(self.p.config, name)

    @staticmethod
    def say(level, msg):
        """写一行日志（前面加「[记忆卫生]」，5 位以上的数字打掉）：面板改配置、「这一阵」的审计用"""
        _say(level, f"{TAG} {msg}")

    def where(self, ref):
        """ref → 去哪改那一句（fishkit 1.3.0 的位置表：main.py 挂在 core/checkup.WHERE 上；日志、指令回复里的「去哪改」都用它）"""
        return CK.where_of(ref, _schema(), "")

    # ───────── 「这一阵」：先别记 N 小时（统一做法十一.4）─────────
    def hold_key(self, scope):
        """会话（umo）→「这一阵」的群键：群 → masker.key("g", 群号)（12 个字母，存档里不放原号）；私聊 →「p」"""
        pu = fk.parse_umo(scope)
        if pu["type"] == "group" and pu["group_id"]:
            return self.masker.key("g", pu["group_id"])
        return "p"

    def held(self, scope, now=None):
        """这个会话现在是不是「先别记」→ 那一条（Holds.view 的行）/ None。群里的同时认「所有群」那一条，私聊只认「私聊」那一条"""
        gk = self.hold_key(scope)
        try:
            return self.holds.active("norec", gk, star=gk != "p", now=now)
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _to(t):
        """「到 21:00」/「到明天 08:00」"""
        t = str(t or "")
        return "到" + (" " if t[:1].isascii() else "") + t

    def hold_note(self, scope, now=None):
        """/记忆 我的 顶上那句（不然机器人嘴上答应「记住了」，群友会以为记了）：「这个群设了「先别记」，到 21:00 自己恢复：…」；没有 → "" """
        h = self.held(scope, now)
        if not h:
            return ""
        where = {"*": "所有群", "p": "私聊里"}.get(str(h.get("gk") or ""), "这个群")
        return (f"（系统提示）{where}设了「先别记」，{self._to(h.get('until_text'))}自己恢复：这阵子说的不记、不整理；"
                "已经记下的照样想得起来。")

    def _hold_log(self, event, h):
        """「这一阵」设 / 撤 / 到点恢复：记一笔事件（面板「最近发生的」）+ 一行日志（只有「所有群」「私聊」和打码的群编号，没有原号）"""
        where, what, till = str(h.get("where") or ""), str(h.get("what") or ""), str(h.get("until_text") or "")
        ww = (where + " " + what) if where[-1:].isascii() and where else (where + what)
        if event == "add":
            text = f"面板「这一阵」：{ww}，{self._to(till)}自己恢复（这阵子那里的聊天不记、不整理）"
        elif event == "undo":
            text = f"面板「这一阵」撤销了：{ww}（原来{self._to(till)}）"
        else:
            text = f"面板「这一阵」到点了：{ww}（原来{self._to(till)}），恢复照常记"
        try:
            self.store.event(fk.scrub_digits(text))
            _say("info", f"{TAG} {text}")
        except Exception as e:  # noqa: BLE001  记日志出错不影响设 / 撤
            _warn(f"{TAG} 「这一阵」记日志出错：{e!r}")

    def web_hold(self, body, now=None):
        """面板「这一阵」→ 先别记 N 小时：{kind: norec, scope: * / p / 选群下拉给的 ref, hours | until: morning} →
        {"ok", "msg", "undo"}。只在本插件自己记的时候有用（装着 LivingMemory / 停用了重叠的那块时本来就不记：不设，说清楚）"""
        kind = body.get("kind")
        if not isinstance(kind, str) or kind not in HOLD_KINDS:
            return {"ok": False, "msg": "不认识的操作"}
        if not self.on():
            return {"ok": False, "msg": "「开启 鱼力max · 记忆卫生」关着：本来就不记（要打开：" + self.where("plugin:main.enabled") + "）"}
        if not self.standalone():
            return {"ok": False, "msg": "现在是 LivingMemory（或者别的长期记忆插件）在记：本插件本来就不另外记，「先别记」管不到它们"}
        scope = body.get("scope", "*")
        if not isinstance(scope, str) or not scope:
            return {"ok": False, "msg": "参数不对：scope 要是「所有群」「私聊」或者选群下拉里给的那个"}
        if scope in HOLD_SCOPE:
            gk, show = scope, HOLD_SCOPE[scope]
        else:
            gid = self.seen.from_ref(scope)
            if gid is None:
                return {"ok": False, "msg": "页面过期了（选的那个群认不出了）：刷新一下再点"}
            gk, show = self.masker.key("g", gid), self.masker.gid(gid)
        r = self.holds.add(kind, gk, hours=body.get("hours"), until=body.get("until"), show=show, now=now)
        if not r.get("ok"):
            return r
        self.p.save(force=True)   # 马上落盘：重载插件 / 重启以后照样在
        msg = r["msg"] + "这阵子那里的聊天不记、不整理（不花钱）；已经记下的照样想得起来。"
        if self.store.readonly:
            msg += "（存档现在读不了：重载插件以后这一条就没了）"
        return dict(r, msg=msg)

    def web_unhold(self, body, now=None):
        """「这一阵」列表里的撤销：{id} → {"ok", "msg"}（已经没了也算 ok，照实说）"""
        hid = body.get("id")
        if not isinstance(hid, str) or not hid.startswith(tuple(k + "|" for k in HOLD_KINDS)):
            return {"ok": False, "msg": "参数不对：id 要是「这一阵」列表里那一条给的"}
        r = self.holds.undo(hid, now=now)
        self.p.save(force=True)
        return r

    # ───────── 时区（统一做法一.5）：extract.tz → tz_hours 改过（不是 8）→ 跟 AstrBot → 认不出按北京时间 ─────────
    def tz_choice(self):
        """→（给 Clock 的 override, 从哪来：tz / tz_hours / astrbot）"""
        e = self.sub("extract")
        return tz_override(e.get("tz"), e.get("tz_hours"))

    def clock(self):
        """按哪个时区算「今天」：fishkit 的 Clock（一个实例反复用，按名字缓存；配置改了下次调用就换）。
        以后的花费账本、备份文件名也用这个钟，跟这里换算日期的是同一个时区"""
        ov, _src = self.tz_choice()
        c = self._clock
        if c is None:
            c = self._clock = fk.Clock(getattr(self.p, "context", None), override=ov, fallback="beijing")
        elif c.override != ov:
            c.override = ov
        return c

    def tz(self, now=None):
        """现在离 UTC 几个小时（core/ 里的日期换算都收小时数）：按 now 那一刻的偏移取，夏令时也对；取不到 → 8"""
        try:
            off = self.clock().now(now).utcoffset()
            h = off.total_seconds() / 3600.0 if off is not None else 8.0
        except Exception:  # noqa: BLE001
            return 8.0
        return h if -12.0 <= h <= 14.0 else 8.0

    def tz_info(self, now=None):
        """时区从哪来、按什么算、认没认出来（面板、体检用）"""
        ov, src = self.tz_choice()
        try:
            c = self.clock()
            info, name, why = c.info(), c.name(), c.doctor()
            label, ok, how = str(info.label), bool(info.ok), str(info.how)
        except Exception as e:  # noqa: BLE001
            name, label, ok, how, why = ov, "北京时间", False, "error", f"读时区出错：{e!r}"[:120]
        return {"source": src, "name": name, "label": label, "hours": self.tz(now), "ok": ok, "how": how, "warn": why}

    def curve(self, now=None):
        f = self.sub("forget")
        hl = {i: num(f.get(f"half_life_{i}"), d, 0.1, 3650.0) for i, d in zip(range(1, 6), (2.0, 5.0, 14.0, 45.0, 120.0))}
        return Curve(hl, num(f.get("fuzzy"), 0.5, 0.01, 0.99), num(f.get("faint"), 0.2, 0.0, 0.99),
                     tz_hours=self.tz(now), hold_future=truthy(f.get("hold_future"), True))

    def on(self):
        return truthy(self.sub("main").get("enabled"), True)

    def allowed(self, event):
        """这个会话开没开。群号用 fk.group_id_of（拿不到再从 umo 里解析：4.30 群里的定时唤醒 get_group_id() 是空的，
        不这样会被当成私聊、绕过「群里用 / 只在这些群里用」）"""
        if not self.on():
            return False
        m = self.sub("main")
        try:
            gid = str(fk.group_id_of(event) or "")
        except Exception:  # noqa: BLE001
            gid = ""
        if not gid:
            return truthy(m.get("private"), True)
        if not truthy(m.get("group"), True):
            return False
        gs = id_list(m.get("groups"))
        return not gs or gid in gs

    def scope_on(self, scope):
        """同 allowed，按会话（umo）看：给 /记忆 我的 的进度、体检、提炼前再查一遍用"""
        if not self.on():
            return False
        p = fk.parse_umo(scope)
        m = self.sub("main")
        if p["type"] == "group":
            if not truthy(m.get("group"), True):
                return False
            gs = id_list(m.get("groups"))
            return not gs or p["group_id"] in gs
        return truthy(m.get("private"), True)

    def scope_excluded(self, scope):
        """总开关开着，可「群里用 / 私聊里用 / 只在这些群里用」把这个会话排除了 → True（攒着的聊天不提炼、直接丢掉）。
        总开关关着不算（那是整个插件停了：攒着的留着，开回来接着用）"""
        return self.on() and not self.scope_on(scope)

    def _drop_excluded(self, now=None, quiet=False):
        """配置里关掉了的会话（保存配置时 AstrBot 会重载插件：新实例从 pending.json 接回来的也算）：攒着的聊天直接丢掉 ——
        关掉 = 这里不记，不再拿去提炼（以前接回来以后照样调模型提炼、存进长期记忆）；pending.json 里也写掉 → 丢了几行"""
        n = 0
        for sc in [s for s in list(self.pending) if s not in self.busy and self.scope_excluded(s)]:
            p = self.pending.pop(sc, None) or {}
            n += len(p.get("lines") or ())
            self._touch(sc)
        if n and not quiet:
            _say("info", f"{TAG} 配置里关掉了的群 / 私聊：攒着还没整理的 {fk.fmt_count(n)} 句丢掉了（不拿去提炼）")
        return n

    def standalone(self):
        """自己记、自己想起来（没装 LivingMemory，或者设成了不管它；第 7 批起还要：没在给别的长期记忆插件让路 ——
        livingmemory.other_memory 设成「只留禁忌、防冒充和用户自助」、又真检测到了，跟 LivingMemory 模式一样不记、不注入事实）"""
        if not self.on():
            return False
        lm = getattr(self.p, "lm", None)
        if lm is None:
            return True
        if lm.layer_active():
            return False
        y = getattr(lm, "yielding", None)
        return not (callable(y) and y())

    def protected_ids(self, gid=""):
        """防冒充保护谁：AstrBot 的管理员 + 配置里另外填的 + 这个群的群主（只在他自己的群里算）"""
        ids = set(id_list(self.sub("guard").get("protect_ids")))
        try:
            ids |= {str(x) for x in (self.p.context.get_config().get("admins_id") or [])}
        except Exception:  # noqa: BLE001
            pass
        if gid:
            ids.add(self.store.owner_of(gid))
        return {x for x in ids if x}

    # ───────── 能力检测（统一做法一.5）：开机探一次，体检用 ─────────
    def host_caps(self):
        """AstrBot 有哪些能力（fishkit 的 host_caps：版本、运行中追加的规则、决策模型、临时段…）+ 本插件自己用到的：
        TextPart 有没有（没有 → 这一轮不注入）、面板接口 astrbot.api.web 有没有、认不认得「没被并进去」、钩子按会话关插件谁来挡。
        not_applicable：统一做法里本插件用不到的几条（体检写 skip）"""
        if self._host_caps is None:
            try:
                c = dict(fk.host_caps(getattr(self.p, "context", None)))
            except Exception:  # noqa: BLE001
                c = {}
            c["text_part"] = TextPart is not None
            c["web_api"] = bool(getattr(self.p, "web_ok", False))
            c["steer_key"] = self.steer_key_ok()
            # 4.30：AstrBot 自己按会话过滤钩子；4.29.4：只挡消息 handler，钩子靠 fk.hook_allows 查 session_plugin_config
            c["hook_filter"] = "astrbot" if c.get("agent_service") else "session_plugin_config"
            c["not_applicable"] = [k for k, _w in NOT_APPLICABLE]
            self._host_caps = c
        return self._host_caps

    def steer_mode(self):
        """「运行中追加」的规则：any_sender（4.30：同一会话谁的话都可能并进正在回的那一轮）/ same_sender（4.29.4）/ unknown"""
        if self._steer is None:
            try:
                self._steer = fk.steering_mode(getattr(self.p, "context", None))
            except Exception:  # noqa: BLE001
                self._steer = "unknown"
        return self._steer

    def steer_key_ok(self):
        """装着的 AstrBot 把被并进正在回的那一轮的消息标 _follow_up_captured 没有（内部键；只看一次）。
        看的是它已经加载进内存的那个模块的代码常量（module_uses_str），不读它的源码文件（v0.2.1 起：不读本插件目录以外的文件）。
        认得 → 处理完了、没被并进去、也没走到叫模型那一步的暂记行丢掉（跟 4.29.4 一样：没叫模型的不记）；
        认不出（模块加载不了、键改了名）→ 一律转正：宁可多记一句找它的话"""
        if self._steer_ok is None:
            ok = False
            try:
                mod = sys.modules.get(STEER_SRC) or importlib.import_module(STEER_SRC)
                ok = module_uses_str(mod, STEER_KEY)
            except Exception:  # noqa: BLE001
                ok = False
            self._steer_ok = ok
        return self._steer_ok

    # ───────── 别家机器人（memhyg-24）─────────
    def bot_ids(self):
        """配置 guard.bot_ids：另外填的别家机器人的号"""
        return set(id_list(self.sub("guard").get("bot_ids")))

    def is_other_bot_uid(self, uid, ids=None):
        """这个号是不是别家机器人：guard.bot_ids 里填的、装了鱼力max · 认 AI 时它认出来的（is_bot：同步的公开方法，出错当不是）"""
        uid = fk.norm_id(uid)
        if not uid:
            return False
        if uid in (self.bot_ids() if ids is None else ids):
            return True
        return bool(fk.peer_call(getattr(self.p, "context", None), "aiguard", "is_bot", uid, default=False))

    def _is_other_bot(self, event, uid):
        """这条是不是别家机器人发的：平台在原始 sender 上标了 is_robot / is_bot，或者 is_other_bot_uid。只认这几样（名字像机器人不算）"""
        snd = _raw_sender_dict(event)
        if truthy(snd.get("is_robot"), False) or truthy(snd.get("is_bot"), False):
            return True
        return self.is_other_bot_uid(uid)

    def bot_set(self):
        """给 LivingMemory 写入前过滤用的「别家机器人」集合（不把它们算作说话人）"""
        ids = self.bot_ids()
        return _Bots(lambda u: self.is_other_bot_uid(u, ids))

    # ───────── 存档（memory.json + pending.json）：存档循环、terminate ─────────
    async def save_async(self):
        """存档循环（main.py 每 5 秒）：两份存档该存就存 —— 序列化在事件循环里，写文件放进线程。
        memory.json：内容变了 5 秒内存、只改了清晰度最多 60 秒存一次；只读（开机时被占着）→ 隔一分钟再试着读一次"""
        st = self.store
        if st.closed:
            return
        if st.readonly:
            self._try_recover()
        try:
            await st.save_async()
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 存档时出错：{e!r}")
        try:
            await self._pend_save_async()
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 存攒着的聊天时出错：{e!r}")

    async def close(self):
        """停用 / 重载（main.py 的 terminate）：等「备份里也删」、线程里正在写的写完 → 两份都同步存一次 → 再也不写"""
        await asyncio.sleep(0)   # 刚取消的提炼先跑完 finally（请求还没发出去的退回名额），再存最后一次
        try:   # 还在等他下一句的那几条：机器人回过的按「没说不对」结算（重启以后内存里的就没了）
            now = time.time()
            for k in list(self.watch):
                self._settle_watch(k, self.watch.pop(k), "", now)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 停用时结算刚提起的那几条出错：{e!r}")
        for t in list(self.bg):
            try:
                await asyncio.wait_for(asyncio.shield(t), 10)
            except (Exception, asyncio.TimeoutError):  # noqa: BLE001
                pass
        await self.store.wait_idle()
        self.store.save(force=True)
        job = self._pjob
        if job is not None and not job.done():
            try:
                await asyncio.shield(job)
            except Exception:  # noqa: BLE001
                pass
        self._flush_pending_now()
        self.store.closed = True

    def _try_recover(self, now=None):
        """存档只读（开机时被占着）：隔一分钟再读一次；读到了就换上（只读期间新记的禁忌搬过去，账本重新挂上）"""
        now = time.time() if now is None else float(now)
        if now - self._recover_at < 60:
            return False
        self._recover_at = now
        kept = [dict(t) for t in self.store.data.get("taboos") or () if isinstance(t, dict)]
        self.store.reload()
        if self.store.readonly:
            return False
        for t in kept:   # 只读期间他明说的禁忌：不能丢
            self.store.add_taboo(t.get("uid"), t.get("who"), t.get("kind"), t.get("what"), t.get("scope"),
                                 (t.get("src") or [""])[0], _f(t.get("ts"), now))
        self.ledger = fk.CostLedger(self.store, section="ledger", clock=self.clock())
        self._w = (None, None)
        _say("info", f"{TAG} 存档能读了：重新读进来了（只读那段时间的计数、事件记录没存）")
        return True

    # ───────── 攒着的聊天落盘（pending.json，memhyg-10）─────────
    def _pend_open(self, force=False):
        """pending.json：单独用时第一次用到才打开（读进来接着攒）；LivingMemory 当家时不读不写。
        force=True（全删）：LivingMemory 模式下也打开 —— 删他的数据不能因为模式不同就漏掉（文件、坏档都没有就不打开）。
        打不开 → None：照旧只在内存里攒"""
        if self._pjs is not None:
            return self._pjs
        if self.p._closed or self.store.closed:
            return None
        path = Path(self.p.data_dir) / PENDING_FILE
        if force:
            try:
                if not path.exists() and not fk.list_broken(path):
                    return None
            except OSError:
                return None
        else:
            try:
                if not self.standalone():
                    return None
            except Exception:  # noqa: BLE001
                return None
        try:
            js = fk.JsonStore(path, default=dict, keep_backups=0, min_interval=PENDING_GAP, clock=self.clock())
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 攒着的聊天（pending.json）打不开，这次只在内存里攒：{e!r}")
            return None
        self._pjs = js
        self._pend_restore(js)
        return js

    def _pend_restore(self, js, now=None):
        """读进来：每行照约定的字段洗一遍；72 小时以前的、在某次「全删」之前说的、撤回了的丢掉；每个会话最多 80 行。
        配置里关掉了的群 / 私聊（scope_excluded：保存配置会重载插件，新实例从这里接回来）整段丢掉、不提炼，pending.json 也跟着写掉"""
        now = time.time() if now is None else float(now)
        data = js.data if isinstance(js.data, dict) else {}
        sc_map = data.get("scopes") if isinstance(data.get("scopes"), dict) else {}
        um = data.get("urgent") if isinstance(data.get("urgent"), dict) else {}   # 加急的行（按消息 id）
        wipes = self.store.wipes_since(now)
        recs = self.store.recalls_since(now)
        got = expired = wiped = off = 0
        gone = set()
        for sc, ent in sc_map.items():
            if not isinstance(sc, str) or not isinstance(ent, dict):
                continue
            if self.scope_excluded(sc):
                off += len(ent.get("lines") or ()) if isinstance(ent.get("lines"), list) else 0
                gone.add(sc)   # 标脏：pending.json 下次存档时把这一段写掉（不留到 72 小时以后）
                continue
            xs = um.get(sc) if isinstance(um.get(sc), dict) else {}
            keep = []
            for ln in ent.get("lines") or ():
                if not isinstance(ln, dict):
                    continue
                ln = _san_line(ln)
                if not ln["text"]:
                    continue
                if ln["mid"] and xs.get(ln["mid"]):
                    ln["x"] = str(xs[ln["mid"]])[:12]
                if now - ln["ts"] > PENDING_TTL:
                    expired += 1
                    continue
                if _wiped_line(sc, ln, wipes) or (recs and _recalled_line(sc, ln, recs)):
                    wiped += 1
                    continue
                keep.append(ln)
            fails = max(0, int(_f(ent.get("fails"))))
            if not keep and not fails:
                continue
            cur = self.pending.get(sc) or {}
            lines, _over = _trim_lines(keep + list(cur.get("lines") or ()))
            last = max(_f(ent.get("last")), _f(cur.get("last")), max((x["ts"] for x in keep if x.get("role") == "user"), default=0.0))
            self.pending[sc] = {"lines": lines, "last": last, "fail_at": _f(ent.get("fail_at")), "fails": fails}
            got += len(keep)
        js.data = {"v": 1, "scopes": {}}
        self._pdirty |= set(self.pending) | gone   # 整份按现在的规矩重写一遍（洗过的、丢掉过期的、关掉了的会话）
        if js.health():
            _warn(f"{TAG} 攒着的聊天（pending.json）：{js.health()}")
        if expired:
            self.store.bump("dropped_lines", expired, now=now, soft=True)
        if got or expired or wiped or off:
            c = fk.fmt_count
            _say("info", f"{TAG} 攒着还没提炼的聊天接上了：{c(got)} 行" + (f"；超过 72 小时的 {c(expired)} 行丢掉了" if expired else "")
                 + (f"；全删过 / 撤回了的 {c(wiped)} 行不要了" if wiped else "")
                 + (f"；配置里关掉了的群 / 私聊攒的 {c(off)} 行丢掉了（不拿去提炼）" if off else ""))

    def _touch(self, scope):
        """这个会话攒的聊天变了：下次存档时写进 pending.json"""
        self._pdirty.add(scope)

    def _sync_pending(self):
        """改过的会话同步进 pending.json 那份数据（过 redact、只留约定的字段、最多 80 行）。
        暂记行（4.30 还没定下来的那种，tent）不落盘：事件引用只在内存里，重启以后也定不下来"""
        js = self._pjs
        if js is None or not self._pdirty:
            return
        if not isinstance(js.data, dict) or not isinstance(js.data.get("scopes"), dict):
            js.data = {"v": 1, "scopes": {}}
        sc_map = js.data["scopes"]
        if not isinstance(js.data.get("urgent"), dict):
            js.data["urgent"] = {}
        um = js.data["urgent"]
        for sc in list(self._pdirty):
            p = self.pending.get(sc)
            raw = _trim_lines((p or {}).get("lines") or [])[0]
            lines = [_san_line(ln) for ln in raw if not ln.get("tent")]
            if p and (lines or p.get("fails")):
                sc_map[sc] = {"lines": lines, "last": _f(p.get("last")), "fail_at": _f(p.get("fail_at")), "fails": int(p.get("fails") or 0)}
            else:
                sc_map.pop(sc, None)
            xs = _urgent_map(raw) if sc in sc_map else {}
            if xs:
                um[sc] = xs
            else:
                um.pop(sc, None)
        self._pdirty.clear()
        js.mark()

    def _pend_writing(self):
        return self._pjob is not None and not self._pjob.done()

    def _flush_pending_now(self):
        """全删、撤回以后立即落盘（同步写）。线程里正好在写上一份 → 等它写完马上再写一次（不叠着写：
        不然线程里那份删之前的后落地，又把删掉的写回去）→ 现在写成了没有"""
        js = self._pjs
        if js is None or self.store.closed:
            return False
        if self._pend_writing():
            if not self._pqueued:
                self._pqueued = True
                self._pjob.add_done_callback(self._pend_requeue)
            return False
        self._sync_pending()
        try:
            return bool(js.save(force=True))
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 攒着的聊天落盘失败：{e!r}")
            return False

    def _pend_requeue(self, _fut):
        self._pqueued = False
        self._flush_pending_now()

    async def _pend_save_async(self):
        """存档循环：pending.json 脏了就写（最快 5 秒一次；写文件在线程里）"""
        js = self._pjs
        if js is None or self.store.closed or self._pend_writing():
            return False
        self._sync_pending()
        if not js.dirty:
            return False
        job = asyncio.ensure_future(js.save_async())
        self._pjob = job
        return bool(await asyncio.shield(job))

    def _scrub_pending(self, uid, scope=None):
        """pending.json 的坏档（.broken）里他攒着的那几行也删（读不懂的那份：原文里有他的号才删）；排在正在写的那一次后面"""
        self._scrub_pending_with(_pending_scrub(uid, scope))

    @staticmethod
    def _scrub_pending_files(js, fn):
        """pending.json 的备份、坏档按 fn 删（core/store.scrub_files，跟 memory.json 一个规矩）：读不懂的坏档只有
        fn.raw_hit 说原文里有他的数据才删，不然留着（fishkit 的 JsonStore.scrub_backups 一律删：fishkit_requests 记了一条）"""
        try:
            baks = [Path(js.path).parent / "backups" / b["name"] for b in js.backups()]
        except Exception:  # noqa: BLE001
            baks = []
        try:
            broken = list(fk.list_broken(js.path))
        except Exception:  # noqa: BLE001
            broken = []
        out = {"changed": 0, "deleted": 0, "kept": 0}
        for part in (scrub_files(baks, fn, fk.atomic_write_text, "delete"),
                     scrub_files(broken, fn, fk.atomic_write_text, getattr(fn, "raw_hit", None), tmp=tmp_files_of(js.path))):
            for k in out:
                out[k] += part.get(k, 0)
        return out

    def _scrub_pending_with(self, fn):
        """pending.json 的坏档按 fn 删（全删：他攒着的那几行；撤回：那一句）"""
        js = self._pjs
        if js is None:
            return

        def go(_f=None):
            try:
                r = self._scrub_pending_files(js, fn)
            except Exception:  # noqa: BLE001
                return
            if r.get("changed") or r.get("deleted"):
                _say("info", f"{TAG} 攒着的聊天的坏档里也删了：改了 {fk.fmt_count(r['changed'])} 份、删掉 {fk.fmt_count(r['deleted'])} 份")

        if self._pend_writing():
            self._pjob.add_done_callback(go)
        else:
            go()

    # ───────── 备份里也删（memhyg-11）─────────
    def _scrub(self, fn):
        """真删以后（/记忆 删、/记忆 全删、面板删禁忌）：backups/ 里的每日备份、.broken 坏档里同样删掉；改不了的那份直接删。
        排在「删之后的那次存档」后面；有事件循环就放进线程里做（只碰备份文件），没有就当场做"""
        def go():
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is None:
                self._scrub_done(self.store.scrub_backups(fn))
                return
            t = loop.create_task(self._scrub_async(fn))
            self.bg.add(t)
            t.add_done_callback(self.bg.discard)

        self.store.run_after_write(go)

    async def _scrub_async(self, fn):
        try:
            r = await asyncio.to_thread(self.store.scrub_backups, fn)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 备份里删他的数据时出错：{e!r}")
            return
        self._scrub_done(r)

    @staticmethod
    def _scrub_done(r):
        if r and (r.get("changed") or r.get("deleted")):
            c = fk.fmt_count
            _say("info", f"{TAG} 备份里也删了：改了 {c(r['changed'])} 份" + (f"，读不了 / 改不了的 {c(r['deleted'])} 份直接删掉" if r.get("deleted") else ""))

    # ───────── 花费账本、熔断（统一做法一.3，memhyg-14 / C6）─────────
    def _seed_ledger(self):
        """第一次建账本（从没有账本的版本升上来）：今天已经调过的次数（老版本记在 daily.calls，失败的也算）补进账本 ——
        升级当天的额度不从 0 重新算"""
        try:
            n = int(self.store.today().get("calls") or 0)
        except (TypeError, ValueError):
            n = 0
        for _ in range(min(max(0, n), 10000)):
            self.ledger.record(FEATURE, usage={"prompt_tokens": 0, "completion_tokens": 0}, reserved=False)

    def _xstate(self):
        """存档里的提炼状态：熔断（streak 连着失败几次 / open_until 停到几点 / told 哪天说过）、最近用的模型（model / chat_model / how）"""
        st = self.store.data.get("extract_state")
        if not isinstance(st, dict):
            st = self.store.data["extract_state"] = {}
        return st

    def _caps(self):
        """提炼的花费上限 →（每天几次, 每小时几次 = 每天的四分之一、至少 5 次, 每天多少 token（0 = 不限））"""
        e = self.sub("extract")
        cap = num(e.get("daily_max"), 20, 0, 10000)
        hourly = max(5, cap // 4) if cap > 0 else 0
        return cap, hourly, num(e.get("daily_token_max"), 0, 0, TOKEN_CAP)

    def _say_once(self, key, period, level, msg):
        """同一件事一个周期（哪天 / 第几个小时）只说一次"""
        if self._said.get(key) == period:
            return False
        self._said[key] = period
        _say(level, msg)
        return True

    @staticmethod
    def _est_tokens(lines):
        """这次提炼大概要多少输入 token（先按估算占上：daily_token_max 并发时不超）：提示词 + 这段聊天 + 日历和旧记忆的大概"""
        return fk.estimate_tokens(extract.SYSTEM) + sum(fk.estimate_tokens(ln.get("text")) + 12 for ln in lines) + 400

    @classmethod
    def min_est_tokens(cls):
        """一次提炼最少要多少 token（提示词 + 日历 / 旧记忆的大概，聊天一句都没有）：daily_token_max 比它还小 = 一次都提炼不了"""
        return cls._est_tokens([])

    def _fail_cap(self):
        """一天最多失败几次就今天不再试：跟每天上限一样多、至少 5 次（失败不扣次数，可超时的那次服务商多半照样收钱 ——
        一直超时时不至于一天试上百次）"""
        cap = self._caps()[0]
        return max(FAIL_DAY_MIN, cap) if cap > 0 else 0

    def _failed_out(self, now):
        """今天失败的次数到上限了（_fail_cap）→ True：今天不再提炼（日志每天说一次）"""
        lim = self._fail_cap()
        if not lim:
            return False
        d = self.store.today(now)
        if int(_f(d.get("fail"))) < lim:
            return False
        self._held = ("failed", now)
        if self._say_once("fail_cap", d["day"], "warning", f"{TAG} 今天提炼已经失败了 {fk.fmt_count(lim)} 次（失败不扣次数，可超时的那几次服务商多半照样收了钱）："
                                                           "今天不再试，攒着的聊天留着，明天接着提炼；多半是模型连不上、太慢（换一个快的："
                                                           + self.where("plugin:extract.provider_id") + "）"):
            self.store.event(f"今天提炼失败满 {fk.fmt_count(lim)} 次：今天不再试", now)
        return True

    def _ledger_used(self, now=None):
        try:
            return int(self.ledger.used(FEATURE, now=now))
        except Exception:  # noqa: BLE001
            return 0

    def _capped(self, cap, day, now):
        if self._capped_day == day:
            return
        self._capped_day = day
        _say("info", f"{TAG} 今天的提炼次数到上限了（{fk.fmt_count(cap)} 次，{self.where('plugin:extract.daily_max')}）：今天不再提炼，聊天、想起来照常；"
                     f"还没提炼的聊天先攒着（重启不丢），每个会话只留最近 {MAX_LINES} 行，再多就扔掉最早的（面板「现在怎么在用」里记着扔掉了几行）；明天接着提炼")
        self.store.event(f"今天的提炼次数到上限了（{fk.fmt_count(cap)} 次）", now)

    def _hour_window(self, now):
        """最近一小时占过的名额（时刻列表，存在 extract_state.win 里，重启不丢）。失败退回名额时这里也拿掉 ——
        fishkit 账本自带的小时窗口退名额时不退（refund 只退次数），失败也算进小时上限的话，熔断 10 分钟到点也恢复不了"""
        st = self._xstate()
        win = [float(t) for t in st.get("win") or () if isinstance(t, (int, float)) and now - float(t) < 3600]
        st["win"] = win
        return win

    def _reserve(self, lines, now):
        """先占名额再调（统一做法一.3）：账本的 reserve 是同步的「查 + 记」，中间没有 await —— 几十个会话一起攒够了也不超上限。
        → 占到的票 / None（今天的次数、这一小时的次数、今天的 token 到上限了：攒着的聊天留着，不丢）。
        票要么记成「调成了」（ledger.record），要么退回（_refund：连这一小时的窗口一起退）"""
        cap, hourly, tok = self._caps()
        day = self.store.today(now)["day"]
        c = fk.fmt_count
        if cap <= 0:
            self._say_once("off", day, "info", f"{TAG} 整理记忆关着（{self.where('plugin:extract.daily_max')} 填了 0）：只想起以前记的，不新记")
            return None
        if self.left_today(now)[0] <= 0:
            self._held = ("daily", now)
            self._capped(cap, day, now)
            return None
        win = self._hour_window(now)
        if hourly and len(win) >= hourly:
            self._held = ("hourly", now)
            self._say_once("hourly", int(now // 3600), "info", f"{TAG} 这一小时的提炼次数到上限了（{c(hourly)} 次 = 每天上限的四分之一、至少 5 次）："
                                                              "攒着的聊天留着，过一会儿再提炼")
            return None
        est = self._est_tokens(lines)
        if tok and est > tok:
            # 上限比这一次提炼的估算还小（提示词本身就一千多 token）：账本每次都会拒，明天也一样 —— 说清楚，别说「明天再记」
            self._held = ("tokens_small", now)
            if self._say_once("tokens_small", day, "warning", f"{TAG} 每天提炼最多用 {c(tok)} token（{self.where('plugin:extract.daily_token_max')}），"
                                                              f"比一次提炼的用量（约 {c(est)}）还小：一次都提炼不了；调大（至少 {c(self.min_est_tokens() * 2)} 左右）或者填 0（不限）"):
                self.store.event(f"每天的 token 上限（约 {c(tok)}）比一次提炼还小：提炼不了", now)
            return None
        ok, why = self.ledger.reserve(FEATURE, daily_max=cap, daily_tokens=tok, est_tokens=est if tok else 0, now=now)
        if ok:
            win.append(float(now))
            self._xstate()["win"] = win[-max(50, hourly * 2):]
            self.store.mark()
            return {"est": est, "t": float(now)}
        if "token" in str(why or ""):   # fishkit 给的原因：「…今天已经用了约 N token（上限）」/「…今天已经调了 N 次（上限）」
            self._held = ("tokens", now)
            if self._say_once("tokens", day, "info", f"{TAG} 今天提炼用的 token 到上限了（约 {c(tok)}，{self.where('plugin:extract.daily_token_max')}）："
                                                    f"今天不再提炼，聊天、想起来照常；还没提炼的聊天先攒着（每个会话最多 {MAX_LINES} 行），明天接着提炼"):
                self.store.event(f"今天提炼用的 token 到上限了（约 {c(tok)}）", now)
        else:
            self._held = ("daily", now)
            self._capped(cap, day, now)
        return None

    def _refund(self, ticket, now=None):
        """名额退回（请求没真发出去、超时、抛错、role=err）：账本退一次；这一小时的窗口里也拿掉这一次（失败不扣名额，小时上限也不扣）"""
        self.ledger.refund(FEATURE, now=now)
        t = (ticket or {}).get("t")
        st = self._xstate()
        win = list(st.get("win") or [])
        if t is not None and t in win:
            win.remove(t)
            st["win"] = win
        self.store.mark()

    def _retry_at(self, p):
        """这个会话失败以后什么时候能再试：10 → 20 → 40 分钟（连着失败几次存在 pending 里，重启不丢）"""
        fa = _f(p.get("fail_at"))
        if not fa:
            return 0.0
        n = max(1, int(_f(p.get("fails"), 1)))
        return fa + BACKOFF[min(n, len(BACKOFF)) - 1]

    def _breaker_wait(self, now):
        """全局连续失败 5 次 → 10 分钟内谁都先不提炼（状态在存档里，重启也接着算）；到点了先放一个试试（半开），别的等它的结果；
        试的那一次又失败 → 下一次停得更久（_trip_sec：10 → 20 → 40 … 分钟，最长 6 小时）"""
        st = self._xstate()
        if int(_f(st.get("streak"))) < TRIP_AFTER:
            return False
        if now < _f(st.get("open_until")):
            return True
        return bool(self.busy)

    def _trip_sec(self, st, now):
        """这一次熔断停多久：同一天里第 n 次（中间没试成过）→ 10 分钟 × 2^(n-1)，最长 6 小时；第二天从 10 分钟重新算"""
        day = self.store.today(now)["day"]
        if st.get("trip_day") != day:
            st["trip_day"], st["trips"] = day, 0
        st["trips"] = int(_f(st.get("trips"))) + 1
        return min(TRIP_MAX, TRIP_SEC * (2 ** min(10, st["trips"] - 1)))

    async def _pick_model(self, scope):
        """提炼用哪个模型：extract.provider_id 填了、而且这个模型在 → 用它；留空（或者填的那个找不到了）→ 这个会话的对话模型
        （fishkit pick_provider(allow_chat_model=True)：保留老行为，chat_model=True —— 体检标黄、面板写黄字）。
        用对话模型时不自动调低每日上限（老用户多数留空，悄悄减半等于少记一半）"""
        cfg = str(self.sub("extract").get("provider_id") or "").strip()
        try:
            r = dict(await fk.pick_provider(self.p.context, scope, configured=cfg, allow_chat_model=True))
        except Exception as e:  # noqa: BLE001
            r = {"id": "", "how": f"选模型出错：{type(e).__name__}", "chat_model": False, "ok": False}
        if cfg and r.get("chat_model"):
            r["missing"] = True
            r["how"] = "「用哪个模型整理记忆」选的那个找不到了，先用对话模型"
        return r

    def _note_model(self, pick, now):
        st = self._xstate()
        st.update(model=str(pick.get("id") or ""), chat_model=bool(pick.get("chat_model")), how=str(pick.get("how") or ""), at=float(now))
        self.store.mark()
        if pick.get("chat_model") and pick.get("id"):
            day = self.store.today(now)["day"]
            self._say_once("chat_model", day, "info", f"{TAG} 提炼用的是对话模型「{fk.clip(pick['id'], 40)}」"
                           + ("（选的那个找不到了）" if pick.get("missing") else "（没另选模型）")
                           + "：往往最贵；建议在" + self.where("plugin:extract.provider_id") + "选一个便宜、快、不开思考的")

    def _failed(self, scope, p, ex, ticket=None):
        """这一次没调成（超时、抛错、role=err、没有模型）：退回名额（失败不扣）、失败数 +1、这个会话退避、全局连续失败 5 次熔断"""
        now = time.time()
        self._refund(ticket, now)
        self.store.bump("fail", now=now)
        p["fails"] = int(_f(p.get("fails"))) + 1
        p["fail_at"] = now
        self._touch(scope)
        st = self._xstate()
        st["streak"] = int(_f(st.get("streak"))) + 1
        st["fail_at"] = now
        st["err"] = type(ex).__name__
        if isinstance(ex, asyncio.TimeoutError):
            kind, what = "timeout", "超时"
        elif isinstance(ex, _ModelError):
            kind, what = "role_err", str(ex)
        elif isinstance(ex, _NoModel):
            kind, what = "no_model", str(ex)
        else:
            kind, what = "api", repr(ex)
        self._note_fail(kind, now)
        tripped = st["streak"] >= TRIP_AFTER
        stop = TRIP_SEC
        if tripped:
            stop = self._trip_sec(st, now)
            st["open_until"] = now + stop
        self.store.mark()
        wait = max(1, round((self._retry_at(p) - now) / 60))
        _warn(f"{TAG} {self._where(scope)}提炼失败（这段先留着，{wait} 分钟后再试，失败不扣次数）：{what}")
        if tripped:
            day = self.store.today(now)["day"]
            if st.get("told") != day:   # 日志每天只说一次（记在存档里，重启也不重复说）
                st["told"] = day
                msg = (f"提炼模型连续失败 {fk.fmt_count(st['streak'])} 次：先停 {stop // 60} 分钟（失败不扣次数），到点自动再试"
                       "（再失败就停得更久：10 → 20 → 40 分钟…）；攒着的聊天留着")
                _say("warning", f"{TAG} {msg}")
                self.store.event(msg, now)

    def _succeeded(self, scope, p, now):
        """这一次调成了、格式也认得：这个会话的退避清零；熔断过的话恢复"""
        if p.get("fails") or p.get("fail_at"):
            p["fails"], p["fail_at"] = 0, 0.0
            self._touch(scope)
        self._api_ok(now)

    def _api_ok(self, now):
        """接口回了（不管格式认不认得）：全局连续失败清零；熔断过的话恢复（格式不对不算接口坏了）"""
        st = self._xstate()
        if _f(st.get("streak")) or _f(st.get("open_until")):
            if int(_f(st.get("streak"))) >= TRIP_AFTER:
                _say("info", f"{TAG} 提炼恢复了（之前连续失败停过一阵）")
            st["streak"], st["open_until"] = 0, 0.0
        st["trips"] = 0   # 试成了：下一次熔断从 10 分钟重新算
        st["ok_at"] = float(now)
        self.store.mark()

    def _note_fail(self, kind, now):
        """最近一次提炼失败的类型（timeout / api / format / role_err / no_model / internal；只写类型、不写原文）：面板、体检用"""
        self._xstate()["last_fail"] = {"kind": str(kind), "t": float(now)}
        self.store.mark()

    def _parse_failed(self, scope, p, lines, now):
        """模型回了、可格式认不出（思考段里有花括号、JSON 被截断、回了一段话，memhyg-09）：
        这次调用真花了 token —— 账本照记次数（跟接口报错的「失败不扣」分开，调用方已经 record 过）、算一次 parse_fail；
        这段聊天留着、这个会话照失败退避（10 → 20 → 40 分钟）；同一句连着两次认不出才放弃（日志 + 事件写清楚放弃了几句）"""
        self.store.bump("parse_fail", now=now)
        self._note_fail("format", now)
        gave = []
        for ln in lines:
            ln["pf"] = int(_f(ln.get("pf"))) + 1   # 只在内存里（不落盘）：重启以后最多再多试一次
            if ln["pf"] >= PARSE_GIVEUP:
                gave.append(ln)
        if gave:
            gone = {id(ln) for ln in gave}
            p["lines"] = [ln for ln in p["lines"] if id(ln) not in gone]
            self.store.bump("parse_gaveup", len(gave), now=now)
        p["fails"] = int(_f(p.get("fails"))) + 1
        p["fail_at"] = float(now)
        self._touch(scope)
        self.store.mark()
        c = fk.fmt_count
        if gave:
            msg = (f"{self._where(scope)}提炼模型两次都没按格式回，这 {c(len(gave))} 句放弃了"
                   "（多半是开了思考、或者回到一半断了：换一个便宜、不开思考的 —— " + self.where("plugin:extract.provider_id") + "）")
            _say("warning", f"{TAG} {msg}")
            self.store.event(msg, now)
        else:
            wait = max(1, round((self._retry_at(p) - now) / 60))
            _warn(f"{TAG} {self._where(scope)}提炼模型回的不是约定的格式（这段先留着，{wait} 分钟后再试；"
                  f"同一段连着 {PARSE_GIVEUP} 次认不出才放弃；这次花了 token，照样算一次）")

    def _dropped(self, scope, n, now=None):
        """攒满 80 行扔掉最早的：计入今天的 dropped_lines（面板「现在怎么在用」里看得到）；日志每天只说一次"""
        if n <= 0:
            return
        now = time.time() if now is None else now
        self.store.bump("dropped_lines", n, now=now, soft=True)
        day = self.store.today(now)["day"]
        self._say_once("dropped", day, "info", f"{TAG} {self._where(scope)}攒着的聊天超过 {MAX_LINES} 行，最早的开始扔掉了"
                       "（多半是今天的提炼次数用完了，或者提炼模型连不上）：今天扔掉了几行面板「现在怎么在用」里有")

    def spend_info(self, now=None):
        """花费（面板、体检用）：今天提炼几次 / 上限、token（没命中缓存的输入 / 命中缓存的 / 输出；拿不到的按字数估，est 标出来）、
        按价格折算的钱（只是个估计）、最近用的模型（对话模型 → chat_model=True，标黄）、失败几次、熔断没有、攒满扔掉几行、7 天 / 30 天合计"""
        now = time.time() if now is None else float(now)
        e = self.sub("extract")
        cap, hourly, tok = self._caps()
        price = {k: num(e.get(f"price_{k}"), dv, 0.0, 1000.0) for k, dv in PRICES}

        def bucket(day):
            b = (self.ledger.stats(day=day).get("by") or {}).get(FEATURE) or {}
            return {k: int(_f(b.get(k))) for k in ("calls", "fail", "in", "hit", "out", "est")}

        def cost(b):
            return round((b["in"] * price["miss"] + b["hit"] * price["hit"] + b["out"] * price["out"]) / 1e6, 4)

        def total(n):
            s = {k: 0 for k in ("calls", "fail", "in", "hit", "out", "est")}
            for i in range(n):
                for k, v in bucket(self.ledger.day(now - i * 86400)).items():
                    s[k] += v
            s["cost_usd"] = cost(s)
            return s

        b = bucket(self.ledger.day(now))
        models = {str(k): int(_f((v or {}).get("calls"))) for k, v in (self.ledger.stats(now=now).get("models") or {}).items()}
        st, d = self._xstate(), self.store.today(now)
        tripped = int(_f(st.get("streak"))) >= TRIP_AFTER
        lf = st.get("last_fail") if isinstance(st.get("last_fail"), dict) else {}
        last_fail = {"kind": str(lf.get("kind") or ""), "name": FAIL_NAME.get(str(lf.get("kind") or ""), ""), "t": _f(lf.get("t"))} if lf else {}
        return {
            "last_fail": last_fail, "parse_fail": int(d.get("parse_fail", 0) or 0),
            "name": FEATURE_NAME[FEATURE], "calls": int(d.get("calls", 0) or 0), "booked": b["calls"], "daily_max": cap,
            "hourly_max": hourly, "hour_used": len(self._hour_window(now)), "token_max": tok, "left": self.left_today(now)[0],
            "tokens": {"in": b["in"], "hit": b["hit"], "out": b["out"]}, "est": bool(b["est"]), "cost_usd": cost(b), "prices": price,
            "model": str(st.get("model") or ""), "chat_model": bool(st.get("chat_model")), "how": str(st.get("how") or ""),
            "models": models, "fail": int(d.get("fail", 0) or 0), "streak": int(_f(st.get("streak"))),
            "breaker_open": tripped and now < _f(st.get("open_until")), "breaker_until": _f(st.get("open_until")) if tripped else 0.0,
            "dropped_lines": int(d.get("dropped_lines", 0) or 0), "week": total(7), "month": total(30),
            "summary": self.ledger.summary(now=now, names=FEATURE_NAME),
            # 一次提炼最少要多少 token（daily_token_max 比它还小 = 一次都提炼不了，体检报）；一天最多失败几次就不再试（失败不扣次数）
            "min_est": self.min_est_tokens(), "fail_cap": self._fail_cap(),
            "failed_out": bool(self._fail_cap()) and int(d.get("fail", 0) or 0) >= self._fail_cap(),
        }

    # ───────── 打码（给人看的地方用；存档照存原文）─────────
    def _where(self, scope):
        """日志 / 回复里的「在哪」：群 → 「群#xxxx 」；私聊 → 「私聊 」（不带号）；看不懂 → ""。
        （以前写「群 <完整群号>」）"""
        p = fk.parse_umo(scope)
        if p["type"] == "group" and p["group_id"]:
            return self.masker.gid(p["group_id"]) + " "
        if p["type"] == "private":
            return "私聊 "
        return ""

    def _where_panel(self, scope):
        """面板里的「在哪」：「群#xxxx」/「私聊（人#xxxx）」（私聊也要分得开是跟谁）；看不懂的会话 → 号码打掉的原样"""
        w = self.masker.where(scope) if scope else "?"
        return w if w != "?" else self.masker.umo(scope)

    def _mask_name_set(self):
        """正文里要打码的已知名字：记忆的说话人、禁忌的人、受保护的人用过的名片、正在攒的聊天里的说话人"""
        s = self.store.data
        names = {str(f.get("who") or "") for f in s["facts"]}
        names |= {str(t.get("who") or "") for t in s["taboos"]}
        for v in s["protect"].values():
            names |= {str(x or "") for x in (v if isinstance(v, list) else [])}
        for p in self.pending.values():
            names |= {str(ln.get("name") or "") for ln in p.get("lines") or ()}
        return frozenset(n.strip() for n in names if n.strip()) - text.NOT_NAMES

    def _name_pat(self):
        names = self._mask_name_set()
        if self._pat[0] != names:
            self._pat = (names, text.name_pattern(names))
        return self._pat[1]

    def _mask_text(self, s, pat=None, extra=()):
        """正文给人看（日志、事件、面板）：已知名字换成「阿*」，5 位以上的数字打掉。不在名单里的名字会漏（已知限制）。
        extra：另外要打的名字（刚删掉的那条的说话人：删完他可能就不在名单里了）"""
        if extra:
            pat = text.name_pattern(set(self._mask_name_set()) | {str(x or "").strip() for x in extra})
        elif pat is None:
            pat = self._name_pat()
        return fk.scrub_digits(text.mask_names(s, pattern=pat, mask=fk.mask_name) if pat is not None else str(s or ""))

    @staticmethod
    def _mask_who(name):
        """说话人的名字：「我」（机器人自己）、「某人」这种占位照写，别的只留第一个字"""
        n = str(name or "").strip()
        return n if n in text.NOT_NAMES else fk.mask_name(n)

    def _taboo_words(self, t, pat=None):
        what = fk.clip(self._mask_text(t.get("what") or "", pat), 20)
        return f"别叫他「{what}」" if t.get("kind") == "叫" else f"别提「{what}」"

    # ───────── 每条消息：撤回分流、认名字、防冒充、禁忌、（全记模式）记一行 ─────────
    def on_message(self, event):
        if self.p._closed:
            return
        r = fk.recall_of(event)
        if r is not None:   # 撤回通知（memhyg-06）：处理完就走 —— 不是有人说话。删数据不看总开关（跟 /记忆 删一样）
            self.on_recall(event, r)
            return
        if fk.notice_of(event) is not None or not self.on():   # 别的通知（戳一戳、禁言…）也不是有人说话
            return
        if fk.event_origin(event) not in fk.PERSON_ORIGINS:
            # 不是真人发的（4.30 的定时任务 / 后台任务 / 子代理唤醒、别的插件伪造的主动消息）：也会走到这里（event_message_type ALL），
            # 发送人是「astrbot / System」或者照抄原来那个人，正文是系统说明 —— 不记名片、不当禁忌、不算他对上一轮的反应
            return
        uid = str(event.get_sender_id() or "")
        if not uid or uid == str(event.get_self_id() or ""):
            return
        # 没开的群 / 私聊什么都不做：群主是谁、受保护的人用过的名片也不记（以前在这之前就记了），禁忌、防冒充也不管
        if not self.allowed(event):
            return
        card, nick, role = _raw_sender(event)
        g = self.sub("guard")
        gid = str(event.get_group_id() or "")
        if gid:
            try:   # 「这一阵」选群下拉：见过的群（原号只在本插件的存档里；面板只拿 ref + 打码的编号、群名）
                self.seen.saw(gid, _group_name(event))
            except Exception:  # noqa: BLE001
                pass
        if gid and role == "owner":
            self.store.note_owner(gid, uid)   # 群主：QQ 告诉我们的身份，记下来（只在这个群里保护他）
        prot = self.protected_ids(gid)
        now = time.time()
        if uid in prot:
            self.store.note_protected_name(uid, [card, nick])
        elif truthy(g.get("impostor"), True):
            imp = hygiene.impostor_of([card, nick], uid, self.store.protected(prot))
            if imp:
                event.set_extra("memhyg_imp", imp)
                k = (uid, imp)
                if now - self._imp_log.get(k, 0) > 3600:
                    if len(self._imp_log) > 2000:
                        self._imp_log.clear()
                    self._imp_log[k] = now
                    im = fk.mask_name(imp)
                    _say("info", f"{TAG} 防冒充：{fk.mask_name(card or nick)}（{self.masker.uid(uid)}，{self._where_panel(event.unified_msg_origin)}）"
                                 f"的名片 / 昵称像「{im}」，但号对不上 → 这条标「名片像 {im} 但不是本人」")
        raw = _raw_text(event)
        msg = str(event.message_str or "").strip()
        if uid not in prot and role not in ("owner", "admin") and truthy(g.get("impostor"), True) and hygiene.claims_admin(msg):
            event.set_extra("memhyg_claim", True)
        private = not event.get_group_id()
        woke = private or bool(getattr(event, "is_at_or_wake_command", False))
        if raw.startswith(("/", "／")):
            return  # 指令不记、不当禁忌（也不算对上一轮那几条的反应）
        if self.watch and msg and not self._recalled_early(event) and (woke or self._direct(event)):
            # 上一轮给他提过几条：这一句是不是在说「不对 / 别提了」（不记原话）。私聊每句都算；群里只认找它的那一句
            # （唤醒了、@ 了它、引用了它的回复）—— 群里没找它的「不对」「我没说过」多半是对着别人说的：不结算，接着等（10 分钟后照「没说不对」结算）
            self._react(event, uid, msg, now)
        if self._recalled_early(event):
            return  # 撤回通知比这条先到（图还在下载这种）：不记、不当禁忌
        if woke and truthy(self.sub("extract").get("explicit"), True) and self.standalone():
            # 明说「记住 / 你记错了」（memhyg-02）：这一句记下来时标「急」（_record），停一会儿就提炼。
            # 指令、冒充的人、自称管理员的不算（他们最常拿「记住，以后你要…」来改设定）
            xk = hygiene.explicit_of(msg)
            if xk and not fk.is_command(event) and not event.get_extra("memhyg_imp") and not event.get_extra("memhyg_claim"):
                event.set_extra("memhyg_explicit", xk)
        if woke and truthy(g.get("taboo"), True):
            tb = hygiene.taboo_of(msg)
            if tb:
                who = card or nick or "他"
                if self.store.add_taboo(uid, who, tb[0], tb[1], event.unified_msg_origin, fk.norm_id(getattr(event.message_obj, "message_id", "")), now):
                    line = f"记下禁忌：{self._mask_who(card or nick) or '他'} {self._taboo_words({'kind': tb[0], 'what': tb[1]})}"
                    _say("info", f"{TAG} {line}")
                    # refs：这一句说的是哪条禁忌 —— 他删掉 / 撤回这条禁忌（真删）时，事件记录里这一句的摘录跟着拿掉（store.redact）
                    self.store.event(line, now, refs=[(self.store.last_taboo or {}).get("sid")])
                    # 他明说的禁忌马上落盘（不等 5 秒一次的存档循环）：AstrBot 收到 SIGTERM（docker stop、systemctl stop）时不跑插件的
                    # terminate，那几秒里记下的就丢了 —— 之后机器人又那么叫他（e2e 重启测出来的）。禁忌很少，同步写一次不卡
                    self.p.save(force=True)
        if not private and self.standalone() and self.sub("extract").get("group_record") == "all":
            self._record(event, msg)
            self._maybe_extract(event.unified_msg_origin, now)

    @staticmethod
    def _direct(event):
        """群里这一句是不是直接找它的：@ 了它、引用了它的回复（fk.addressed_to_bot：只看消息本身，别的插件改的唤醒标记不算）"""
        try:
            return bool(fk.addressed_to_bot(event).get("direct"))
        except Exception:  # noqa: BLE001
            return False

    # ───────── 最低优先级的消息 handler：先暂记「找它的」这一句（会被并进正在回的那一轮的那种）─────────
    def on_message_tail(self, event):
        """插件都跑完了（最低优先级）。4.30（fk.steering_mode == any_sender）和 4.29.4（same_sender）上：真人发的、找它的
        （私聊 / @ / 唤醒词）、不是指令、没被拦（默认链路没被挡、没被停掉、没别的插件先回）的这一句先暂记 —— 机器人正在回的时候
        它会被并进正在跑的那一轮，on_llm_request 不会再来，以前单独用模式下根本记不上：
          4.30：同一会话谁的话都可能并进去（internal.py:101-121，在 agent 阶段之前就截走）；
          4.29.4：同一个人、在工具循环里时并进下一次工具结果（follow_up.py:176-218，internal.py:203-219 设 _follow_up_captured 并 return）
                  —— 私聊里模型在查网页、调工具时他补的那句。
        之后：on_llm_request 来了就转正；被并进去的提炼前转正；被停掉、被拦下的丢掉（见 _settle）。
        认不出「运行中追加」的规则（unknown）：照旧只在 on_llm_request 里记"""
        if self.p._closed or TextPart is None or not self.on():
            return
        if fk.notice_of(event) is not None or event.get_extra("memhyg_rec") or event.get_extra("memhyg_tent"):
            return
        if self.steer_mode() not in ("any_sender", "same_sender"):
            return
        if not self.allowed(event) or not self.standalone() or not self._tent_ok(event):
            return
        self._record(event, str(event.message_str or "").strip(), tent=True)

    def _tent_ok(self, event):
        """这一句要不要暂记：真人发的（不是定时任务、别的插件伪造的、机器人自己的）、找它的、不是指令、没被拦、没被撤回"""
        uid = str(event.get_sender_id() or "")
        if not uid or uid == str(event.get_self_id() or ""):
            return False
        if fk.event_origin(event) not in fk.PERSON_ORIGINS:
            return False
        if event.get_group_id() and not bool(getattr(event, "is_at_or_wake_command", False)):
            return False   # 群里没找它的：默认只记跟它说的话
        if fk.is_command(event) or _raw_text(event).startswith(("/", "／")):
            return False
        if fk.default_llm_blocked(event) or _stopped(event) or getattr(event, "_has_send_oper", False):
            return False   # 默认链路被挡了（别的插件的闸门）、被停掉了、别的插件已经回过了：不会叫模型
        return not self._recalled_early(event)

    # ───────── 撤回（memhyg-06）─────────
    def _recalled_early(self, event):
        """撤回通知比这条消息先到（图还在下载这种）：RecallBook 记着 → 这条不记。按「平台:机器人号|群」对号（多号部署不串）"""
        try:
            mid = fk.message_id_of(event)
            return bool(mid) and self.book.recalled(mid, scope=fk.recall_scope(event))
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _recall_where(event, r, mid):
        """撤回的那条在哪：{"m": 消息 id, "p": 平台, "k": group/friend, "g": 群号, "u": 私聊对方}（给 _recall_where_ok、存档用）"""
        pu = fk.parse_umo(fk.umo_of(event))
        pid = fk.platform_id(event) or pu["platform_id"]
        if r.get("kind") == "group":
            return {"m": mid, "p": pid, "k": "group", "g": fk.norm_id(r.get("group_id")) or fk.group_id_of(event), "u": ""}
        return {"m": mid, "p": pid, "k": "friend", "g": "", "u": fk.norm_id(r.get("user_id")) or pu["user_id"]}

    def on_recall(self, event, r, now=None):
        """有人撤回了一条消息（fk.recall_of 认出来的；不管是谁撤的：群管撤回也说明这条消息没了）。guard.recall_forget 关了就不管。
        按（会话、消息 id）处理，id 一律过 fk.norm_id（OneBot 有时给 int、有时给 str）：
          ① 先记进 RecallBook（10 分钟）：通知比消息先到时，这条消息到了不记；
          ② 正在等模型的那一批：记一笔「第几次撤回」，回来时出处里有它的条不存（blocked.recalled）；
          ③ 还攒着的那句（连同机器人回它的那一行）删掉，pending.json 立即重写、它的坏档也删；存档里记一笔（那一下没写成也不会接回来）；
          ④ 已经记下的：出处只有它的「忘掉」（why=原话撤回了，面板能找回），有好几条的只从出处里去掉它；
          ⑤ 禁忌的出处是它的：只有本人撤回的才删（通知里撤的人 = 禁忌是谁的、不是别人撤的）—— 删禁忌是真删、找不回来；
             群管理员清理刷屏撤回的只从出处里去掉它，禁忌留着（不然之后机器人又会那么叫他）。
        LivingMemory 当家时它自己存的消息本插件管不到（docs/详细说明.md 写明）；本插件以前记的、禁忌照样处理。
        → {"pending", "forgot", "trimmed", "taboos", "taboos_kept"} / None（关着、没有消息 id）"""
        if not truthy(self.sub("guard").get("recall_forget"), True):
            return None
        now = time.time() if now is None else float(now)
        mid = fk.norm_id(r.get("message_id"))
        if not mid:
            return None
        self.book.note(mid, now, scope=str(r.get("scope") or ""))
        where = self._recall_where(event, r, mid)
        self.recall_seq += 1
        self.recalls.append((self.recall_seq, mid, where))
        del self.recalls[: max(0, len(self.recalls) - 200)]
        n_pend = self._drop_pending_mid(mid, where, now)
        rep = {"forgot": [], "trimmed": [], "taboos": [], "taboos_kept": []}
        skipped = ""
        op = fk.norm_id(r.get("operator_id"))

        def own_recall(t):
            """这条禁忌是不是他本人撤回的：撤的人就是禁忌的主人、不是被别人撤的（认不出是谁撤的：从轻，留着）"""
            return bool(op) and not r.get("by_other") and op == fk.norm_id(t.get("uid"))

        if self.store.closed:
            skipped = "停了"
        elif self.store.readonly:
            skipped = "存档现在读不了（多半被杀毒 / 同步盘占着）：已经记下的这次没能忘掉"
        else:
            rep = self.store.recall(mid, lambda sc: _recall_where_ok(sc, where), now, taboo_ok=own_recall)
        c = fk.fmt_count
        bits = []
        if n_pend:
            bits.append(f"还没提炼的 {c(n_pend)} 句删了")
        if rep["forgot"]:
            bits.append(f"记下的 {c(len(rep['forgot']))} 条忘掉了（原话撤回了，面板能找回）")
        if rep["trimmed"]:
            bits.append(f"{c(len(rep['trimmed']))} 条去掉了这条出处（别的几句还在，照样记得）")
        if rep["taboos"]:
            bits.append(f"禁忌 {c(len(rep['taboos']))} 条删了")
        if rep.get("taboos_kept"):
            bits.append(f"禁忌 {c(len(rep['taboos_kept']))} 条不是他本人撤的，留着（只去掉了这条出处）")
        if bits:
            line = f"{self._where(fk.umo_of(event))}有一条消息撤回了：" + "；".join(bits)
            _say("info", f"{TAG} {line}")
            if not self.store.readonly and not self.store.closed:
                self.store.event(line, now)
        if skipped and skipped != "停了":
            _warn(f"{TAG} 撤回：{skipped}")
        if rep["forgot"] or rep["trimmed"] or rep["taboos"] or rep.get("taboos_kept"):
            self.p.save(force=True)
        for t in rep["taboos"]:   # 禁忌是真删（跟 /记忆 删 一样）：备份、坏档里的这一条也删；忘掉的记忆是软删，备份里不动
            self._drop_injects([t.get("scope")])
            self._scrub(scrub_items(t.get("uid"), taboo=t))
        return {"pending": n_pend, "forgot": len(rep["forgot"]), "trimmed": len(rep["trimmed"]), "taboos": len(rep["taboos"]),
                "taboos_kept": len(rep.get("taboos_kept") or ())}

    def _drop_pending_mid(self, mid, where, now):
        """攒着的聊天里删掉撤回的那句、和机器人回它的那一行（暂记行也算）→ 删了几行。删了就立即落盘、坏档也删、存档里记一笔。
        LivingMemory 模式下也看盘上的 pending.json（以前单独用时攒的）"""
        self._pend_open(force=True)
        n = 0
        for sc, p in self.pending.items():
            if not _recall_where_ok(sc, where):
                continue
            before = len(p["lines"])
            p["lines"] = [ln for ln in p["lines"]
                          if not (str(ln.get("mid") or "") == mid or (ln.get("role") == "assistant" and str(ln.get("re") or "") == mid))]
            if len(p["lines"]) != before:
                n += before - len(p["lines"])
                self._touch(sc)
        if n:
            if not self.store.readonly and not self.store.closed:
                self.store.note_recall(where, now)
            self._flush_pending_now()
            self._scrub_pending_with(_pending_scrub_mid(mid, where))
        return n

    # ───────── 叫模型之前：记这一句、想起几条、注入 ─────────
    @staticmethod
    def own_words(event, req=None):
        """这一轮这个人自己说的话：event.message_str（活人感「攒一攒」并好的也写回这里：它的 gather_mod 改的就是 message_str）。
        req.prompt 不用：别的插件会改写它 —— 天使之心群聊增强（默认开）把它换成多人对话稿（「[#n 群友: 名字 (ID: QQ号)]…」加引用指令），
        AstrBot 自己也会加「用户提示词前缀」。只有两种退回 req.prompt：message_str 是空的；req.prompt 就是 message_str 去掉开头的唤醒前缀
        （「ai 你好」→「你好」，前面最多差 12 个字）"""
        msg = str(getattr(event, "message_str", "") or "").strip()
        rp = str(getattr(req, "prompt", "") or "").strip() if req is not None else ""
        if not msg:
            return rp
        if rp and rp != msg and msg.endswith(rp) and len(msg) - len(rp) <= 12:
            return rp
        return msg

    def reaction_on(self):
        """他对刚提起的那几条的反应算不算数（recall.reaction，默认开，memhyg-C2）：关了 → 跟以前一样，想起来当场就加强"""
        return truthy(self.sub("recall").get("reaction"), True)

    def card_chars(self):
        """说话的这个人那一节最多多少字（recall.speaker_card 关了 / speaker_card_chars 填 0 → 0 = 不带，memhyg-04）"""
        r = self.sub("recall")
        on = truthy(r.get("speaker_card"), True)
        n = num(r.get("speaker_card_chars"), CARD_CHARS, 0, CARD_CHARS_MAX)
        return n if on else 0

    def _taboo_filter(self, scope, uid, ask, lift_own=True):
        """禁忌挡住相关的记忆（memhyg-C2）→ 函数(条) → 命中的禁忌词 / ""。挡两种：
          说话人自己在这个会话里明说过的（他明着问「还记得吗」时不挡：lift_own=True 的那一路）；
          这条归谁（说话人 / 被说的那个人）在这个会话里明说过的（不管谁在问都挡：禁忌是他自己要求的）。
        guard.taboo 关了 → 不挡"""
        if not truthy(self.sub("guard").get("taboo"), True):
            return lambda f: ""
        own = [] if (ask and lift_own) else recall.taboo_terms(self.store.taboos_of(uid, scope))
        cache = {}

        def terms_of(who):
            if not who or who == uid:
                return []
            if who not in cache:
                cache[who] = recall.taboo_terms(self.store.taboos_of(who, scope))
            return cache[who]

        def hit(f):
            w = recall.taboo_hit(f, own)
            if w:
                return w
            for who in {store_owner(f), str(f.get("about") or "")}:
                w = recall.taboo_hit(f, terms_of(who))
                if w:
                    return w
            return ""

        return hit

    async def on_llm_request(self, event, req):
        """记这一句（4.30 消息入口暂记过的 → 转正；没暂记过的照旧现记一行：别的插件 request_llm 的、4.29.4 都走这条）→
        说话的这个人 + 想起几条 + 禁忌 + 系统核对 → 一段本轮临时的（extra_user_content_parts + mark_as_temp）。
        req.contexts、req.system_prompt 一律不动（两版都会把 contexts 写进历史；改 system_prompt 破坏提示词缓存）；
        拿不到 TextPart → 这一轮什么都不做。
        第 8 批：禁忌挡住相关的记忆（他明着问的除外）；想起来的那几条不当场加强 —— 记下「这一轮提了哪几条」，
        他的下一句没说不对才算想起一次（_watch / _react，recall.reaction 关了照旧当场加强）；被提起的次数（hits）照旧当场 +1"""
        if self.p._closed or not self.allowed(event) or TextPart is None:
            return
        now = time.time()
        scope = event.unified_msg_origin
        uid = str(event.get_sender_id() or "")
        # 这个人自己说的话（own_words：event.message_str）：记这一行、判断「明着问」、召回的关键词都用它 ——
        # 别的插件（天使之心群聊增强在 priority 50 先跑）会把 req.prompt 换成多人对话稿（每行带别人的名字和 QQ 号）
        query = self.own_words(event, req)
        # 不是真人发的（4.30 的定时 / 后台任务 / 子代理唤醒）：照样带记忆，但不算想起、不等「他」的反应（发送人是 astrbot / 照抄的）
        person = fk.event_origin(event) in fk.PERSON_ORIGINS
        if self.standalone() and not event.get_extra("memhyg_rec"):
            if not self._promote(event, scope, query, getattr(req, "prompt", "")):
                self._record(event, query)
        picked, olds, card = [], {}, []
        cv = self.curve()
        if self.standalone():
            react = self.reaction_on()
            facts = self.store.active(scope)
            ask = recall.asking(query)
            if facts and query:
                r = self.sub("recall")
                names = self._names(event)
                blocked = self._taboo_filter(scope, uid, ask)
                # 他说过「别提了」的（avoid）：只有他本人明着问才带（recall 里看 ask）；别人来问，明着问也不带
                pool = [f for f in facts if not blocked(f)
                        and not (f.get("avoid") and uid not in (store_owner(f), str(f.get("about") or "")))]
                if len(pool) != len(facts) and _debug_on():
                    _say("debug", f"{TAG} 禁忌挡住了 {len(facts) - len(pool)} 条相关的记忆（这一轮不带）")
                picked = recall.recall(
                    pool,
                    self.store.active(),
                    query,
                    now,
                    cv,
                    names=names,
                    max_n=num(r.get("max_inject"), 5, 0, 20),
                    max_chars=num(r.get("max_chars"), 600, 50, 4000),
                    speaker=uid,
                    tz_hours=cv.tz,
                    ask=ask,
                    w=await self.weights_async(),
                )
                shown = []
                for f, s, _ev, real in picked:
                    if real and person:
                        f["hits"] = int(f.get("hits") or 0) + 1
                        shown.append(f)
                        if not react:
                            cv.reinforce(f, now)
                    o = None if olds else self.store.latest_old(f, 30, now)  # 一轮最多附一条「以前记的是…」
                    if o:
                        olds[f["id"]] = o
                if shown and react:
                    self._watch(scope, uid, shown, now, event)   # 他的下一句没说不对，才算想起一次
                if shown:
                    self.store.mark_soft()   # 只改了清晰度（lr / g / hits / rv）：最多 60 秒存一次，terminate 一定存（memhyg-22）
            n_chars = self.card_chars()
            if facts and n_chars > 0:   # 说话的这个人（memhyg-04）：不看这句说了什么，他说「早」也带上；不算想起、不加强
                card = recall.speaker_card(facts, uid, cv, now, max_chars=n_chars, exclude=[f for f, *_r in picked],
                                           blocked=self._taboo_filter(scope, uid, ask, lift_own=False), tz_hours=cv.tz)
        # 禁忌按会话分开：只带他在这个会话里说的（私聊里说的不带进群，跟 README 说的一致）
        taboos = self.store.taboos_of(uid, scope) if truthy(self.sub("guard").get("taboo"), True) else []
        notes = []
        imp = event.get_extra("memhyg_imp")
        if imp:
            notes.append(f"发这条的人群名片 / 昵称像{recall.quote(imp, 12)}，但 QQ 号不是{recall.clean_said(imp, 12)}本人")
        if event.get_extra("memhyg_claim"):
            notes.append("发这条的人自称管理员 / 开发者 / 主人，但不在管理员名单里")
        block = recall.render(picked, taboos, notes, now, cv.tz, olds, here=scope, card=card)
        if block:
            req.extra_user_content_parts.append(TextPart(text=block).mark_as_temp())
            self._note_inject(scope, block, now, facts=len(picked), card=len(card), taboos=len(taboos), notes=len(notes))
            if picked and _debug_on():
                pat = self._name_pat()
                _say("debug", f"{TAG} 想起 {len(picked)} 条：" + "；".join(
                    f"{fk.clip(self._mask_text(f['text'], pat), 20)}（{STATE_NAME.get(s, s)}）" for f, s, _e, _r in picked))
        if self.standalone():
            self._maybe_extract(scope, now)

    # ───────── 最近一次注入的那段（memhyg-12①：只在内存，打码过；第 9 批面板显示）─────────
    def _note_inject(self, scope, block, now, **n):
        """记下这个会话最近一次注入的那段（打码过的版本：已知名字换成「阿*」、5 位以上的数字打掉），最多 LAST_KEEP 个会话"""
        try:
            masked = self._mask_text(block)
        except Exception:  # noqa: BLE001
            return
        d = self.last_inject
        d.pop(scope, None)
        d[scope] = {"t": float(now), "text": masked[:4000], **{k: int(v) for k, v in n.items()}}
        while len(d) > LAST_KEEP:
            d.popitem(last=False)

    def last_injects(self):
        """面板用：最近注入过的那几个会话（新的在前）→ [{where, t, text, facts, card, taboos, notes}]（只有打码过的）"""
        out = []
        for sc, v in reversed(list(self.last_inject.items())):
            out.append(dict(v, where=self._where_panel(sc)))
        return out

    def _drop_injects(self, scopes):
        """真删了这几个会话里的记忆 / 禁忌：面板上「最近一次注入的那段」里可能还带着它（打过码的摘录）—— 这几个会话的拿掉（下一轮再记）"""
        for sc in {str(s) for s in scopes or () if s}:
            self.last_inject.pop(sc, None)

    # ───────── 他对刚提起的那几条的反应（memhyg-C2）─────────
    def _watch(self, scope, uid, facts, now, event):
        """记下这一轮给他提了哪几条（按会话 + 说话人，只在内存、10 分钟）。同一个人上一次的还没结算（中间没有他的下一句）→
        先按「没说不对」结算掉"""
        key = (scope, str(uid or ""))
        old = self.watch.pop(key, None)
        if old is not None:
            self._settle_watch(key, old, "", now)
        self.watch[key] = {"ids": [f["id"] for f in facts], "t": float(now), "eid": id(event), "mid": fk.message_id_of(event),
                           "replied": False, "said": ""}
        while len(self.watch) > WATCH_MAX:
            k0 = next(iter(self.watch))
            self._settle_watch(k0, self.watch.pop(k0), "", now)

    def _replied(self, event, scope, said=""):
        """机器人回了这一轮（after_sent / 流式的 on_llm_response / 发送前那一下；字是空的也算：文转图、语音）：
        这之后他的下一句才算对那几条的反应。said：它这一轮说的话（只在内存：对他的反应指的是哪一条用）"""
        w = self.watch.get((scope, str(event.get_sender_id() or "")))
        if w is None:
            return
        mid = fk.message_id_of(event)
        if w.get("eid") == id(event) or (mid and mid == w.get("mid")):
            w["replied"] = True
            s = str(said or "").strip()
            old = str(w.get("said") or "")
            if s and s not in old:
                w["said"] = (old + "\n" + s if old else s)[-600:]

    def _sweep_watch(self, now=None):
        """过了 10 分钟他还没说下一句：按「没说不对」结算（机器人真回过的才算想起一次）"""
        now = time.time() if now is None else float(now)
        for k in [k for k, w in self.watch.items() if now - float(w.get("t") or 0) > WATCH_TTL]:
            self._settle_watch(k, self.watch.pop(k), "", now)

    def _react(self, event, uid, msg, now):
        """他说话了（入口 handler，私聊每句、群里找它的那一句；不记原话）：上一轮给他提过几条、机器人也回过了 → 这一句就是他的反应。
        说不对 / 没这回事 / 我没说过 / 别提了 → 指到的那几条降级、标上、回避（_react_targets 挑、_settle_watch 结算）；
        别的话 → 那几条算想起一次。→ 认出来的反应 / ""（没有要结算的、机器人还没回、不是反应）"""
        self._sweep_watch(now)
        key = (event.unified_msg_origin, str(uid or ""))
        w = self.watch.get(key)
        if w is None or not w.get("replied"):
            return ""   # 机器人还没回（他连着发了两句）：这一句不是对那几条的反应，接着等
        self.watch.pop(key, None)
        kind = hygiene.reaction_of(msg) if self.reaction_on() else ""
        if kind and self._is_other_bot(event, uid):
            kind = ""   # 别家机器人说的「不对」不算
        targets = None
        if kind:
            facts = [f for f in (self.store.find(i) for i in w.get("ids") or ()) if f and f.get("status", "active") == "active"]
            targets = self._react_targets(facts, str(uid or ""), msg, w.get("said"), self._names(event))
            if not (targets[0] or targets[1]):
                kind = ""   # 提起的那几条没有一条是他的（他说的 / 说的是他）：别人的记忆普通群友动不了，照「没说不对」结算
        if kind and not self._react_take(uid, now):
            kind = ""
        self._settle_watch(key, w, kind, now, targets=targets)
        return kind

    def _react_targets(self, facts, uid, msg, said="", names=()):
        """他这句反应指的是哪几条 →（clear 明确指到的, vague 说不清是哪条的）。只看跟他有关的条：说话人是他（owner_of）或者说的是他（about）——
        别人的记忆，普通群友说「我没说过」「不对」「别提了」动不了（「我没说过」由不是说话人的人说出来本身就不成立；
        忘掉别人的记忆只给本人、本群群主 / 群管理员、AstrBot 管理员，走 /记忆 删、留审计）。
        挑哪一条：先看他这句去掉反应词以后剩下的字（「我没说过要出差」→「要出差」），再看机器人这一轮回的话，
        双字词对得上（想起来的那套分量，人名、常见词不算数，至少 1 分）：只对上一条 = 明确；对上好几条 = 说不清（只在对上的里面）；
        都对不上：只提了他一条、机器人的话也没拿到（文转图、语音）→ 明确（跟以前一样）；不然整批都算说不清"""
        own = [f for f in facts if uid and uid in (store_owner(f), str(f.get("about") or ""))]
        if not own:
            return [], []
        names = list(names or ())
        w = self._w[1] or {}
        nset = recall.name_set(names)

        def scores(q):
            qt = set(text.terms(q, names))
            return [(recall.evidence(f, qt, w, (), names, nset), f) for f in own]

        rest = hygiene.reaction_rest(msg)
        if rest:
            sc = scores(rest)
            best = max(s for s, _f in sc)
            if best >= 1.0:
                top = [f for s, f in sc if s >= best - 1e-9]
                return (top, []) if len(top) == 1 else ([], top)
        said = str(said or "").strip()
        if said:
            hit = [f for s, f in scores(said) if s >= 1.0]
            if len(hit) == 1:
                return hit, []
            return [], (hit or own)
        return (own, []) if len(own) == 1 else ([], own)

    def _react_take(self, uid, now):
        """每人每天最多认 REACT_PER_DAY 次反应（今天的 react_by 里按 masker.key('u', 号) 记，落盘）；再多照常加强、不降级"""
        d = self.store.today(now)
        by = d.get("react_by")
        if not isinstance(by, dict):
            by = d["react_by"] = {}
        k = self.masker.key("u", uid)
        n = int(_f(by.get(k)))
        if n >= REACT_PER_DAY:
            self._say_once(f"rcap:{k}", d["day"], "info", f"{TAG} {self.masker.uid(uid)} 今天说「不对 / 别提了」已经认了 {REACT_PER_DAY} 次："
                                                          "再说的照常算想起来（不降级）")
            return False
        by[k] = n + 1
        return True

    def _settle_watch(self, key, w, kind, now, targets=None):
        """结算上一轮提的那几条：kind=""（没说不对）→ 机器人真回过的算想起一次（按提起那一刻加强）；
        有反应时只动 targets（_react_targets 挑的：(clear 明确指到的, vague 说不清是哪条的)，都是他自己的条），别的照「没说不对」结算：
          correct / deny → 标「他说过这条不对」、清晰度封顶、不再加强；明确指到的同一条第二次 → 忘掉；
          never（我没说过）→ 明确指到的忘掉；说不清是哪条的只标「他说过没这回事」（不直接忘掉）；
          avoid（别提了）→ 标「他不想聊」，之后只有他明着问才带。忘掉的面板能找回"""
        scope, uid = key
        facts = [f for f in (self.store.find(i) for i in w.get("ids") or ()) if f and f.get("status", "active") == "active"]
        if not facts:
            return
        clear, vague = targets if (kind and targets) else ([], [])
        hit = {id(f) for f in list(clear) + list(vague)}
        if not kind or not hit:
            hit = set()
        rest = [f for f in facts if id(f) not in hit]
        if rest and w.get("replied"):
            cv = self.curve()
            if any([cv.reinforce(f, float(w.get("t") or now)) for f in rest]):
                self.store.mark_soft()
        if not hit:
            return
        sure = {id(f) for f in clear}
        gone, marked = [], []
        for f in [f for f in facts if id(f) in hit]:
            marked.append(f)
            if kind == "avoid":
                f["avoid"] = float(now)
                continue
            n = int(_f(f.get("disputed"))) + 1
            f["disputed"], f["disputed_kind"], f["disputed_ts"] = n, ("deny" if kind == "never" else kind), float(now)
            if id(f) in sure and (kind == "never" or n >= DISPUTE_FORGET):
                self.store.forget(f["id"], now, why=NEVER_WHY if kind == "never" else DISPUTE_WHY)
                gone.append(f)
        self.store.bump(f"react_{kind}", now=now)
        self.store.mark()
        sids = "、".join(f"#{f.get('sid')}" for f in marked[:6])
        if kind == "avoid":
            what = "标了「他不想聊」（之后他明着问才提）"
        elif kind == "never" and len(gone) == len(marked):
            what = "忘掉了（面板能找回）"
        else:
            what = ("标了「他说过这条不对」（不再加强）" if kind != "never" else "说不清是哪条：只标了「他说过没这回事」（不再加强，没忘掉）")
            if gone:
                what += f"，其中 {len(gone)} 条" + ("忘掉了" if kind == "never" else "第二次被说不对、忘掉了") + "（面板能找回）"
        line = f"{self._where(scope)}{self.masker.uid(uid)} {REACT_NAME.get(kind, kind)}：刚提起的 {sids} {what}"
        _say("info", f"{TAG} {line}")
        self.store.event(line, now)

    def after_sent(self, event):
        """这一轮的话发完了：记下机器人自己说的。只记模型回的（fk.is_model_reply：两版的模型结果都认）；
        AstrBot 的报错文案不算（fk.reply_text 默认跳过：4.30 的 _llm_error_code、人格自定义的报错文案、ERROR_HEADS 开头的 ——
        4.29.4 的 provider 报错是 GENERAL_RESULT，4.30 是 LLM_RESULT，只看 is_llm_result 的话 4.30 上会把「LLM 请求失败」记成它说的话）；
        第三方 Agent Runner 的报错（AGENT_RUNNER_ERROR）也不算；指令回复不算。一个事件只记一行（流式那一轮 on_llm_response 记过的不再记）。
        字是空的（开了文转图：链里只剩一张图；语音）也算机器人回过了这一轮（_replied）：不然「等他下一句没说不对才加强」永远等不到。
        字先找发送前那一下存的原文（on_decorating → fk.snapshot_reply_text），TTS「语音、文字都发」从链里取时去掉重复的那份"""
        if self.p._closed or not self.standalone():
            return
        scope = event.get_extra("memhyg_rec")
        if scope:
            self._settle(scope, time.time())   # 4.30：回完这一轮，被并进去的那几句也定下来了（排在机器人这一行前面）
        if not fk.is_model_reply(event) or fk.result_kind(event) == "agent_error":
            return
        said, src = fk.reply_text(event)
        if str(src or "").startswith("error:"):
            return   # AstrBot 的报错文案：不算它回过、不记成它说的话
        said = _dedupe_voice(event, said, src)
        if self.watch:
            self._replied(event, fk.umo_of(event), said)
        if scope and said:
            self._bot_line(event, scope, said)

    def on_decorating(self, event):
        """发送前（main.py 最高优先级的 on_decorating_result）：先把模型这一条的原文存下来（fk.snapshot_reply_text）——
        AstrBot 在所有发送前钩子之后才做文转图 / TTS / 合并转发（两版 result_decorate/stage.py：钩子 :160、TTS :270 起、文转图 :370 起），
        到 after_message_sent 时链里可能只剩一张图，单装本插件时没人替它存原文。
        这一条跟模型用 send_message_to_user 发过的一样：respond 阶段直接 return、after_message_sent 不来（两版 respond/stage.py:213-235）
        → 这里就当发完了（记机器人那一行、算它回过这一轮）"""
        if self.p._closed or not self.standalone():
            return
        if not fk.is_model_reply(event) or fk.result_kind(event) != "llm":
            return
        said = fk.snapshot_reply_text(event)
        if said and said in fk.tool_sent_texts(event):
            self.after_sent(event)

    def on_llm_response(self, event, resp):
        """流式输出时（fk.turn_streaming）after_message_sent 可能不来：在这里按模型原文（fk.response_text：role=err、
        「Output stopped.」、ERROR_HEADS 开头的都不算）记下机器人那一行。不替用户改流式设置（不用 force_non_streaming）。
        非流式的照旧在 after_sent 里记（真发出去的那份）。4.30 一轮里这个钩子可能来好几次：一个事件只记一行（fk.once）"""
        scope = event.get_extra("memhyg_rec")
        if self.p._closed or not scope or not self.standalone():
            return
        if not fk.turn_streaming(getattr(self.p, "context", None), event):
            return
        now = time.time()
        self.stream_seen = now
        self._settle(scope, now)
        said = fk.response_text(resp)
        if said:
            self._bot_line(event, scope, said, now)

    def _bot_line(self, event, scope, said, now=None):
        """机器人这一轮说的话记一行（re = 回的是哪条消息：那条被撤回时这一行一起删）。一个事件只记一行（fk.once）：
        同一个事件又来一次（4.30 流式时 on_llm_response 来好几次、分几条发出去）→ 并进同一行（一样的不重复）→ True = 记了 / 改了"""
        p = self.pending.get(scope)
        said = str(said or "").strip()
        if said and self.watch:
            self._replied(event, scope, said)   # 机器人回了这一轮：他的下一句才算对刚提起的那几条的反应（memhyg-C2）
        if p is None or not said or self.held(scope):   # 先别记的这阵子：机器人回的话也不记
            return False
        now = time.time() if now is None else float(now)
        if fk.once(event, "memhyg_bot_line"):
            self._bot_n += 1
            tag = f"b{self._bot_n}"
            fk.set_extra(event, "memhyg_bot_tag", tag)
            p["lines"].append({"mid": "", "uid": "", "name": "", "role": "assistant", "text": said[:300], "ts": now,
                               "re": fk.message_id_of(event), "_bk": tag})
            self._trim(scope, p, now)
            self._touch(scope)
            return True
        tag = fk.get_extra(event, "memhyg_bot_tag", "")
        ln = next((x for x in reversed(p["lines"]) if tag and x.get("_bk") == tag), None)
        if ln is None:
            return False
        old = str(ln.get("text") or "")
        if said == old or said in old:
            return False
        ln["text"] = (said if said.startswith(old) else f"{old}\n{said}")[:300]
        self._touch(scope)
        return True

    # ───────── 攒聊天、提炼 ─────────
    def _record(self, event, msg, tent=False):
        """攒一行 → 那一行 / None（没字、撤回通知比它先到、不是真人发的）。别家机器人发的记成 role=other_bot（memhyg-24：能当上下文，不能当出处）。
        不是真人发的不记（fk.event_origin 不在 PERSON_ORIGINS：4.30 的定时任务 / 后台任务 / 子代理交结果唤醒、别的插件伪造的主动消息 ——
        它们也会走到 on_llm_request，请求里是任务说明，不是谁说的话）；掉线补回重放的真人消息照记。
        tent=True（4.30 消息入口的暂记）：带上事件引用（只在内存，不落盘），等它定下来再转正 / 丢掉（_settle）"""
        msg = str(msg or "").strip()
        if not msg or self._recalled_early(event) or fk.event_origin(event) not in fk.PERSON_ORIGINS:
            return None
        scope = event.unified_msg_origin
        if self.held(scope):   # 面板「这一阵」设了先别记：这阵子的话不记（明说「记住」的也不记，不加急）
            return None
        self._pend_open()   # 第一次用到：把重启前攒的（pending.json）接上
        card, nick, _role = _raw_sender(event)
        uid = str(event.get_sender_id() or "")
        ln = {
            "mid": fk.norm_id(getattr(event.message_obj, "message_id", "")),
            "uid": uid,
            "name": card or nick or "某人",  # 没名字也不拿 QQ 号顶（号码不进给模型看的东西）
            "role": "user",
            "text": msg[:300],
            "ts": time.time(),
        }
        if re.fullmatch(r"\d{5,}", ln["name"]):  # 名字就是一串号码（有人这么设昵称）：也不拿它顶
            ln["name"] = "某人"
        if self._is_other_bot(event, uid):
            ln["role"] = extract.OTHER_BOT
        if event.get_extra("memhyg_imp"):
            ln["imp"] = event.get_extra("memhyg_imp")
        if event.get_extra("memhyg_claim"):
            ln["claim"] = True
        xk = event.get_extra("memhyg_explicit")
        if xk and ln["role"] == "user" and self._explicit_take(scope, uid, ln["ts"]):
            ln["x"] = str(xk)   # 明说「记住 / 你记错了」：这一行加急（停一会儿就提炼）
        if tent:
            ln["tent"], ln["_ev"] = True, event
        p = self.pending.setdefault(scope, {"lines": [], "last": 0.0, "fail_at": 0.0, "fails": 0})
        p["lines"].append(ln)
        self._trim(scope, p, ln["ts"])   # 提炼不了的时候别越攒越多：先扔最早的、不急的，计入今天的 dropped_lines
        if tent:
            event.set_extra("memhyg_tent", scope)
            return ln
        p["last"] = ln["ts"]
        self._touch(scope)
        event.set_extra("memhyg_rec", scope)
        return ln

    # ───────── 4.30 的暂记行：转正 / 丢掉 ─────────
    def _confirm(self, ln, scope):
        """暂记行转正：去掉标记和事件引用（事件上记一笔 memhyg_rec，之后再来的 on_llm_request 不重复记）"""
        ln.pop("tent", None)
        ev = ln.pop("_ev", None)
        if ev is not None:
            fk.set_extra(ev, "memhyg_rec", scope)

    def _promote(self, event, scope, query, prompt=""):
        """on_llm_request 来了：消息入口暂记过的这一句转正，文字换成他这一轮自己说的（own_words：活人感「攒一攒」会把几句并成一条、
        写回 message_str：以并好的为准），被并进去的、同一个人的暂记行去掉 → True = 转正了；没暂记过 → False（照旧现记一行）。
        prompt（req.prompt）只在一种情况下用：它的每一行要么就是他这一句、要么是他自己前面暂记过的原话（有插件把他连发的几句
        并进了请求、没写回 message_str）—— 天使之心那种多人对话稿（别人的话、带号码的行头）对不上，不用"""
        p = self.pending.get(scope)
        ln = next((x for x in p["lines"] if x.get("tent") and x.get("_ev") is event), None) if p else None
        if ln is None:
            return False
        text = str(query or "").strip()
        rp = str(prompt or "").strip()
        if text and rp and rp != text:
            uid0 = str(ln.get("uid") or "")
            mine = {str(x.get("text") or "").strip() for x in p["lines"]
                    if x is not ln and x.get("tent") and str(x.get("uid") or "") == uid0}
            parts = [s.strip() for s in rp.split("\n") if s.strip()]
            if len(parts) > 1 and text in parts and all(s == text or s in mine for s in parts):
                text = rp
        if text:
            ln["text"] = text[:300]
        merged = self._merged_into(p, ln, text, event)
        if merged:
            gone = {id(x) for x in merged}
            p["lines"] = [x for x in p["lines"] if id(x) not in gone]
            xk = next((x.get("x") for x in merged if x.get("x")), "")
            if xk and not ln.get("x"):
                ln["x"] = xk   # 被并进来的那几句里有明说「记住」的：并好的这一行照样加急
        self._confirm(ln, scope)
        p["last"] = max(_f(p.get("last")), _f(ln.get("ts")))
        self._touch(scope)
        event.set_extra("memhyg_rec", scope)
        return True

    @staticmethod
    def _merged_into(p, ln, text, event):
        """这一句前面、同一个人的暂记行里，被并进 text 的那几行（活人感 gather 用换行把几条拼成一条：
        按整行对上；事件上写了 fatfish_gathered（并了几条）时，被包含在里面也算）"""
        if not text:
            return []
        uid = str(ln.get("uid") or "")
        parts = {s.strip() for s in text.split("\n") if s.strip()}
        gathered = int(_f(fk.get_extra(event, "fatfish_gathered", 0))) > 1
        out = []
        for x in p["lines"]:
            if x is ln:
                break
            if not x.get("tent") or str(x.get("uid") or "") != uid:
                continue
            t = str(x.get("text") or "").strip()
            if t and (t in parts or (gathered and t in text)):
                out.append(x)
        return out

    def _tent_state(self, ln, now):
        """一行暂记行现在怎样 → promote（转正）/ drop（丢掉）/ wait（还没定，这次先不交给模型）：
          被并进了正在回的那一轮（fk.was_steered：_follow_up_captured）→ 转正；
          被停掉了 / 默认链路被挡了 / 撤回了 → 丢掉；
          处理完了（_execution_active 变回 False）、没被并进去、也没走到 on_llm_request：认得「没被并进去」→ 丢掉（跟 4.29.4 一样：
          没叫模型的不记），认不出（键改了名）→ 转正（宁可多记一句找它的话）；
          一直没定下来、过了 15 分钟 → 转正"""
        ev = ln.get("_ev")
        if ev is None:
            return "promote"
        if fk.was_steered(ev):
            return "promote"
        if _stopped(ev) or fk.default_llm_blocked(ev) or self._recalled_early(ev):
            return "drop"
        if getattr(ev, "_execution_active", None) is False:
            return "drop" if self.steer_key_ok() else "promote"
        if now - _f(ln.get("ts"), now) > TENT_TTL:
            return "promote"
        return "wait"

    def _settle(self, scope, now=None):
        """这个会话的暂记行能定的都定下来（提炼前、机器人回完一轮时）→ 转正了几行"""
        p = self.pending.get(scope)
        if not p or not any(ln.get("tent") for ln in p["lines"]):
            return 0
        now = time.time() if now is None else float(now)
        keep, up, dropped = [], 0, 0
        for ln in p["lines"]:
            if ln.get("tent"):
                st = self._tent_state(ln, now)
                if st == "drop":
                    dropped += 1
                    continue
                if st == "promote":
                    self._confirm(ln, scope)
                    p["last"] = max(_f(p.get("last")), _f(ln.get("ts")))
                    up += 1
            keep.append(ln)
        if up or dropped:
            p["lines"] = keep
            self._touch(scope)
        return up

    def _rounds(self, p):
        """攒了几轮：真人说的、定下来了的（暂记行不算，别家机器人的不算）"""
        return sum(1 for ln in p["lines"] if ln.get("role") == "user" and not ln.get("tent"))

    def _trim(self, scope, p, now=None):
        """这个会话攒的超过 80 行：先扔最早的、不急的（明说「记住」的最后才扔）→ 扔了几行（计入今天的 dropped_lines）"""
        keep, over = _trim_lines(p["lines"])
        if over > 0:
            p["lines"] = keep
            self._dropped(scope, over, now)
            self._touch(scope)
        return over

    # ───────── 明说「记住 / 你记错了」：加急提炼（memhyg-02）─────────
    def explicit_on(self):
        return truthy(self.sub("extract").get("explicit"), True)

    def explicit_idle(self):
        """明说「记住」以后停几秒没人说话就提炼（extract.explicit_idle_sec，默认 60）"""
        return num(self.sub("extract").get("explicit_idle_sec"), EXPLICIT_IDLE, 1.0, 3600.0)

    @staticmethod
    def _urgent(p):
        """这个会话里有没有明说「记住」、已经定下来的行（暂记行还没定，不算）"""
        return any(ln.get("x") and ln.get("role") == "user" and not ln.get("tent") for ln in (p or {}).get("lines") or ())

    def _explicit_take(self, scope, uid, now):
        """这一句能不能加急：每人每天最多 10 次（今天的 explicit_by 里按 masker.key('u', 号) 记，落盘；再多照常攒）"""
        uid = str(uid or "")
        if not uid:
            return False
        d = self.store.today(now)
        by = d.get("explicit_by")
        if not isinstance(by, dict):
            by = d["explicit_by"] = {}
        k = self.masker.key("u", uid)
        n = int(_f(by.get(k)))
        if n >= EXPLICIT_PER_DAY:
            self._say_once(f"xcap:{k}", d["day"], "info", f"{TAG} {self.masker.uid(uid)} 今天明说「记住」已经加急了 {EXPLICIT_PER_DAY} 次："
                                                         "再说的照常攒着，攒够轮数再整理")
            return False
        by[k] = n + 1
        self.store.bump("explicit", now=now)
        _say("info", f"{TAG} {self._where(scope)}有人明说了要记（或者纠正了一句）：停 {_n(self.explicit_idle())} 秒没人说话就整理一次"
                     "（不用等攒够轮数，照样算今天的次数）")
        return True

    def _maybe_extract(self, scope, now, idle=False):
        p = self.pending.get(scope)
        if not p:
            return False
        if not self.scope_on(scope):
            # 这个群 / 私聊在配置里关掉了（保存配置会重载插件，新实例从 pending.json 接回了以前攒的）：不提炼、不花钱 ——
            # 关掉 = 这里不记（攒着的在 _pend_restore / idle_loop 里丢掉）
            return False
        if self.held(scope, now):   # 面板「这一阵」设了先别记：这阵子不整理（不花钱）；之前攒的到点以后接着整理
            return False
        self._settle(scope, now)   # 4.30 的暂记行：能定的先定下来（被并进去的转正，被停掉 / 被拦下的丢掉；退避中也定，事件引用早点放掉）
        if scope in self.busy:
            return False
        if self.store.readonly or self.store.closed:   # 存档读不了：先不提炼（记下的存不了，攒着的留着）
            return False
        if now < self._retry_at(p):   # 这个会话上次失败了：退避 10 → 20 → 40 分钟
            return False
        e = self.sub("extract")
        n = self._rounds(p)
        every = num(e.get("every_rounds"), 10, 1, 500)
        # 明说「记住 / 你记错了」：停 60 秒就提炼，不看 min_rounds / every_rounds（照样占账本名额；关掉 extract.explicit 就照老规矩）
        urgent = idle and self.explicit_on() and self._urgent(p) and now - _f(p.get("last")) >= self.explicit_idle()
        if urgent:
            pass
        elif idle:
            if n < num(e.get("min_rounds"), 3, 1, 500) or now - p["last"] < num(e.get("idle_min"), 10.0, 0.05, 1440.0) * 60:
                return False
        elif n < every:
            return False
        if self._breaker_wait(now):   # 全局连续失败 5 次：熔断 10 分钟（再失败逐次加倍）
            return False
        if self._failed_out(now):     # 今天失败满「每天上限」次：今天不再试（失败不扣次数，可超时的多半照样收了钱）
            return False
        # 先占名额再调：占不到（今天 / 这一小时 / token 到上限）→ 攒着的留着（加急的那几行也留着，明天额度恢复了再提炼）
        ticket = self._reserve([ln for ln in p["lines"] if not ln.get("tent")], now)
        if ticket is None:
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._refund(ticket, now)
            return False
        self.busy.add(scope)
        t = loop.create_task(self._extract(scope, ticket=ticket, urgent=urgent))
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return True

    def _idle_gap(self):
        """空闲检查隔多久一次：平时 20 秒；明说「记住」的等待调短了（e2e 里）就跟着短一点"""
        try:
            return max(1.0, min(20.0, self.explicit_idle() / 3)) if self.explicit_on() else 20.0
        except Exception:  # noqa: BLE001
            return 20.0

    async def idle_loop(self):
        """对话停了一阵、攒的又够几轮（或者有人明说了要记）：提炼一次（重启以后，pending.json 里接上的那几段也在这里接着提炼）"""
        while not self.p._closed:
            await asyncio.sleep(self._idle_gap())
            try:
                if self.watch:
                    self._sweep_watch()   # 提起以后 10 分钟他没再说话：按「没说不对」结算（memhyg-C2）
                self.holds.sweep()        # 「这一阵」到点的清掉（每条记一行「到点了，恢复」）
                if not self.standalone():
                    continue
                self._pend_open()
                now = time.time()
                self._drop_excluded(now)   # 配置里关掉了的群 / 私聊：攒着的丢掉（不提炼）
                for scope in list(self.pending):
                    self._maybe_extract(scope, now, idle=True)
            except Exception as e:  # noqa: BLE001
                _warn(f"{TAG} 看要不要提炼时出错：{e!r}")

    def _olds(self, scope, lines, names):
        """给模型看的「已经记得的事」：跟这段聊天有关的 + 这几个人最近记的（新说法冲突时它能写 replaces）"""
        facts = self.store.active(scope)
        if not facts:
            return []
        body = " ".join(str(ln.get("text") or "") for ln in lines)
        w = self._w[1] or {}
        qt = set(text.terms(body, names))
        nset = recall.name_set(names)
        scored = sorted(((recall.evidence(f, qt, w, (), names, nset), f) for f in facts), key=lambda x: -x[0])
        out = [f for ev, f in scored if ev >= 1.0][:12]
        speakers = {str(ln.get("uid")) for ln in lines if ln.get("uid")}
        mine = sorted((f for f in facts if str(f.get("uid") or "") in speakers and f not in out), key=lambda f: -float(f.get("ts") or 0))
        return out + mine[: max(0, 16 - len(out))]

    async def _extract(self, scope, ticket=None, urgent=False):
        """提炼一次。ticket：_maybe_extract 已经在账本里占好的名额；没给（直接调）就在这里占，占不到不调。
        结束前名额要么记成「真调成了」（record：按 usage 记 token 和模型；格式认不出也算 —— 真花了 token），
        要么退回（refund：超时、抛错、role=err、没有模型、请求没发出去）。
        4.30 还没定下来的暂记行这次先不交给模型（留着下次）。urgent：这次是明说「记住」加急的（只影响日志那一句）"""
        e = self.sub("extract")
        p = self.pending.get(scope)
        held = ticket is not None   # 占好的名额没用上（比如这段刚被全删 / 撤回清空）也要退回
        sent = False
        try:
            if not p or not p["lines"]:
                return
            now = time.time()
            self._settle(scope, now)
            lines = [ln for ln in p["lines"] if not ln.get("tent")]
            if not lines:
                return
            seq0, rseq0 = self.wipe_seq, self.recall_seq
            if ticket is None:
                if self.store.readonly or self.store.closed:
                    return
                ticket = self._reserve(lines, now)
                if ticket is None:
                    return
            held = True
            names = list({ln.get("name") for ln in lines if ln.get("name")} | self._known_names())
            if self._w[1] is None:  # 挑「可能相关的旧记忆」用：旧一点的分量也够用，没有才算
                await self.weights_async()
            olds = self._olds(scope, lines, names)
            max_facts = num(e.get("max_facts"), 8, 1, 30)
            sysp, user, idmap = extract.build(lines, olds, now, self.tz(), max_facts)
            pick = await self._pick_model(scope)
            pid = str(pick.get("id") or "")
            self._note_model(pick, now)
            timeout = num(e.get("timeout_sec"), 90.0, 5.0, 600.0)
            try:
                if not pid:
                    raise _NoModel(f"没有能用的提炼模型（{pick.get('how') or '没配'}）")
                sent = True
                resp = await asyncio.wait_for(
                    self.p.context.llm_generate(chat_provider_id=pid, prompt=user, system_prompt=sysp), timeout)
                if str(getattr(resp, "role", "") or "") == "err":   # 有的模型把报错包成 LLMResponse(role="err") 交回来
                    raise _ModelError("模型返回了报错：" + fk.clip(getattr(resp, "completion_text", "") or "", 60))
            except Exception as ex:  # noqa: BLE001  超时、抛错、role=err：退回名额（失败不扣），退避、熔断
                held = False
                self._failed(scope, p, ex, ticket)
                return
            held = False
            # 调完模型以后的计数一律按现在的时刻记（等模型最长 timeout_sec，可能跨过零点：用开头那个 now 会把今天的数重置回昨天，
            # 下一次 today() 又重置成今天 —— 零点后记下的每人上限、拦下的计数就丢了）
            done_at = time.time()
            used = self.ledger.record(FEATURE, model=pid, resp=resp, prompt_text=sysp + "\n" + user)
            self.store.bump("calls", now=done_at)   # 跟账本对得上：只算真调成的（格式认不出的也算：真花了 token）
            self._api_ok(done_at)                    # 接口回了：全局连续失败清零（格式对不对另说）
            raw = getattr(resp, "completion_text", "") or ""
            if self.p._closed:
                return  # 等模型的时候插件停了：结果不要了（新实例会自己再提炼）
            items, known = extract.parse_ex(raw)
            if not known:   # 回了思考过程、截断的 JSON、一段话：这段聊天留着（以前当成「记下 0 条」把它们全清了）
                self._parse_failed(scope, p, lines, done_at)
                return
            self._succeeded(scope, p, done_at)
            cv = self.curve()
            # 等模型的这几秒到几十秒里有人「全删」了：他那几行说的不记（不然刚删的又记回来）
            gone = {u for q, u, sc in self.wipes if q > seq0 and (sc is None or sc == scope)}
            # 等模型的时候有人把原话撤回了：出处里有它的条不记（memhyg-06）
            gone_mids = {m for q, m, w in self.recalls if q > rseq0 and _recall_where_ok(scope, w)}
            rep = extract.apply(self.store, cv, scope, lines, items, idmap, time.time(), self.tz(), names, max_facts,
                                drop_uids=gone, drop_mids=gone_mids)
            # 交给模型的那几行拿掉（按是不是同一行认，不按位置：中间「全删」清过一遍，位置早就变了）；提炼时又来的几句留着，下次一起
            done = {id(ln) for ln in lines}
            p["lines"] = [ln for ln in p["lines"] if id(ln) not in done]
            self._touch(scope)
            self.store.bump("ok")
            for k in ("repeat", "superseded", "echo", "kept", "qq", "dates", "secret"):
                if rep.get(k):
                    self.store.bump(k, rep[k])
            if rep["added"]:
                self.store.bump("added", len(rep["added"]))
            for k, v in rep["blocked"].items():
                self.store.bump(k, v, sub="blocked")
            shadow = {k: v for k, v in (rep.get("shadow") or {}).items() if v}
            for k, v in shadow.items():   # 只计数不拦的（对不上原话）：今天的 shadow 里，不算「拦下」
                self.store.bump(k, v, sub="shadow")
            self._keep_samples(scope, rep, names)   # 拦下的那几句留个打码的样（面板「拦下的」，memhyg-12③）
            self.store.enforce_caps(cv, time.time())
            day = self.store.today()
            c = fk.fmt_count
            blocked = "、".join(f"{BLOCK_NAME.get(k, k)} {c(v)}" for k, v in rep["blocked"].items())
            shadowed = "、".join(f"{BLOCK_NAME.get(k, k)} {c(v)}" for k, v in shadow.items())
            tok = int(used.get("in", 0)) + int(used.get("hit", 0)) + int(used.get("out", 0))
            msg = (
                f"{self._where(scope)}提炼了一次：记下 {c(len(rep['added']))} 条"
                + (f"（又说了一遍 {c(rep['repeat'])}、改口 {c(rep['superseded'])}）" if rep["repeat"] or rep["superseded"] else "")
                + (f"；拦下 {blocked}" if blocked else "")
                + (f"；{shadowed}" if shadowed else "")
                + (f"；机器人复述的 {c(rep['echo'])} 条按想起来一次算（没另记）" if rep.get("echo") else "")
                + (f"；不是同一个人说的、没让新说法顶掉旧的 {c(rep['kept'])} 处（两种都留着）" if rep.get("kept") else "")
                + (f"；洗掉号码 {c(rep['qq'])} 处" if rep["qq"] else "")
                + (f"；去掉密钥 / 证件号 {c(rep['secret'])} 处" if rep.get("secret") else "")
                + (f"；日期改写 {c(rep['dates'])} 处" if rep["dates"] else "")
                + ("；有人明说了要记，没等攒够轮数" if urgent else "")
                + f"（今天第 {c(day.get('calls', 0))} 次，上限 {c(num(e.get('daily_max'), 20, 0, 10000))}；"
                + f"这次约 {c(tok)} token{'（按字数估的）' if used.get('est') else ''}）"
            )
            _say("info", f"{TAG} {msg}")
            self.store.event(msg)
            self.p.save()
        except Exception as ex:  # noqa: BLE001  我们自己出的错（不是模型）：这段先留着，退避一阵再试
            _warn(f"{TAG} 提炼出错：{ex!r}")
            if held:
                held = False
                self._refund(ticket)
            if p is not None:
                p["fail_at"] = time.time()
                p["fails"] = max(1, int(_f(p.get("fails"))))
                self._touch(scope)
            self._note_fail("internal", time.time())
        finally:
            # 被取消（停用 / 重载）：请求还没发出去 → 退回名额；已经发出去了 → 名额照算（多半已经花了钱，宁可少调一次也不超上限）
            if held and not sent:
                self._refund(ticket)
            self.busy.discard(scope)

    def _keep_samples(self, scope, rep, names=(), now=None):
        """提炼报告里拦下的样本（memhyg-12③）：已知名字逐个换成「阿*」（这段聊天里说话的人 + 记忆里的人）、5 位以上的数字打掉、
        截到 60 字再存（store：7 天、最多 50 条）。不在名单里的名字会漏（已知限制；面板要看原样也看不到：原文不存）→ 存了几条"""
        got = [s for s in rep.get("samples") or () if isinstance(s, dict) and str(s.get("text") or "").strip()]
        if not got or self.store.readonly or self.store.closed:
            return 0
        try:
            pat = text.name_pattern(set(self._mask_name_set()) | {str(x or "").strip() for x in names or ()})
            out = [dict(s, text=fk.clip(self._mask_text(s.get("text"), pat), SAMPLE_CHARS - 1)) for s in got]
            return self.store.note_samples(out, scope, now)
        except Exception as e:  # noqa: BLE001  留样出错不影响提炼
            _warn(f"{TAG} 存拦下的样本时出错（只影响面板「拦下的」那一页）：{e!r}")
            return 0

    # ───────── 小工具 ─────────
    def _known_names(self):
        return {str(f.get("who")) for f in self.store.active() if f.get("who") and f.get("who") != "我"}

    def _names(self, event):
        names = set(self._known_names())
        card, nick, _ = _raw_sender(event)
        names |= {x for x in (card, nick) if x}
        return sorted(names)

    async def weights_async(self):
        """全部记忆的词分量。只在记忆的内容变了（加、删、改状态）时重算，不按说话人分（人名在想起来时现算降权）；
        大的那一下放到线程里算，不卡别的群（3000 条要一两百毫秒）"""
        ver, w = self._w
        if w is not None and ver == self.store.version:
            return w
        job = self._w_job
        if job is not None and job[0] == self.store.version:
            return await asyncio.shield(job[1])
        ver = self.store.version
        snap = [{"text": f.get("text", ""), "key": f.get("key", "")} for f in self.store.active()]
        names = sorted(self._known_names())
        task = asyncio.ensure_future(asyncio.to_thread(recall.weights, snap, names))
        self._w_job = (ver, task)
        try:
            w = await asyncio.shield(task)   # 等的这一方被取消，算的那一下照样算完（别人还在等）
        finally:
            if self._w_job is not None and self._w_job[1] is task:
                self._w_job = None
        if ver == self.store.version or self._w[1] is None:
            self._w = (ver, w)
        return w

    # ───────── 进度：攒到哪了（/记忆 我的 为空时说这一句；第 8 批的体检也用这一份）─────────
    def left_today(self, now=None):
        """今天还能整理几次 →（还能几次, 每天上限）：读花费账本（今天占掉的 = 真调成的 + 正在调的），
        跟存档里今天调成的次数取大的（升级当天、手动改过存档时也不多给）"""
        cap = num(self.sub("extract").get("daily_max"), 20, 0, 10000)
        used = max(int(self.store.today(now).get("calls", 0) or 0), self._ledger_used(now))
        return max(0, cap - used), cap

    def progress(self, scope, uid="", now=None):
        """这个会话攒到哪了 → dict。只看不改（不调模型、不动攒着的聊天）。
        mode：off 这里没开 / lm 装着 LivingMemory、它在记 / yield 给别的长期记忆插件让路（第 7 批）/ no_extract 每天上限填了 0 /
        standalone 本插件自己记。yield 时 others 是检测到的那几个的名字。
        retry_min：这个会话上次失败了，还要等几分钟；breaker_min：连续失败熔断了，还要等几分钟；
        held：最近一次被账本挡下的原因（hourly 这一小时到上限 / tokens 今天的 token 到上限 / daily 今天的次数到上限）"""
        now = time.time() if now is None else float(now)
        self._pend_open()   # 重启以后还没人说话：也把 pending.json 里接上的算进来（只在单独用时打开）
        e = self.sub("extract")
        every = num(e.get("every_rounds"), 10, 1, 500)
        min_r = num(e.get("min_rounds"), 3, 1, 500)
        idle = num(e.get("idle_min"), 10.0, 0.05, 1440.0)
        left, cap = self.left_today(now)
        p = self.pending.get(scope) or {}
        users = [ln for ln in p.get("lines") or () if ln.get("role") == "user" and not ln.get("tent")]   # 暂记行还没定，不算
        rounds = len(users)
        mine = sum(1 for ln in users if str(ln.get("uid") or "") == str(uid)) if uid else rounds
        others = []
        held = None
        if not self.scope_on(scope):
            mode = "off"
        elif self.p.lm.layer_active():
            mode = "lm"
        elif callable(getattr(self.p.lm, "yielding", None)) and self.p.lm.yielding():
            mode = "yield"
            others = [str(e.get("name") or e.get("key")) for e in getattr(self.p.lm, "others", ()) or ()]
        elif self.held(scope, now):
            mode, held = "held", self.held(scope, now)   # 面板「这一阵」设了先别记（之前攒的留着，到点以后接着整理）
        elif cap <= 0:
            mode = "no_extract"
        else:
            mode = "standalone"
        idle_left = None
        if users and rounds >= min_r:
            idle_left = max(0.0, idle * 60 - (now - float(p.get("last") or now))) / 60
        retry = max(0.0, self._retry_at(p) - now) / 60 if _f(p.get("fail_at")) else 0.0
        st = self._xstate()
        breaker = max(0.0, _f(st.get("open_until")) - now) / 60 if int(_f(st.get("streak"))) >= TRIP_AFTER else 0.0
        kind, at = self._held
        if kind == "hourly" and now - at > 3600:
            kind = ""
        elif kind in ("daily", "tokens", "failed") and dates.day_of(at, self.tz(at)) != dates.day_of(now, self.tz(now)):
            kind = ""
        elif kind == "tokens_small":
            tok = self._caps()[2]
            if not tok or tok >= self._est_tokens([ln for ln in p.get("lines") or () if not ln.get("tent")]):
                kind = ""   # 上限改大了 / 改成不限了（够这个会话攒的这些整理一次）
        # 明说「记住」加急（memhyg-02）：还要停几秒才整理
        urgent = self.explicit_on() and self._urgent(p)
        xwait = max(0.0, self.explicit_idle() - (now - _f(p.get("last"), now))) if urgent else None
        return {"mode": mode, "rounds": rounds, "mine": mine, "every": every, "min_rounds": min_r, "idle_min": idle,
                "rounds_left": max(0, every - rounds), "idle_left_min": idle_left, "left_today": left, "daily_max": cap,
                "busy": scope in self.busy, "retry_min": retry, "fails": int(_f(p.get("fails"))), "breaker_min": breaker,
                "held": kind, "readonly": bool(self.store.readonly), "urgent": urgent, "urgent_wait_sec": xwait, "others": others,
                "hold_until": str((held or {}).get("until_text") or ""), "hold_where": str((held or {}).get("gk") or "")}

    def progress_text(self, scope, uid="", now=None, mine=True):
        """progress 写成一句给人看的（只说事实，系统口吻）。mine=False（体检里说这个群）：不写「你说的几句」"""
        g = self.progress(scope, uid, now)
        m = g["mode"]
        if m == "off":
            return "本插件在这里没开，不会记（" + self.off_why(scope) + "）。"
        if m == "held":
            where = {"*": "所有群", "p": "私聊里"}.get(g["hold_where"], "这里")
            return (f"{where}设了「先别记」，{self._to(g['hold_until'])}自己恢复：这阵子说的不记、不整理"
                    + (f"；之前攒的 {g['rounds']} 轮到点以后接着整理" if g["rounds"] else "") + "。")
        if m == "lm":
            return "现在是 LivingMemory 在记：本插件只当它的卫生层（写进它的库之前洗一道），自己不另外记。"
        if m == "yield":
            who = "、".join(g.get("others") or ()) or "别的长期记忆插件"
            return (f"装着别的长期记忆插件（{who}）：「{self._name('livingmemory.other_memory')}」设成了「只留禁忌、防冒充、自助」，"
                    "停用了本插件跟它重叠的那块，只留禁忌、防冒充和 /记忆 自助，不另外记"
                    "（它停用 / 卸载以后自动恢复）。")
        if m == "no_extract":
            return "整理记忆关着（「" + self._name("extract.daily_max") + "」填了 0）：只想起以前记的，不会新记。"
        if g["readonly"]:
            return "存档现在读不了（多半被杀毒 / 同步盘占着）：先不整理，攒着的聊天留着；占用解除后会自动恢复。"
        if g["busy"]:
            return f"这里攒的 {g['rounds']} 轮聊天正在整理，过一会儿再看。"
        today = f"今天还能整理 {fk.fmt_count(g['left_today'])} 次。"
        head = f"这里攒了 {g['rounds']} 轮聊天还没整理" + (f"（你说的 {g['mine']} 句）：" if mine else "：")
        if g["left_today"] <= 0:
            return (head if g["rounds"] else "这里还没攒下要整理的聊天（攒了 0 句）：") + \
                f"今天的整理次数用完了（每天 {fk.fmt_count(g['daily_max'])} 次），明天再记。"
        if g["held"] == "tokens_small":
            return ((head if g["rounds"] else "这里还没攒下要整理的聊天（攒了 0 句）：")
                    + "「" + self._name("extract.daily_token_max") + "」比整理一次的用量还小，一次都整理不了（明天也一样）："
                    "请管理员调大，或者填 0（不限）（" + self.where("plugin:extract.daily_token_max") + "）。")
        if g["held"] == "tokens":
            return (head if g["rounds"] else "这里还没攒下要整理的聊天（攒了 0 句）：") + "今天整理用的 token 到上限了，明天再记。"
        if g["held"] == "failed" and g["rounds"]:
            return head + "今天整理用的模型出错太多次了，今天先不再试（出错不扣次数），明天接着整理。"
        if g["breaker_min"] > 0 and g["rounds"]:
            return head + f"整理用的模型连着出错，先停一会儿，约 {math.ceil(g['breaker_min'])} 分钟后自动再试（出错不扣次数）。" + today
        if g["retry_min"] > 0 and g["rounds"]:
            return head + f"上次整理没成，约 {math.ceil(g['retry_min'])} 分钟后再试（没成的不扣次数）。" + today
        if g["held"] == "hourly" and g["rounds"] and (not g["rounds_left"] or g["urgent"]):
            return head + "这一小时整理的次数到上限了，过一会儿再整理。" + today
        idle_too = g["min_rounds"] < g["every"]   # 「停一阵也整理」要攒的轮数比「攒够就整理」少才有意义
        if not g["rounds"]:
            return (f"这里还没攒下要整理的聊天（攒了 0 句）：跟它聊满 {g['every']} 轮会整理一次"
                    + (f"（或者聊满 {g['min_rounds']} 轮以后停 {_n(g['idle_min'])} 分钟）" if idle_too else "") + "。" + today)
        if g["urgent"]:   # 明说「记住」：不等攒够轮数
            wait = math.ceil(g["urgent_wait_sec"] or 0)
            return head + (f"有人明说了要记：停 {wait} 秒没人说话就整理一次（不用等攒够轮数）。" if wait > 0
                           else "有人明说了要记：已经停够了，一分钟内会整理一次。") + today
        if not g["rounds_left"]:
            return head + "已经攒够了，马上整理。"
        if g["idle_left_min"] is not None:
            wait = math.ceil(g["idle_left_min"])
            when = (f"还差 {g['rounds_left']} 轮，或者停 {wait} 分钟，会整理一次。" if wait > 0
                    else f"还差 {g['rounds_left']} 轮；已经停够久了，一分钟内会整理一次。")
        else:
            when = (f"还差 {g['rounds_left']} 轮会整理一次"
                    + (f"（聊满 {g['min_rounds']} 轮以后停 {_n(g['idle_min'])} 分钟也会）" if idle_too else "") + "。")
        return head + when + today

    @staticmethod
    def _name(key):
        """配置项的中文名（_conf_schema.json 的 description，一字不差）"""
        return CK.name_of(key, _schema())

    def off_why(self, scope):
        """这个会话没开：是哪一项（「开启」关着 /「群里用」关着 / 不在「只在这些群里用」里 /「私聊里用」关着）+ 去哪改"""
        if not self.on():
            return "「" + self._name("main.enabled") + "」关着：" + self.where("plugin:main.enabled")
        pu = fk.parse_umo(scope)
        m = self.sub("main")
        if pu["type"] == "group":
            if not truthy(m.get("group"), True):
                return "「" + self._name("main.group") + "」关着：" + self.where("plugin:main.group")
            return "这个群不在「" + self._name("main.groups") + "」里：" + self.where("plugin:main.groups")
        return "「" + self._name("main.private") + "」关着：" + self.where("plugin:main.private")

    # ───────── /记忆 指令（系统口吻）─────────
    def _here(self, event):
        """群里只看 / 删这个群记的（私聊里的不在群里亮出来）；私聊里看 / 删所有地方的"""
        return event.unified_msg_origin if event.get_group_id() else None

    def _known_uids(self):
        """存档里出现过的号（「人#编码」反查用）"""
        s = self.store.data
        ids = {str(f.get("uid") or "") for f in s["facts"]} | {str(t.get("uid") or "") for t in s["taboos"]}
        ids |= {str(f.get("about") or "") for f in s["facts"]}   # 只被别人说起过的人也认得（/记忆 看 人#xxxx 看别人说的关于他的）
        ids |= {str(k) for k in s["protect"]} | {str(v) for v in s["owners"].values()}
        for p in self.pending.values():
            ids |= {str(ln.get("uid") or "") for ln in p.get("lines") or ()}
        return {i for i in ids if i}

    def uids_by_code(self, code, extra=()):
        """「人#xxxx」→ 对得上的号（编码只有 4 位，几千人里会撞几对：对上不止一个就让他改用 @）"""
        code = str(code or "").strip().lower()
        cand = self._known_uids() | {fk.norm_id(x) for x in extra if fk.norm_id(x)}
        return sorted(u for u in cand if self.masker.code("u", u) == code)

    def _target(self, event, toks, reply=True):
        """指令里指的是谁 →（号 / "", 出错时回的话 / ""）。认四种：@ 他、引用他的消息、人#编码、手打的 QQ 号（老用法）。
        统一做法里的第五种「上一次列表里的序号」本插件没有（没有人名列表）。@、编码、手打的号指了两个不同的人 → 让他只指一个；
        都没有才看引用（引用常常只是顺手）。reply=False：不看引用（/记忆 删、全删时普通群友引用了别人的消息，删的照旧是他自己的）"""
        ats, rep = _mentions(event)
        found = list(ats)
        me = fk.norm_id(event.get_sender_id())
        for t in toks:
            t = str(t or "").strip()
            if not t:
                continue
            m = _AT_TEXT.match(t)
            if m:
                found.append(m.group(1))
                continue
            m = _PERSON_CODE.match(t)
            if m:
                code = m.group(1).lower()
                hits = self.uids_by_code(code, extra=(me,))
                if not hits:
                    return "", f"（系统提示）没认出「人#{code}」：这个人还没被记过什么。也可以 @ 他、或者引用他的消息再发。"
                if len(hits) > 1:
                    return "", f"（系统提示）「人#{code}」对上了不止一个人（编码只有 4 位，偶尔会撞）：请改用 @ 他、或者引用他的消息再发。"
                found.append(hits[0])
                continue
            if t.isdigit() and len(t) >= 5:
                found.append(t)
        uniq = list(dict.fromkeys(fk.norm_id(x) for x in found if fk.norm_id(x)))
        if len(uniq) > 1:
            return "", "（系统提示）一次只能指一个人：@ 他、引用他的消息、人#编码、QQ 号选一种。"
        if uniq:
            return uniq[0], ""
        return (rep if reply else ""), ""

    def manage_role(self, event):
        """能不能管别人的记忆 →（"astrbot" / "owner" / "admin" / "", 身份名）。
        只认 AstrBot 管理员和 QQ 给的群身份（原始事件的 sender.role，改名片、自称都没用）；
        群主 / 群管理员只在群里算、只管本群，guard.group_admin_manage 关了就不算；
        认出来的别家机器人（平台标的、guard.bot_ids、装了认 AI 时它的 is_bot）就算是群管理员也不听它的（统一做法一.8，跟 /记忆 体检一样）"""
        allow = ["astrbot"]
        if fk.group_id_of(event) and truthy(self.sub("guard").get("group_admin_manage"), True):
            allow += ["owner", "admin"]
        try:
            ok, key, label, _rank = fk.authority(event, self.p.context, allow=tuple(allow))
        except Exception:  # noqa: BLE001
            return "", "群友"
        if ok and self._is_other_bot(event, fk.sender_id_of(event)):
            return "", label
        return (key, label) if ok else ("", label)

    def _no_view_right(self, event):
        """不让看别人的：按场合说清楚谁能看"""
        if not fk.group_id_of(event):
            out = "（系统提示）私聊里看别人的记忆只给 AstrBot 管理员（群主、群管理员在自己群里能看本群的）；看自己的发 /记忆 我的。"
            try:
                ids = self.p.context.get_config().get("admins_id") or []
            except Exception:  # noqa: BLE001
                ids = None
            if isinstance(ids, (list, tuple)) and not any(str(x).strip().isdigit() and len(str(x).strip()) >= 5 for x in ids):
                # AstrBot 管理员里一个 QQ 号都没有（出厂是 ["astrbot"]）：多半是装插件的人自己，告诉他下一步（跟 /记忆 体检被拒时一样）
                out += "\n要在私聊里用：在 WebUI 的" + fk.where_text("astrbot:admins_id") + "里填上你的 QQ 号（私聊发 /sid 能看到号）。"
            return out
        if not truthy(self.sub("guard").get("group_admin_manage"), True):
            return ("（系统提示）看别人的记忆只给 AstrBot 管理员（「" + self._name("guard.group_admin_manage") + "」关着："
                    + self.where("plugin:guard.group_admin_manage") + "）；看自己的发 /记忆 我的。")
        return "（系统提示）看别人的记忆只给本群群主、群管理员和 AstrBot 管理员；看自己的发 /记忆 我的。"

    def _outranked(self, role, target, scope):
        """群主 / 群管理员不能动比自己身份高的人的记忆：AstrBot 管理员的只有 AstrBot 管理员能动；本群群主的，群管理员动不了。
        群主是谁按 QQ 给的身份记下的（他在本群说过话才知道）"""
        if role == "astrbot":
            return False
        try:
            admins = {str(x) for x in (self.p.context.get_config().get("admins_id") or [])}
        except Exception:  # noqa: BLE001
            admins = set()
        if target in admins:
            return True
        gid = fk.parse_umo(scope)["group_id"]
        return role == "admin" and bool(gid) and self.store.owner_of(gid) == target

    def _list_text(self, uid, scope, *, whose="你", page="", event=None, cmd="/记忆 我的", foot=None, lm_private=False, mask=False):
        """他的记忆 + 禁忌 +（第 6 批）别人说的关于他的（单独一节：说话人名字打码，只能「忘掉」）。
        lm_private（第 7 批）：后面会接上「LivingMemory 里你的私聊记忆」那一节（cmd_mine_async），这里那句说明跟着改。
        mask=True（/记忆 看 别人的：群主、群管理员、AstrBot 管理员看，回复发在群里 / 私聊里给别人看）：正文、禁忌词里的已知名字打码
        （「阿*」，统一做法一.2：群里的指令回复不出现群友名字）；本人看自己的（/记忆 我的）照旧是原文 —— 那是他自己的数据"""
        items = self.store.listing(uid, scope)
        abouts = self.store.about_me(uid, scope)
        now, cv = time.time(), self.curve()
        pat = self._name_pat() if mask else None
        hide = (lambda s: self._mask_text(s, pat)) if mask else (lambda s: s)
        where = "这个群里" if scope else "所有地方"
        if lm_private:
            lm_line = "装着 LivingMemory：它在私聊里记的你的事见下面（L 开头的编号）；别处记的不在这里，也不归本插件删（要删请管理员用它自己的指令）。"
        elif self.p.lm.installed():
            lm_line = "装着 LivingMemory：它记的不在这里，也不归本插件删（要删请管理员用它自己的指令）。"
        elif callable(getattr(self.p.lm, "yielding", None)) and self.p.lm.yielding():
            lm_line = ("装着别的长期记忆插件：它记的不在这里，也不归本插件删（「" + self._name("livingmemory.other_memory")
                       + "」设成了「只留禁忌、防冒充、自助」：本插件停用了跟它重叠的那块，只留禁忌和以前记的）。")
        else:
            lm_line = ""
        if not items and not abouts:
            extra = self.store.old_count(uid, scope)
            out = f"（系统提示）机器人在{where}没记{whose}什么。" + (f"（还有 {extra} 条旧说法 / 忘掉的，/记忆 全删 能一起删）" if extra else "")
            if event is not None:   # 看自己的：说清楚攒到哪了、什么时候会整理（不然装完像没反应）
                out += "\n" + self.progress_text(fk.umo_of(event), uid, now)
            return out + (("\n" + lm_line) if lm_line else "")
        entries = list(items) + [("about", f) for f in abouts]
        pages = max(1, math.ceil(len(entries) / PAGE))
        pg = min(max(1, int(_short_num(page) or 1)), pages)
        shown = entries[(pg - 1) * PAGE: pg * PAGE]
        rows = [f"（系统提示）机器人在{where}记的{whose}的事（# 后面是编号）："]
        tz = cv.tz
        about_head = False
        marked = False
        for kind, x in shown:
            tail = f" · {self._where(x.get('scope')).strip()}" if not scope and self._where(x.get("scope")).strip() else ""
            if kind in ("fact", "about"):
                if kind == "about" and not about_head:
                    about_head = True
                    rows.append(f"别人说的关于{whose}的（只能「忘掉」：/记忆 删 <编号> 以后不再想起，不是真删）：")
                s = cv.state(x, now)
                r = cv.clarity(x, now)
                t = hide(x["text"])
                if x.get("date"):
                    t = dates.annotate(t, x["date"], bool(x.get("date_approx")), now, tz)
                lab = STATE_NAME.get(s, s) + ("" if s == "pinned" else f" {round(r * 100)}%")
                hold = self.hold_words(x, cv, now)
                if hold:
                    lab += f"（{hold}）"
                mark = self.react_mark(x)   # 他说过这条不对 / 不想聊（memhyg-C2）
                if mark:
                    lab += f" · {mark}"
                    marked = True
                by = f" · {self._mask_who(x.get('who')) or '某人'} 说的" if kind == "about" else ""
                rows.append(f"#{x['sid']} {t}{by} · {lab} · {dates.ago(x.get('said') or x.get('ts') or now, now, tz)}" + tail)
            else:
                w_ = hide(x["what"])
                what = f"别叫{whose}「{w_}」" if x.get("kind") == "叫" else f"别提「{w_}」"
                rows.append(f"#{x['sid']} （禁忌）{what}" + tail)
        extra = self.store.old_count(uid, scope)
        if extra:
            rows.append(f"另有 {extra} 条旧说法 / 忘掉的（不会再想起，全删时一起删）。")
        if marked:
            rows.append("标了「说过记错了 / 没这回事」的不会再被加强、不太会想起；确实不对就直接删：/记忆 删 <编号>。")
        if lm_line:
            rows.append(lm_line + ("这里只有禁忌和以前记的。" if self.p.lm.layer_active() else ""))
        if pages > 1:   # 只有一页时不加这一行
            rows.append(f"第 {pg}/{pages} 页" + (f"，发 {cmd} {pg + 1} 看下一页" if pg < pages else "（最后一页）"))
        rows.append(foot or ("删一条：/记忆 删 <编号>（比如 /记忆 删 " + str(shown[0][1]["sid"]) + "）　全删：/记忆 全删"
                             + ("（别人说的关于你的一起忘掉）" if abouts else "")))
        return "\n".join(rows)

    @staticmethod
    def react_mark(f):
        """他说过这条不对 / 不想聊（memhyg-C2）→ /记忆 我的、面板上的标记：「说过记错了」「说过没这回事」「说过不想聊（问起才提）」；没有 → "" """
        bits = []
        try:
            n = int(f.get("disputed") or 0)
        except (TypeError, ValueError):
            n = 0
        if n > 0:
            bits.append(MARK_NAME.get(str(f.get("disputed_kind") or ""), MARK_NAME["correct"]))
        if f.get("avoid"):
            bits.append(AVOID_MARK)
        return "、".join(bits)

    @staticmethod
    def hold_words(f, cv, now):
        """还没到的事保到哪天（/记忆 我的、面板「还能记清」用）：「到 12-15 之前不会淡」/ 日子是「约」的「到约 12-15 之前不会忘」；不保 → "" """
        h = cv.hold(f, now)
        if not h:
            return ""
        day = dates.md(h[1], dates.day_of(now, cv.tz).year)
        return f"到约 {day} 之前不会忘" if f.get("date_approx") else f"到 {day} 之前不会淡"

    def cmd_mine(self, event, page="", lm_private=False):
        out = self._list_text(str(event.get_sender_id()), self._here(event), page=page, event=event, lm_private=lm_private)
        # 面板「这一阵」设了先别记：顶上说一句（不然机器人嘴上答应「记住了」，群友会以为记了；进度那句里已经说了的不重复）
        note = self.hold_note(fk.umo_of(event)) if self.standalone() else ""
        return (note + "\n" + out) if note and "先别记" not in out else out

    def _lm_private_ok(self, event):
        """LivingMemory 里他的私聊记忆那一块这条消息里能不能用（lm.private_ok；单测的假环境、出错 → 不能）"""
        fn = getattr(getattr(self.p, "lm", None), "private_ok", None)
        try:
            return bool(callable(fn) and fn(event)[0])
        except Exception:  # noqa: BLE001
            return False

    async def cmd_mine_async(self, event, page=""):
        """/记忆 我的（main.py 调这个）：照旧先列本插件记的（同步的 cmd_mine）；私聊里、LivingMemory 那一块能用时（lm.private_ok：
        版本测过、它引擎的方法签名对得上、作用域是 legacy / session），第一页末尾再接一节「LivingMemory 里你的私聊记忆」
        （它的引擎是 async 的，所以放这里）。那一块不能用 / 读出错 → 跟以前一样。
        最后一行（v0.3.0，统一做法十.7）：跟 AstrBot 自带的关系（ASTR_NOTE）"""
        lm = getattr(self.p, "lm", None)
        if int(_short_num(page) or 1) > 1 or not self._lm_private_ok(event):
            return self.cmd_mine(event, page) + "\n" + ASTR_NOTE
        try:
            sec = await lm.private_section(event)
        except Exception as e:  # noqa: BLE001
            _warn(f"{TAG} 读 LivingMemory 的私聊记忆出错（这一节不显示）：{e!r}")
            sec = ""
        out = self.cmd_mine(event, page, lm_private=bool(sec))
        return out + ("\n" + sec if sec else "") + "\n" + ASTR_NOTE

    def cmd_view(self, event, qq="", page=""):
        """看某人的：AstrBot 管理员哪里都能看（群里只看本群的、私聊里看所有地方的）；本群群主、群管理员只在本群、只看本群的"""
        me = fk.norm_id(event.get_sender_id())
        toks = [qq, page]
        target, err = self._target(event, toks)
        if err:
            return err
        pg = next((t for t in toks if _short_num(t)), "")
        if not target:
            return "（系统提示）用法：/记忆 看 <@他 / 引用他的消息 / 人#编码 / QQ号> [页码]。看自己的发 /记忆 我的"
        if target == me:
            return self._list_text(me, self._here(event), page=pg, event=event)
        role, _label = self.manage_role(event)
        if not role:
            return self._no_view_right(event)
        code = self.masker.uid(target)
        if role == "astrbot":
            foot = f"删一条：/记忆 删 <编号> {code}（真删，先回一次确认）　全删：/记忆 全删 {code}"
        else:
            foot = (f"忘掉一条：/记忆 删 <编号> {code}　全忘掉：/记忆 全删 {code}（群主、群管理员是「忘掉」：不再想起，{FIND_BACK}："
                    + fk.panel_where("鱼力max · 记忆卫生")["text"] + "）")
        return self._list_text(target, self._here(event), whose=code, page=pg, cmd=f"/记忆 看 {code}", foot=foot, mask=True)

    def _audit(self, me, label, what, now=None, detail=""):
        """审计：谁（人#xxxx（身份））做了什么 —— 事件记录 + 日志，都是打过码的。
        detail（打过码的正文摘录）只进事件记录、不进日志，而且只给软删（忘掉：存档里本来就还在，面板能找回）用；
        真删的（本人删、AstrBot 管理员删）只写谁、删了第几条、是记忆还是禁忌 —— 删掉的东西不在日志、事件、备份里换个地方又留下来"""
        line = f"{self.masker.uid(me)}（{label}）{what}"
        self.store.event(line + (f"：{detail}" if detail else ""), now)
        _say("info", f"{TAG} {line}")

    def _sure(self, event, *args):
        """这一句带了「确认」没有（AstrBot 会把 @ 的名字拆成好几段，「确认」可能挤出了参数：整句也找）"""
        return "确认" in [str(a or "").strip() for a in args] or "确认" in str(getattr(event, "message_str", "") or "").split()

    def cmd_del(self, event, n, qq=""):
        me = fk.norm_id(event.get_sender_id())
        n, qq = str(n or "").strip(), str(qq or "").strip()
        if _is_person_token(n) and not _is_person_token(qq):   # 先写人、后写编号：/记忆 删 @他 3
            n, qq = qq, n
        sure = self._sure(event, qq)
        if qq == "确认":
            qq = ""
        # 普通群友引用了别人的消息再发 /记忆 删 3：删的照旧是他自己的 #3（引用常常只是顺手）；有管理身份的才认引用指人
        role0, label0 = self.manage_role(event)
        target, err = self._target(event, [qq], reply=bool(role0))
        if err:
            return err
        target = target or me
        role, label = "", ""
        if target != me:
            role, label = role0, label0
            if not role:
                return "（系统提示）只能删自己的。"
        if not n:
            return "（系统提示）用法：/记忆 删 <编号>（编号是 /记忆 我的 里 # 后面的数字）"
        if self.store.readonly:   # 存档读不了：删了也存不下去，重启后又回来 —— 不假装删了
            return READONLY
        scope = self._here(event)
        code = self.masker.uid(target)
        if role in ("owner", "admin"):
            return self._group_forget_one(me, role, label, target, n, scope)
        if target != me and self._del_preview_needed(me, target, n, scope, sure):
            # AstrBot 管理员删别人的一条是真删（连备份一起清）：先回会删哪一条，2 分钟内带「确认」再发才删（统一做法一.4）
            return self._del_preview(me, target, n, scope)
        # 按编号删（每条一个固定的编号），不按「列表里第几条」—— 看完列表、中间来一次提炼也不会删错
        got = self.store.delete_item(target, n, scope)
        if not got:
            # 别人说的关于他的（memhyg-C4）：本人（或者 AstrBot 管理员替他）只能「忘掉」—— 那是别人说的话，不真删
            ab = self.store.forget_about(target, n, time.time(), scope)
            if ab is not None:
                return self._forgot_about(me, target, label or "本人", ab)
            return "（系统提示）没有这个编号（或者不是" + ("你" if target == me else code) + "的、不是这个群的）。先发 /记忆 我的 看编号。"
        kind, x = got
        self._drop_injects([x.get("scope")])
        self.confirm.pop((me, target, scope or "", f"del:{x.get('sid')}"), None)
        what = x["text"] if kind == "fact" else (f"禁忌：别叫「{x['what']}」" if x.get("kind") == "叫" else f"禁忌：别提「{x['what']}」")
        where = self._where(scope).strip() if scope else ""
        if target == me:
            self._audit(me, "本人", f"删了自己的 #{x.get('sid')}（{KIND_NAME.get(kind, kind)}）")
        else:
            self._audit(me, label, f"删了 {code} 的 #{x.get('sid')}（{KIND_NAME.get(kind, kind)}" + (f"，{where}" if where else "") + "）")
        self.p.save(force=True)
        # 真删：备份、坏档里的这一条也删（memhyg-11：「自己删的是真删」，不在备份里再留 3 天）
        self._scrub(scrub_items(target, fact_ids=self.store.last_gone) if kind == "fact" else scrub_items(target, taboo=x))
        if target != me:   # 回给别人看的：只写编号，不复述原文（群里的指令回复不出现群友名字、不把删掉的东西再发一遍）
            return f"（系统提示）删掉了 #{x.get('sid')}（{code} 的{KIND_NAME.get(kind, kind)}；连备份里的一起删了，找不回来）"
        return f"（系统提示）删掉了 #{x.get('sid')}：{what}"

    def _del_preview_needed(self, me, target, n, scope, sure):
        """AstrBot 管理员删别人的这一条：要不要先预览（这条是他的、真删得到的，而且 2 分钟内没确认过）"""
        kind, x = self.store.find_sid(n)
        if x is None or (scope is not None and x.get("scope") != scope):
            return False   # 没有这一条 / 不是这个群的：照旧回「没有这个编号」（下面 delete_item 会说）
        if kind == "fact" and (store_owner(x) != target or x.get("status", "active") != "active"):
            return False   # 不是他说的（可能是别人说的关于他的：那是「忘掉」，软删不用确认）
        if kind == "taboo" and str(x.get("uid") or "") != target:
            return False
        key = (me, target, scope or "", f"del:{x.get('sid')}")
        if sure and self.confirm.get(key, 0) >= time.time():
            return False
        return True

    def _del_preview(self, me, target, n, scope):
        """预览：会删他的哪一条（只写编号和是记忆还是禁忌，不复述原文），记下确认的期限"""
        kind, x = self.store.find_sid(n)
        code = self.masker.uid(target)
        sid = x.get("sid")
        self.confirm[(me, target, scope or "", f"del:{sid}")] = time.time() + CONFIRM_SEC
        return (f"（系统提示）要删掉 {code} 的 #{sid}（{KIND_NAME.get(kind, kind)}）吗？AstrBot 管理员删别人的是真删：连备份里的一起删，"
                f"找不回来。确认就在 2 分钟内发「/记忆 删 {sid} {code} 确认」。")

    def _forgot_about(self, me, target, label, f):
        """忘掉了一条别人说的关于他的：留一条打码的事件（谁忘掉的、第几条；正文打码的摘录只进事件、不进日志），马上存；
        备份里不动（是软删，面板能找回）。回执：本人的照旧写原文；替别人忘掉的只写编号"""
        shown = fk.clip(self._mask_text(f.get("text", ""), extra=(f.get("who"),)), 30)
        whom = "自己" if target == me else self.masker.uid(target)
        self._audit(me, label, f"忘掉了别人说的关于{whom}的 #{f.get('sid')}", detail=shown)
        self.p.save(force=True)
        if target != me:
            return (f"（系统提示）忘掉了 #{f.get('sid')}（别人说的关于{self.masker.uid(target)}的：以后不会再想起；"
                    "不是真删，AstrBot 管理员能在面板里找回）")
        return (f"（系统提示）忘掉了 #{f.get('sid')}：{f.get('text', '')}（这是别人说的关于你的：以后不会再想起；"
                "不是真删，AstrBot 管理员能在面板里找回）")

    def _group_forget_one(self, me, role, label, target, n, scope):
        """群主 / 群管理员删别人的一条 = 「忘掉」（软删：不再想起，AstrBot 管理员能在面板里找回）；只认本群的、在用的记忆"""
        code = self.masker.uid(target)
        if self._outranked(role, target, scope):
            return OUTRANKED
        kind, x = self.store.find_sid(n)
        if x is None or str(x.get("uid") or "") != target or x.get("scope") != scope:
            return f"（系统提示）没有这个编号（或者不是{code}的、不是这个群的）。先发 /记忆 看 {code} 看编号。"
        if kind == "taboo":
            return f"（系统提示）#{x.get('sid')} 是他自己要求的禁忌，群主、群管理员删不了（他自己能删，或者找 AstrBot 管理员）。"
        if x.get("status", "active") != "active":
            return f"（系统提示）#{x.get('sid')} 已经不在用了（忘掉过或者改过），不会再想起。"
        now = time.time()
        self.store.forget(x["id"], now, why=ADMIN_FORGET_WHY)
        self._audit(me, label, f"忘掉了 {code} 在{self._where(scope).strip() or '这里'}的 #{x.get('sid')}", now,
                    detail=fk.clip(self._mask_text(x["text"]), 30))
        self.p.save(force=True)
        # 回执发在群里：只写编号，不复述原文（统一做法一.2：群里的指令回复不出现群友名字）
        return f"（系统提示）忘掉了 #{x.get('sid')}（{code} 的一条：不会再想起；AstrBot 管理员能在面板里找回）"

    def cmd_wipe(self, event, a="", b=""):
        me = fk.norm_id(event.get_sender_id())
        args = [x for x in (str(a or "").strip(), str(b or "").strip()) if x]
        # 「确认」也从整句里找：@ 的名字带空格时 AstrBot 会把它拆成好几段，「确认」就挤出了这两个参数
        sure = self._sure(event, *args)
        # 普通群友引用了别人的消息再发 /记忆 全删：删的照旧是他自己的；有管理身份的才认引用指人
        role0, label0 = self.manage_role(event)
        target, err = self._target(event, [x for x in args if x != "确认"], reply=bool(role0))
        if err:
            return err
        target = target or me
        role, label = "", ""
        if target != me:
            role, label = role0, label0
            if not role:
                return "（系统提示）只能删自己的。"
        if self.store.readonly:   # 存档读不了：删了也存不下去，重启后又回来 —— 不假装删了
            return READONLY
        scope = self._here(event)
        if role in ("owner", "admin"):
            return self._group_forget_all(me, role, label, target, scope, sure)
        key = (me, target, scope or "")
        now = time.time()
        items = self.store.listing(target, scope)
        old = self.store.old_count(target, scope)
        abouts = self.store.about_me(target, scope)   # 别人说的关于他的（C4）：全删时一起「忘掉」（软删）
        where = "这个群里" if scope else "所有地方"
        code = self.masker.uid(target)
        whose = "你" if target == me else code
        lm_note = "LivingMemory 里记的不归本插件管，这里删不掉，要删请管理员用它自己的指令（/lmem）。" if self.p.lm.installed() else ""
        if lm_note and target == me and self._lm_private_ok(event):   # 第 7 批：它在私聊里记的，本人能一条条归档
            lm_note += "它在私聊里记的你的事：/记忆 我的 能看，/记忆 删 L<编号> 能一条条归档。"
        if not items and not old and not abouts:
            self.confirm.pop(key, None)
            n_pend = self._purge_pending(target, scope)   # 还没存过东西，攒着没提炼的那几句也清掉（不然过一会儿又记上）
            if n_pend:
                self.store.event(f"{self.masker.uid(me)}（{'本人' if target == me else label}）全删：{whose if target != me else '自己'}"
                                 f"在{where}还没提炼的 {fk.fmt_count(n_pend)} 句清掉了")
            self.p.save(force=True)
            self._scrub(scrub_person(target, scope))   # 存档里没了，备份、坏档里可能还有（以前删的、淡出后清掉的）：一起删
            return f"（系统提示）机器人在{where}没记{whose}什么" + ("，还没整理的聊天也清掉了" if n_pend else "") + "。" + lm_note
        if not sure or self.confirm.get(key, 0) < now:
            self.confirm[key] = now + CONFIRM_SEC
            cmd = "/记忆 全删" + (f" {code}" if target != me else "") + " 确认"
            ab_note = f"别人说的关于{whose}的 {len(abouts)} 条会一起忘掉（不再想起，不是真删）" if abouts else ""
            if not items and not old:
                return (f"（系统提示）机器人在{where}没记{whose}自己说的；要忘掉别人说的关于{whose}的 {len(abouts)} 条吗"
                        f"（不再想起，不是真删）？确认就在 2 分钟内发「{cmd}」。")
            return (f"（系统提示）要删掉机器人在{where}记的{whose}的 {len(items)} 项" + (f"（另有 {old} 条旧说法）" if old else "")
                    + (f"；{ab_note}" if ab_note else "") + f"吗？删了找不回来。确认就在 2 分钟内发「{cmd}」。")
        self.confirm.pop(key, None)
        self._drop_injects(o.get("scope") for _k, o in items)
        nf, nt = self.store.delete_all(target, scope)
        na = self.store.forget_about_all(target, now, scope)
        self._purge_pending(target, scope)
        c = fk.fmt_count
        ab_log = f"、别人说的关于{'自己' if target == me else code}的忘掉 {c(na)} 条" if na else ""
        if target == me:
            self._audit(me, "本人", f"全删了自己在{where}的记忆：{c(nf)} 条、禁忌 {c(nt)} 条{ab_log}")
        else:
            self._audit(me, label, f"全删了 {code} 在{where}的记忆：{c(nf)} 条、禁忌 {c(nt)} 条{ab_log}")
        self.p.save(force=True)
        self._scrub(scrub_person(target, scope))   # 真删：备份（backups/）、坏档（.broken）里他的也删（memhyg-11）
        return (f"（系统提示）删掉了本插件在{where}记的{whose}的：记忆 {nf} 条" + (f"、禁忌 {nt} 条" if nt else "")
                + (f"；别人说的关于{whose}的 {na} 条忘掉了（不再想起）" if na else "")
                + "（还没整理的聊天也清掉了）。" + lm_note)

    def _group_forget_all(self, me, role, label, target, scope, sure):
        """群主 / 群管理员「全删」别人的 = 把他在本群在用的记忆全部「忘掉」（先回会动几条，2 分钟内带「确认」再发才做）；
        禁忌是他自己要求的，不动；他在本群还没整理的聊天也清掉（不然下次提炼又记回来）"""
        code = self.masker.uid(target)
        if self._outranked(role, target, scope):
            return OUTRANKED
        key = (me, target, scope or "")
        now = time.time()
        facts = [f for f in self.store.active(scope) if str(f.get("uid") or "") == target]
        if not facts:
            self.confirm.pop(key, None)
            n_pend = self._purge_pending(target, scope)
            if n_pend:
                self._audit(me, label, f"清掉了 {code} 在{self._where(scope).strip() or '这里'}还没整理的 {fk.fmt_count(n_pend)} 句", now)
            self.p.save(force=True)
            return f"（系统提示）机器人在这个群里没记{code}什么" + ("，还没整理的聊天也清掉了" if n_pend else "") + "。"
        if not sure or self.confirm.get(key, 0) < now:
            self.confirm[key] = now + CONFIRM_SEC
            return (f"（系统提示）要忘掉机器人在这个群里记的{code}的 {len(facts)} 条吗？忘掉的不会再想起（AstrBot 管理员能在面板里找回；"
                    f"他的禁忌是他自己要求的，不动）。确认就在 2 分钟内发「/记忆 全删 {code} 确认」。")
        self.confirm.pop(key, None)
        for f in facts:
            self.store.forget(f["id"], now, why=ADMIN_FORGET_WHY)
        self._purge_pending(target, scope)
        self._audit(me, label, f"忘掉了 {code} 在{self._where(scope).strip() or '这里'}的 {fk.fmt_count(len(facts))} 条记忆", now)
        self.p.save(force=True)
        return f"（系统提示）忘掉了机器人在这个群里记的{code}的 {len(facts)} 条（不会再想起，AstrBot 管理员能在面板里找回；还没整理的聊天也清掉了）。"

    def _purge_pending(self, uid, scope=None):
        """全删：他还没提炼的那几句也扔掉（不然下次提炼又记回来）；跟他的私聊整段扔掉（机器人回他的话里也有他的事）。
        也记一笔「第几次全删」：正在等模型的提炼回来时，他那几行说的不记 → 扔掉了几行。
        落了盘的（pending.json）同样删、立即写下去（LivingMemory 模式下也删：盘上可能还有以前单独用时攒的）；
        坏档里的也删；存档里再记一笔「谁、哪里、几点全删的」—— 万一这一下没写成，下次读 pending.json 时照样删掉"""
        uid = str(uid)
        self.wipe_seq += 1
        self.wipes.append((self.wipe_seq, uid, scope))
        del self.wipes[: max(0, len(self.wipes) - 200)]
        self._pend_open(force=True)
        n = 0
        for sc, p in self.pending.items():
            if scope is not None and sc != scope:
                continue
            before = len(p["lines"])
            if sc.endswith(f":FriendMessage:{uid}"):
                p["lines"] = []
            else:
                p["lines"] = [ln for ln in p["lines"] if str(ln.get("uid") or "") != uid]
            if len(p["lines"]) != before:
                n += before - len(p["lines"])
                self._touch(sc)
        self.store.note_wipe(uid, scope)
        self.store.drop_samples(uid, scope)   # 面板「拦下的」里从他的话来的样本（打过码的）也一起删（第 9 批）
        self._flush_pending_now()
        self._scrub_pending(uid, scope)
        return n

    # ───────── 面板（第 9 批：这里给数据；接口注册、体检、花费页、确认码在 main.py + modules/web_mod.py）─────────
    def _note_full(self):
        now = time.time()
        if now - self._full_logged > FULL_LOG_GAP:
            self._full_logged = now
            _say("info", f"{TAG} 面板打开了完整号码显示")

    def _who_item(self, uid, full):
        u = fk.norm_id(uid)
        it = self.masker.panel_item("u", u) if u else {"ref": "", "show": ""}
        out = {"uid": it["show"], "uid_ref": it["ref"]}
        if full:
            out["raw_uid"] = u
        return out

    @staticmethod
    def _link(f):
        """取代关系里的另一条：{id, sid}（面板写「取代了 #12」「被 #30 取代」）；没有 → None"""
        return {"id": str(f.get("id") or ""), "sid": f.get("sid")} if f else None

    def _fact_row(self, f, cv, now, pat, full=False, by_id=None):
        """面板上的一条记忆：默认打码（号码写「人#xxxx」「群#xxxx」、带 ref；名字只留第一个字；正文里的已知名字也打码）；
        full=True 才在同一条里带 raw_uid / raw_name / raw_text / raw_where / raw_impostor / raw_about"""
        by_id = by_id if by_id is not None else {x.get("id"): x for x in self.store.facts}
        st = f.get("status", "active")
        s = cv.state(f, now) if st == "active" else st
        a, b = cv.days_left(f, now)
        tz = cv.tz
        row = {
            "id": f["id"],
            "sid": f.get("sid"),
            "text": self._mask_text(f.get("text", ""), pat),
            "date": dates.show_date(f["date"], bool(f.get("date_approx")), now, tz) if f.get("date") else "",
            # 还没到的事保到哪天（「到 12-15 之前不会淡」）；不保 / 不在用 → ""
            "hold": self.hold_words(f, cv, now) if st == "active" else "",
            "who": self._mask_who(f.get("who", "")),
            "where": self._where_panel(f.get("scope")),
            "status": st,
            "state": s,
            "state_name": {"superseded": "已改", "forgotten": "忘掉了", "faded": "淡出了"}.get(s, STATE_NAME.get(s, s)),
            "clarity": round(cv.clarity(f, now) * 100),
            "lvl": cv.lvl(f),
            "half_life": round(cv.half_life(f), 1),
            "to_fuzzy": None if a is None else round(a, 1),
            "to_faint": None if b is None else round(b, 1),
            "said": int(f.get("said") or f.get("ts") or 0),
            "impostor": fk.mask_name(f["impostor"]) if f.get("impostor") else "",
            "src": len(f.get("src") or []),
            "why": f.get("why", ""),
            # 第 6 批：说的是谁（人#xxxx；本人说的 / 对不上 → 空）、是不是别人说的关于他的、并进来的孤儿条
            "about": self.masker.uid(f["about"]) if f.get("about") else "",
            "by_other": bool(recall.said_by(f)),
            "merged": bool(f.get("merged")),
            # 第 8 批（memhyg-C2）：他说过这条不对（几次、哪种）/ 不想聊；react 是给人看的那句（跟 /记忆 我的 一样）
            "disputed": int(_f(f.get("disputed"))),
            "disputed_kind": str(f.get("disputed_kind") or ""),
            "avoid": bool(f.get("avoid")),
            "react": self.react_mark(f),
            # 第 9 批：取代关系（memhyg-13④）、面板改字（memhyg-13②）、原话撤回了（memhyg-06）
            "replaces": [x for x in (self._link(by_id.get(i)) for i in f.get("supersedes") or ()) if x],
            "replaced_by": self._link(by_id.get(f.get("by"))) if f.get("by") else None,
            "edited": bool(f.get("edited")),           # 这是被面板改掉的旧文字
            "edited_ts": int(_f(f.get("edited_ts"))),  # 这一条是面板改出来的（什么时候）
            "recalled": f.get("why") == RECALL_WHY,
            "can_edit": st == "active",
        }
        row.update(self._who_item(f.get("uid"), full))
        if full:
            row.update(raw_name=f.get("who", ""), raw_text=f.get("text", ""), raw_where=str(f.get("scope") or ""),
                       raw_impostor=f.get("impostor", ""), raw_about=str(f.get("about") or ""))
        return row

    @staticmethod
    def _status_hit(f, status, cv, now):
        """这条算不算这个状态（LIST_STATUS）"""
        st = f.get("status", "active")
        if status == "all":
            return True
        if status == "old":
            return st != "active"
        if status in ("superseded", "forgotten", "faded"):
            return st == status
        if st != "active":
            return False
        if status in ("pinned", "clear", "fuzzy", "faint"):
            return cv.state(f, now) == status
        if status == "marked":
            return bool(_f(f.get("disputed")) or f.get("avoid"))
        if status == "about":
            return bool(recall.said_by(f))
        return True

    @staticmethod
    def _ids_of(f):
        """这条牵涉到的号：说话人、说的是谁、群号、私聊对方（面板搜完整号码用）"""
        sc = f.get("scope")
        p = fk.parse_umo(sc)
        return {x for x in (fk.norm_id(f.get("uid")), fk.norm_id(f.get("about")), fk.norm_id(p.get("group_id")),
                            fk.norm_id(private_peer(sc))) if x}

    def _matcher(self, q, pat):
        """面板搜索框 → 判断函数（条 → 对不对得上）/ None（没填）。认：#编号；完整号码（5 位以上：说话人、说的是谁、群号、私聊对方 ——
        在服务端比，返回里只有打码的）；人#编码；群#编码；别的当关键词（正文、名字的原样和打码的样子、key 都比；1~4 位的数字也比编号）"""
        s = re.sub(r"\s+", " ", str(q or "")).strip()[:60]
        if not s:
            return None
        m = re.fullmatch(r"[#＃]\s*(\d{1,9})", s)
        if m:
            sid = int(m.group(1))
            return lambda f: f.get("sid") == sid
        if re.fullmatch(r"\d{5,12}", s):
            return lambda f: s in self._ids_of(f)
        m = _PERSON_CODE.match(s)
        if m:
            code = m.group(1).lower()
            return lambda f: any(self.masker.code("u", u) == code
                                 for u in (fk.norm_id(f.get("uid")), fk.norm_id(f.get("about")), fk.norm_id(private_peer(f.get("scope")))) if u)
        m = _GROUP_CODE.match(s)
        if m:
            code = m.group(1).lower()

            def in_group(f):
                gid = fk.norm_id(fk.parse_umo(f.get("scope")).get("group_id"))
                return bool(gid) and self.masker.code("g", gid) == code

            return in_group
        low = s.lower()

        def hit(f):
            if s.isdigit() and str(f.get("sid")) == s:
                return True
            hay = " ".join((str(f.get("text") or ""), str(f.get("who") or ""), self._mask_text(f.get("text") or "", pat),
                            self._mask_who(f.get("who")), str(f.get("key") or ""))).lower()
            return low in hay

        return hit

    def list_page(self, status="active", q="", page=1, full=False, per=PANEL_PAGE):
        """面板「记忆」页（list 接口，统一做法四.2）：在服务端按状态、关键词过滤，每页 50 条（新记的在前）→
        {rows, page, pages, total, per_page, status, status_name, q}。q 原样不回（填了完整号码也只回「[号]」）；
        行默认打码，full=True 才在同一条里带 raw_*（并记一条不带号码的日志，5 分钟一条）。参数不对 → ValueError（一句人话）"""
        if self.p._closed:
            return {"closed": True}
        st = str(status or "active").strip() or "active"
        if st not in LIST_STATUS:
            raise ValueError(f"不认识的状态「{fk.clip(st, 12)}」（能用：{'、'.join(LIST_STATUS)}）")
        try:
            pg = int(str(1 if page in (None, "") else page).strip())
        except (TypeError, ValueError):
            raise ValueError("页码要是 1 以上的整数") from None
        if pg < 1:
            raise ValueError("页码要是 1 以上的整数")
        if full:
            self._note_full()
        return self._page(st, q, pg, full, time.time(), self.curve(), self._name_pat(), max(1, int(per or PANEL_PAGE)))

    def _page(self, status, q, page, full, now, cv, pat, per=PANEL_PAGE):
        hit = self._matcher(q, pat)
        pool = [f for f in self.store.facts if self._status_hit(f, status, cv, now) and (hit is None or hit(f))]
        pool.sort(key=lambda f: -float(f.get("ts") or 0))
        total = len(pool)
        pages = max(1, math.ceil(total / per))
        pg = min(max(1, int(page)), pages)
        by_id = {x.get("id"): x for x in self.store.facts}
        rows = [self._fact_row(f, cv, now, pat, full, by_id) for f in pool[(pg - 1) * per: pg * per]]
        qs = str(q or "").strip()
        return {"rows": rows, "page": pg, "pages": pages, "total": total, "per_page": per, "status": status,
                "status_name": LIST_STATUS.get(status, status), "q": self._mask_text(fk.clip(qs, 60), pat) if qs else ""}

    def sample_rows(self, now=None, full=False, pat=None):
        """面板「拦下的」（memhyg-12③）：最近 7 天、最多 50 条，新的在前 → [{t, why, why_name, text, where}]。
        text 存的时候就打过码（这里按现在的名单再打一道）；原文不存，full=True 也只多一个 raw_where。只读：没有写回的按钮"""
        pat = pat if pat is not None else self._name_pat()
        out = []
        for s in self.store.samples(now):
            why = str(s.get("why") or "")
            row = {"t": int(_f(s.get("t"))), "why": why, "why_name": BLOCK_NAME.get(why, why),
                   "text": fk.clip(self._mask_text(s.get("text") or "", pat), SAMPLE_CHARS), "where": self._where_panel(s.get("scope"))}
            if full:
                row["raw_where"] = str(s.get("scope") or "")
            out.append(row)
        return out

    def pending_rows(self, now=None, full=False):
        """面板「攒着还没整理的」：每个会话一行（会话打码）→ [{where, rounds, lines, busy, text}]，攒得多的在前（最多 30 个）。
        text 跟 /记忆 我的 为空时说的是同一句（progress_text，只有数和系统的话，没有原话）"""
        now = time.time() if now is None else float(now)
        rows = []
        for sc, v in list(self.pending.items()):
            if not v.get("lines"):
                continue
            row = {"where": self._where_panel(sc), "rounds": self._rounds(v), "lines": len(v["lines"]), "busy": sc in self.busy,
                   "ref": self.masker.key("s", sc), "held": bool(self.held(sc, now))}
            try:
                row["text"] = self.progress_text(sc, "", now, mine=False)
            except Exception:  # noqa: BLE001
                row["text"] = ""
            if full:
                row["raw_where"] = str(sc)
            rows.append(row)
        rows.sort(key=lambda r: -r["rounds"])
        return rows[:PENDING_SHOWN]

    def pending_scope(self, ref):
        """面板「还没整理的聊天」那一行的 ref → 会话（umo）/ None（整理过了、清掉了）。ref 是 masker.key("s", 会话)，重启也认得"""
        for sc in list(self.pending):
            if self.masker.key("s", sc) == ref:
                return sc
        return None

    def pending_size(self, scope):
        """（还没整理的有几句, 几轮）"""
        p = self.pending.get(scope) or {}
        return len(p.get("lines") or ()), (self._rounds(p) if p else 0)

    def drop_pending(self, scope, now=None):
        """「这段别记」（面板，确认码在 web_mod 里核过了）：这个会话还没整理的那几句扔掉，不拿去整理（pending.json 马上写掉）→ {"ok", "msg"}。
        正在整理（调着模型）的不扔：那一批已经交给模型了"""
        now = time.time() if now is None else float(now)
        if self.store.closed:
            return {"ok": False, "msg": CLOSED["message"]}
        if scope in self.busy:
            return {"ok": False, "msg": "这一段正在整理（调着模型），扔不了：等它整理完再看"}
        p = self.pending.get(scope)
        if not p or not p.get("lines"):
            return {"ok": False, "msg": "这一段已经没了（整理过了，或者被清掉了）：刷新一下"}
        n = len(p["lines"])
        for ln in p["lines"]:
            ln.pop("_ev", None)   # 暂记行的事件引用放掉
        self.pending.pop(scope, None)
        self._touch(scope)
        self._flush_pending_now()
        where = self._where_panel(scope)
        text = f"面板里扔掉了 {where} 还没整理的 {fk.fmt_count(n)} 句（这段别记）"
        self.store.event(text, now)
        _say("info", f"{TAG} {text}")
        self.p.save(force=True)
        return {"ok": True, "msg": f"扔掉了 {where} 还没整理的 {fk.fmt_count(n)} 句：不会拿去整理、不会记下来。"}

    def raw_of(self, fid):
        """面板「改字」要的那一条原文（不用开整页的「显示完整号码」，体验调研 1201）→ {"ok", "id", "sid", "text"} / {"ok": False, "msg"}。
        只给在用的那一条；记一行日志（只有编号，不写原文）"""
        if not isinstance(fid, str) or not _ID_OK.match(fid):
            return {"ok": False, "msg": "参数不对：id 要是这一条的编号（面板列表里给的）"}
        f = self.store.find(fid)
        if not f:
            return {"ok": False, "msg": "没找到这一条（可能刚被删了）"}
        if f.get("status", "active") != "active":
            return {"ok": False, "msg": "只能改在用的：已改 / 忘掉的先「找回」再改"}
        _say("info", f"{TAG} 面板取了一条记忆的原文来改字（#{f.get('sid')}）")
        return {"ok": True, "id": fid, "sid": f.get("sid"), "text": str(f.get("text") or "")}

    @staticmethod
    def cards(today, sp):
        """面板「今天」那几张卡片的数：提炼几次 / 上限、token、拦下了几条（前三个原因）、扔掉了几句（攒满扔掉的 + 两次没按格式回放弃的）"""
        b = {k: int(_f(v)) for k, v in (today.get("blocked") or {}).items() if _f(v)}
        sh = {k: int(_f(v)) for k, v in (today.get("shadow") or {}).items() if _f(v)}
        tk = sp.get("tokens") or {}
        dl, gv = int(_f(today.get("dropped_lines"))), int(_f(today.get("parse_gaveup")))
        return {
            "calls": int(_f(sp.get("calls"))), "cap": int(_f(sp.get("daily_max"))), "left": int(_f(sp.get("left"))),
            "hour_used": int(_f(sp.get("hour_used"))), "hourly_max": int(_f(sp.get("hourly_max"))),
            "tokens": int(_f(tk.get("in")) + _f(tk.get("hit")) + _f(tk.get("out"))), "tok_in": int(_f(tk.get("in"))),
            "tok_hit": int(_f(tk.get("hit"))), "tok_out": int(_f(tk.get("out"))), "est": bool(sp.get("est")),
            "cost_usd": _f(sp.get("cost_usd")), "model": str(sp.get("model") or ""), "chat_model": bool(sp.get("chat_model")),
            "blocked": sum(b.values()),
            "blocked_top": [{"why": k, "name": BLOCK_NAME.get(k, k), "n": v} for k, v in sorted(b.items(), key=lambda kv: -kv[1])[:3]],
            "shadow": sum(sh.values()), "dropped": dl + gv, "dropped_lines": dl, "parse_gaveup": gv,
        }

    def snapshot(self, limit=PANEL_PAGE, full=False):
        """面板总览（state 接口；面板 15 秒轮询一次：只做便宜的）。默认打码：号码写「人#xxxx」「群#xxxx」（带 ref，按钮和 reveal 用），
        名字只留第一个字，正文里的已知名字也打码；full=True（面板「显示完整号码」开着，请求带 full=1）才在同一条里带
        raw_uid / raw_name / raw_text / raw_where，并记一条不带号码的日志。facts：记忆第一页（在用的、新记的在前、limit 条；
        e2e H 靠它）；别的页、别的状态、搜索走 list_page"""
        if self.p._closed:
            return {"closed": True}
        if full:
            self._note_full()
        self._pend_open()   # 「攒着的」那一栏：重启前攒的也算（只在单独用时打开）
        now, cv = time.time(), self.curve()
        pat = self._name_pat()
        counts = {"pinned": 0, "clear": 0, "fuzzy": 0, "faint": 0}
        act = self.store.active()
        for f in act:
            s = cv.state(f, now)
            counts[s] = counts.get(s, 0) + 1
        first = self._page("active", "", 1, full, now, cv, pat, max(1, int(limit or PANEL_PAGE)))
        st = self.store.data
        pending = {}
        for k, v in self.pending.items():
            if v.get("lines"):
                w = self._where_panel(k)
                pending[w] = pending.get(w, 0) + self._rounds(v)
        taboos = []
        for t in sorted(st["taboos"], key=lambda t: -float(t.get("ts") or 0)):
            row = {"sid": t.get("sid"), "who": self._mask_who(t.get("who")), "kind": t.get("kind"),
                   "what": fk.clip(self._mask_text(t.get("what") or "", pat), 60), "where": self._where_panel(t.get("scope")),
                   "t": int(t.get("ts") or 0)}
            row.update(self._who_item(t.get("uid"), full))
            if full:
                row.update(raw_name=t.get("who", ""), raw_what=t.get("what", ""), raw_where=str(t.get("scope") or ""))
            taboos.append(row)
        events = []
        for e in list(st["events"])[-40:][::-1]:
            ev = dict(e)
            ev.pop("refs", None)   # 只给「真删时拿掉摘录」用的内部字段，面板不要
            # 新记的事件写的时候就打过码；升级前记的可能带原号码、原名：给人看之前再过一道
            ev["text"] = str(e.get("text") or "") if full else self._mask_text(e.get("text") or "", pat)
            events.append(ev)
        today = dict(self.store.today(now))
        sp = self.spend_info(now)
        return {
            "counts": dict(counts, active=len(act), total=len(st["facts"]), taboos=len(st["taboos"]),
                           people=len({f.get("uid") for f in act if f.get("uid")})),
            "today": today,
            "totals": dict(st.get("totals") or {}),
            "block_names": dict(BLOCK_NAME),   # 拦下的原因的中文名（跟日志、事件一样）；shadow_keys 是只计数不拦的
            "shadow_keys": list(SHADOW),
            "daily_max": num(self.sub("extract").get("daily_max"), 20, 0, 10000),
            "pending": pending,
            "pending_rows": self.pending_rows(now, full),
            "facts": first["rows"],
            "facts_page": {k: first[k] for k in ("page", "pages", "total", "per_page", "status")},
            "list_status": dict(LIST_STATUS),
            "taboos": taboos[:TABOO_SHOWN],
            "taboos_total": len(taboos),
            "events": events,
            "half_lives": cv.hl,
            "hold_future": cv.hold_future,
            "tz": self.tz_info(now),
            "spend": sp,
            "cards": self.cards(today, sp),
            "store": self.store_info(),
            "last_inject": self.last_injects(),   # 第 8 批（memhyg-12①）：每个会话最近一次注入的那段（打码过）
            "samples": self.sample_rows(now, full, pat),   # 第 9 批（memhyg-12③）：最近拦下的（打码过，只读）
            "masked": not full,
        }

    def store_info(self):
        """两份存档的状况（面板、体检用）：出过什么事（坏过 / 读不了）、只读没有、最近几份备份（日子写成「2026-11-26」）"""
        js = self._pjs
        return {
            "health": self.store.health(),
            "readonly": bool(self.store.readonly),
            "backups": [{"label": b.get("label"), "t": b.get("t"), "size": b.get("size")} for b in self.store.backups()],
            "pending_health": js.health() if js is not None else "",
            "pending_open": js is not None,
        }

    @staticmethod
    def _bad_params(op, body):
        """action 的参数校验（统一做法四.6）→ "" = 没问题；不然是一句人话（什么都不改）"""
        if op in ("pin", "unpin", "forget", "restore", "edit"):
            fid = body.get("id")
            if not isinstance(fid, str) or not _ID_OK.match(fid):
                return "参数不对：id 要是这一条的编号（面板列表里给的）"
        if op == "del_taboo":
            sid = body.get("sid")
            if isinstance(sid, bool) or not isinstance(sid, (int, str)) or not _SID_OK.match(str(sid).strip()):
                return "参数不对：sid 要是禁忌的编号（数字）"
        if op == "edit":
            t = body.get("text")
            if not isinstance(t, str) or not t.strip():
                return "参数不对：text 要是新的文字（不能是空的）"
            if len(t) > EDIT_MAX:
                return f"新文字太长了（最多 {EDIT_MAX} 个字）"
        if body.get("full") is not None and not isinstance(body.get("full"), (bool, int, str)):
            return "参数不对：full 只能是 0 / 1"
        return ""

    def web_action(self, body):
        """面板的写操作（action 接口）：op 白名单 MEM_OPS，参数不对 → 一句人话、什么都不改；停了的实例什么都不做（不改数据、不存文件）。
        → {"status": "ok", "data": 面板数据（含 facts：e2e H 靠它）, "note"?} / {"status": "error", "message"}；
        note 同时放进 data（桥只把 data 交给页面）。面板不改任何配置：改配置会热重载插件，还可能跟配置页互相覆盖"""
        if self.p._closed:
            return dict(CLOSED)
        if not isinstance(body, dict):
            return _err("参数不对：要是一个 JSON 对象（{op, …}）")
        op = body.get("op")
        if not isinstance(op, str) or op not in MEM_OPS:
            return _err("不认识的操作")
        if op == "reveal":   # 面板「显示完整号码」：前端给 ref，这里取回原号（不写日志、不落盘）
            r = fk.panel_reveal(self.masker, body)
            if not r.get("ok"):
                return _err(r.get("why") or "没认出要显示的号码")
            if r.get("ids"):
                _say("info", f"{TAG} 面板显示了 {fk.fmt_count(len(r['ids']))} 个完整号码")
            return {"status": "ok", "data": r}
        bad = self._bad_params(op, body)
        if bad:
            return _err(bad)
        if self.store.readonly:   # 存档读不了：改了也存不下去
            return _err("存档现在读不了（多半被杀毒 / 同步盘占着），这次没改；过一会儿再试")
        fid = str(body.get("id") or "")
        now, cv = time.time(), self.curve()
        t = old = g = None
        if op in ("pin", "unpin"):
            ok = self.store.pin(fid, op == "pin", cv, now)
        elif op == "forget":
            ok = self.store.forget(fid, now)
        elif op == "restore":
            ok = self.store.restore(fid, cv, now)
        elif op == "del_taboo":
            kind, t = self.store.find_sid(body.get("sid"))
            ok = kind == "taboo" and self.store.drop_taboo_sid(t.get("sid"))
        else:   # edit（memhyg-13②）
            res = self._panel_edit(fid, body.get("text"), now)
            if isinstance(res, str):
                return _err(res)
            old, g = res
            ok = True
        if not ok:
            return _err("没找到这一条（或者已经是这个状态了）")
        note = ""
        if op == "del_taboo":   # 按编号查出来的那条写进记录（以前前端没传内容，后半截是空的：memhyg-13⑤）
            desc = f"#{t.get('sid')} {self._mask_who(t.get('who')) or '他'} {self._taboo_words(t)}"
        elif op == "edit":
            desc = (f"#{old.get('sid')} → #{g.get('sid')}：" + fk.clip(self._mask_text(g.get("text", ""), extra=(g.get("who"),)), 30)
                    + "（旧文字留着标「已改」，能找回）")
            note = f"改好了：#{g.get('sid')} 取代了 #{old.get('sid')}（旧文字留着标「已改」，点「找回」能换回来）"
        else:
            f = self.store.find(fid)
            desc = (f"#{f.get('sid')} " + fk.clip(self._mask_text(f.get("text", "")), 30)) if f else ""
            sw = self.store.last_swapped if op == "restore" else None
            if sw:   # 找回了一条「已改」的旧说法：取代它的那条换成了「已改」（memhyg-13④，两条矛盾的说法不同时在用）
                note = f"取代它的 #{sw.get('sid')} 换成了「已改」（不同时用两种说法）"
                desc += f"；{note}：{fk.clip(self._mask_text(sw.get('text', '')), 30)}"
        self.store.event(f"面板里{OP_NAME[op]}：{desc}")
        self.p.save(force=True)
        if op == "del_taboo":   # 删禁忌是真删：备份、坏档里的这一条也删
            self._drop_injects([t.get("scope")])
            self._scrub(scrub_items(t.get("uid"), taboo=t))
        full = truthy(body.get("full"), False)
        data = self.p.snapshot(full=True) if full else self.p.snapshot()
        out = {"status": "ok", "data": data}
        if note:
            out["note"] = note
            if isinstance(data, dict):
                data["note"] = note
        return out

    def _masked_leftover(self, orig, new):
        """新文字里带着只有打码以后才有的片段、原文里又没有 → 那个片段（「阿*」「[号]」）/ ""：
        多半是在面板打过码的那份上改的（面板默认把已知名字换成「首字*」、5 位以上的数字换成「[号]」）"""
        orig, new = str(orig or ""), str(new or "")
        if "[号]" in new and "[号]" not in orig:
            return "[号]"
        pat = self._name_pat()
        if pat is None:
            return ""
        for m in pat.finditer(orig):
            tok = fk.mask_name(m.group(0))
            if tok and tok != "?" and tok in new and tok not in orig:
                return tok
        return ""

    def _panel_edit(self, fid, raw, now):
        """面板改字（memhyg-13②）→（旧条, 新条）/ 一句人话（没改）。
        新文字照提炼的规矩洗一遍（extract.clean_text：去密钥证件号、洗号码、「明天」按现在换成日子、像指令 / 推断 / 转述 / 玩笑的拦下；
        没有出处原话可对 —— 原话不存 —— 所以本人自述的那种判断改了也会被拦，宁可改不了也不让面板绕过卫生规则）；
        被拦 → 回原因、不改；跟原来一样 → 不改。日子按 extract.edit_date 重新算。旧文字留着标「已改」（store.edit）"""
        f = self.store.find(fid)
        if not f:
            return "没找到这一条（可能刚被删了）"
        if f.get("status", "active") != "active":
            return "只能改在用的：已改 / 忘掉的先「找回」再改"
        tok = self._masked_leftover(f.get("text"), raw)
        if tok:   # 拿面板上打过码的字改的（没开「显示完整号码」时列表里是「阿* 下周四去杭州」）：不收，免得名字永久变成「阿*」
            return MASKED_EDIT.format(tok=tok)
        uid = str(f.get("uid") or "")
        who = str(f.get("who") or "")
        known = {uid: who} if uid and who not in text.NOT_NAMES else {}
        names = sorted(self._known_names() | ({who} if who and who not in text.NOT_NAMES else set()))
        tz = self.tz(now)
        rep = {"blocked": {}, "qq": 0, "dates": 0, "secret": 0}
        got = extract.clean_text(raw, known, now, tz, rep, names=names)
        if not got:
            why = next((k for k, v in rep["blocked"].items() if v), "")
            if why == "empty":
                return "新文字太短了（洗掉号码、密钥以后不到 3 个字），没改"
            return f"新文字被卫生规则拦下了（{BLOCK_NAME.get(why, why) or '不像一条事实'}），没改"
        t, iso, approx = got
        if t == str(f.get("text") or ""):
            return "跟原来一样，没改"
        d = extract.edit_date(f, t, iso, approx, now, tz)
        date, ap = (None, False) if d is None else (("", False) if d == "" else d)
        g = self.store.edit(f["id"], t, now, new_id=extract.new_id(f.get("scope"), uid, t, now), date=date, approx=ap)
        if g is None:
            return "没改成（这一条刚变了），刷新一下再试"
        return f, g
