"""记忆引擎的项目记忆生成器。

每个工作区只维护一份可重写的项目模型（底图）``notes/rollup-current.md``，完整正文直接进入
会话上下文，不再生成独立摘要。输入是上一版底图、游标之后的流水（``Host.events``）、任务账本
当前状态（``Host.tasks``）和任务备忘；不再读 journal.md、认知候选池和 SOT。

流水按游标分批读入：每批最多 ``event_input.BATCH`` 行，一批生成并通过校验后游标才前移。
正文面向人阅读与后续会话消费，采用自然段落和分组列表；程序总表所需的计数与首要风险放在
frontmatter，不再靠解析正文表格或内联流水编号。

env(MEMORY_ENGINE_* 优先，CAROLINE_* 兼容)：
  PROJECT_MEMORY=off 关闭。
  CMD 指定无头模型命令（从 stdin 读 prompt）；设置后只用这一条通道。
  PI_MODELS 逗号分隔的 Pi 模型列表（如 openrouter/qwen/qwen3.8-27b,deepseek/deepseek-flash），
  按顺序尝试；也可写在 <状态目录>/project-memory/channel.json 的 pi_models。
  两者都未设置时跟随助理当前的引擎与模型（由宿主注入 text_target、text_generate）；
  宿主未注入时使用本机 Claude Code（claude -p）。
  channel.json 的 target 是用户在设置里的选择：follow 或“引擎:模型”，优先于 pi_models。
  PI_THINKING 指定 Pi 的思考强度；也可写在 channel.json 的 thinking。未设置时用 Pi 自己的默认值。

Pi 通道只加载 Caroline 审核过的 Provider 扩展。正文超长或待办被并条时把上一稿退回重写，合计最多三次。
Pi 通道把材料内联进提示并禁用全部工具，模型读不到 sealed 或其他文件。主模型失败后改用下一个
模型时，失败原因写入 fallbacks.jsonl，并附在本轮调度报告里；全部失败才算本轮失败。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time

import cli_path

from .frontmatter import dump_note, parse_note, read_note, write_note

from . import claims, event_input, layout


MAX_WS = 2
TIMEOUT = 900
SPAWN_RETRY = 2
FAIL_STOP = 3
ENGINE_RETRY_S = 6 * 3600   # 某个助理的引擎连续失败后，隔这么久再自动试一次
MIN_GAP_S = 5 * 60
SLEEP_SLACK = 60
ERR_KEEP = 500
MEMO_LIMIT = 4000
INLINE_FILE_LIMIT = 60_000
INLINE_TOTAL_LIMIT = 240_000
PI_TIMEOUT = 600
PI_THINKING = ("off", "minimal", "low", "medium", "high", "xhigh")
CHANNEL_FILE = "channel.json"
FALLBACK_LOG = "fallbacks.jsonl"
PI_SYSTEM = ("你是 Caroline 记忆引擎的文本生成器。只按用户消息里的输出契约输出一份完整的 Markdown 文件，"
             "不调用工具，不输出其他内容。")
PI_SYSTEM_EN = ("You are the text generator of the Caroline memory engine. Output one complete Markdown "
                "file exactly as the output contract in the user message requires; do not call "
                "tools and do not output anything else.")
PI_SHORTEN_SYSTEM = "你是中文编辑，只按要求改写给出的文字，不调用工具。"
PI_SHORTEN_SYSTEM_EN = "You are an editor. Only revise the given text as asked; do not call tools."
MODEL_FILE = "rollup-current.md"
RECOVERABLE_OUTPUT_REASONS = {"invalid-output"}
ROLE = "rollup"
# 四节通用项目记忆的硬上限；提示里引导常规项目保持在 1,500–3,500 字，避免被逼成电报体。
BODY_CHAR_LIMIT = 8000
# 超长或结构不合格的稿子退回重写的目标与总次数；仍不合格时保留上一版，不机械截断。
SHORTEN_GOAL = 6000      # 模型通常压不到目标，留出余量
SHORTEN_ROUNDS = 3
TOP_RISK_CHARS = 80
HEADINGS = ("项目概况", "待你处理", "当前进展与风险", "已定方案与长期约束")
EN_HEADINGS = ("Project context", "Needs your input", "Progress and risks", "Decisions and constraints")
LEGACY_HEADINGS = EN_HEADINGS
# 上一代六节表格结构；仍可识别并在迁移到四节新格式时保留其中的约束基线。
V1_HEADINGS = ("项目概况", "等你决定", "等你操作", "各事项的进展与下一步", "风险与问题", "已定方案与长期约束")
V1_EN_HEADINGS = (
    "Project context", "Awaiting your decision", "Awaiting your action", "Progress and next steps",
    "Risks and issues", "Decisions and constraints",
)
# 切换到流水之前的四节旧结构；只用于识别旧底图并在首次切换时保留其中的约束基线。
OLD_HEADINGS = ("项目概况", "已定方案", "长期约束", "待确认问题")
OLD_EN_HEADINGS = ("Project context", "Decisions & rejections", "Constraints & principles", "Open questions")
HEADING_ALIASES = {
    **dict(zip(OLD_EN_HEADINGS, OLD_HEADINGS)),
    **dict(zip(V1_EN_HEADINGS, V1_HEADINGS)),
    **dict(zip(EN_HEADINGS, HEADINGS)),
}
STATUSES = ("正常", "需关注", "受阻")
STATUS_ALIASES = {"ok": "正常", "normal": "正常", "attention": "需关注", "needs attention": "需关注",
                  "blocked": "受阻"}
# 一次重建内连续分批的上限；超出的积压留给下一轮调度，底图的“是否追平”如实记为否。
MAX_BATCHES = 10
ADOPTED_KEEP = 2000
STYLE_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..", "prompts/style.md"))
STYLE_FILE_EN = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..", "prompts/style.en.md"))
# prompts/style.en.md 的首行；提示是否为英文由文风正文判定，一次生成内不会混用两种语言。
EN_STYLE_MARKER = "# Writing Requirements"
FORMAT_VERSION = "project-memory-v2"


def _interface_english():
    """项目模型由整个工作区共用，跟随界面语言，不跟随某一个会话。"""
    try:
        import prompt_locale
        return prompt_locale.default_locale() == "en"
    except Exception:
        return False


def _is_english(style):
    return str(style or "").lstrip().startswith(EN_STYLE_MARKER)


def _style_text(english=None):
    # Host.repo_root 是工作流数据根，不是程序安装根；无工具通道必须收到正文而非路径。
    # 文风正文进入输入指纹，所以切换界面语言后下一轮会按新语言重写项目模型。
    if english is None:
        english = _interface_english()
    path = STYLE_FILE_EN if english and os.path.isfile(STYLE_FILE_EN) else STYLE_FILE
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        raise ValueError("prompts/style.md 为空，不能生成项目记忆")
    return text


_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)\s]*\)")


def env_get(name, default=""):
    return os.environ.get("MEMORY_ENGINE_" + name,
                          os.environ.get("CAROLINE_" + name, default))


def enabled():
    value = env_get("PROJECT_MEMORY")
    return value.lower() not in ("off", "0", "false")


def _state_dir(mem_root):
    path = layout.state_dir(mem_root, "project-memory")
    os.makedirs(path, exist_ok=True)
    return path


def state_path(mem_root):
    return os.path.join(_state_dir(mem_root), "engine-state.json")


def load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def save_state(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def model_id(ws):
    return "project-memory-" + re.sub(r"[^\w-]+", "-", ws).strip("-")


def model_path(mem_root, ws):
    return os.path.join(layout.workspace_layout(mem_root, ws)["notes"], MODEL_FILE)


def _staging_path(mem_root, ws):
    safe = re.sub(r"[^\w-]+", "-", ws).strip("-") or "workspace"
    return os.path.join(_state_dir(mem_root), "staging", safe + ".md")


def _workspace_names(mem_root):
    out = []
    try:
        names = os.listdir(mem_root)
    except OSError:
        return out
    for ws in names:
        if ws.startswith(".") or ws in ("_sealed", "graph"):
            continue
        if ws == "_desktop" or re.fullmatch(r"[\w:-]+", ws):
            if os.path.isdir(os.path.join(mem_root, ws)):
                out.append(ws)
    return sorted(out)


def _coverage_snapshot(mem_root):
    """给生成器一个机械可核对的迁移快照，避免从旧正文猜覆盖范围。"""
    done, pending = [], []
    for ws in _workspace_names(mem_root):
        (done if os.path.isfile(model_path(mem_root, ws)) else pending).append(ws)
    return done, pending


def _events_of(host, ws):
    """本工作流的全部流水行；读取失败按输入错误处理，不当作“没有新流水”。"""
    getter = getattr(host, "events", None)
    if not callable(getter):
        return []
    try:
        return event_input.usable(getter(ws), ws)
    except Exception as exc:
        raise ValueError(f"{ws} 的流水读取失败：{exc}") from exc


def _tasks_of(host, ws):
    getter = getattr(host, "tasks", None)
    if not callable(getter):
        return []
    try:
        return [dict(t) for t in getter(ws) or () if isinstance(t, dict)]
    except Exception as exc:
        raise ValueError(f"{ws} 的任务账本读取失败：{exc}") from exc


def _previous(mem_root, ws):
    """上一版底图的结构，以及其中用于防清空校验的约束基线。

    ``current`` 为真表示已是现行四节结构；``legacy`` 为真表示仍是旧六节或旧四节结构，
    下一次重建会自动切换到新结构并保留仍有效的约束含义。
    """
    out = {"exists": False, "current": False, "legacy": False, "items": [], "frontmatter": {}}
    try:
        fm, body = read_note(model_path(mem_root, ws))
    except Exception:
        return out
    out.update(exists=True, frontmatter=dict(fm or {}), body=body)
    parts = _sections(body)
    names = tuple(name for name, _text in parts)
    if names == HEADINGS:
        out.update(current=True, items=event_input.constraint_items(parts[-1][1]))
    elif names == V1_HEADINGS:
        out.update(legacy=True, items=event_input.constraint_items(parts[-1][1]))
    elif names == OLD_HEADINGS:
        out.update(legacy=True, items=event_input.legacy_items(parts[1][1], parts[2][1]))
    return out


def source_fingerprint(mem_root, ws, memos=(), memory_candidates=(), style_contract=None):
    """流水之外的输入指纹：格式版本、表达规范和任务备忘。流水的新旧由游标判断，不进指纹。"""
    version, style = style_contract if style_contract is not None else (FORMAT_VERSION, _style_text())
    h = hashlib.sha256()
    h.update(version.encode())
    h.update(style.encode())
    for memo in sorted(memos or (), key=lambda x: str(x.get("nid") or "")):
        h.update(str(memo.get("nid") or "").encode())
        h.update(str(memo.get("hash") or memo.get("content") or "").encode())
    return h.hexdigest()[:24]


def _memo_candidates(host):
    if not getattr(host, "memos", None):
        return {}
    try:
        return host.memos() or {}
    except Exception:
        return {}


def _state_map(state, key):
    value = state.get(key)
    return value if isinstance(value, dict) else {}


def candidates(host, state=None, force=False, workspaces=None):
    """返回 ``[(ws, item)]``。item 带本批流水、任务账本状态和上一版底图的约束。

    需要重建的条件：强制、没有现行结构的底图、游标之后有未读入的流水，或流水之外的输入
    （格式版本、表达规范、任务备忘）有变化。
    """
    state = state or load_state(state_path(host.mem_root))
    memos = _memo_candidates(host)
    wanted = list(workspaces) if workspaces is not None else _workspace_names(host.mem_root)
    done = _state_map(state, "fingerprints")
    cursors, recents = _state_map(state, "event_cursors"), _state_map(state, "event_recent")
    out = []
    for ws in wanted:
        ms = memos.get(ws) or []
        cursor = str(cursors.get(ws) or "")
        all_rows = _events_of(host, ws)
        waiting = event_input.pending(all_rows, cursor, recents.get(ws) or ())
        previous = _previous(host.mem_root, ws)
        material = source_fingerprint(host.mem_root, ws, ms)
        if not (force or not previous["current"] or waiting or done.get(ws) != material):
            continue
        batch = waiting[:event_input.BATCH]
        # 失败预算绑定本次输入：材料或本批流水变了，就允许重新尝试。
        mark = batch[-1]["id"] if batch else cursor
        tasks = _tasks_of(host, ws)
        out.append((ws, {
            "ws": ws, "mem_root": host.mem_root,
            "claims": _claims_snapshot(host.mem_root, ws, previous, all_rows, tasks),
            "fingerprint": hashlib.sha256(f"{material}\0{mark}".encode()).hexdigest()[:24],
            "memos": ms, "staging": _staging_path(host.mem_root, ws),
            "batch": batch, "backlog": len(waiting) - len(batch), "cursor": cursor,
            "event_lookup": event_input.build_lookup(all_rows, batch),
            "tasks": tasks, "previous": previous}))
    return out


def _claims_snapshot(mem_root, ws, previous, rows, tasks):
    """本次改写开始时的事项及其状态；事项功能关闭时返回 None。

    登记表读不到按输入错误处理：宁可这一轮不生成，也不在看不到旧事项的情况下发布新正文。
    """
    if not claims.enabled():
        return None
    body = previous.get("body") or "" if previous.get("current") else ""
    ver = (previous.get("frontmatter") or {}).get("claims_ver")
    try:
        if body:
            claims.seed(mem_root, ws, body)
        table, located = claims.load(mem_root, ws, body, ver, rows=rows, tasks=tasks)
        return {"table": table, "located": located, "body": body,
                "ver": claims.next_ver(claims.read_ops(mem_root, ws)),
                "base": ver if isinstance(ver, int) and not isinstance(ver, bool) else None}
    except Exception as exc:
        raise ValueError(f"{ws} 的事项登记表读取失败：{exc}") from exc


def seed_claims(mem_root, workspaces=None):
    """给还没有事项登记表的现行底图登记一次。返回新登记的工作区数量；任何失败都跳过该工作区。"""
    if not claims.enabled():
        return 0
    count = 0
    for ws in (workspaces if workspaces is not None else _workspace_names(mem_root)):
        try:
            previous = _previous(mem_root, ws)
            if previous["current"] and claims.seed(mem_root, ws, previous.get("body") or ""):
                count += 1
        except Exception:
            continue
    return count


def _claim_lines(item, en=False):
    """给模型看的事项状态：已有办结依据的，以及不在正文里但仍未结的。"""
    snap = item.get("claims") or {}
    table = snap.get("table") or {}
    tracked = [c for c in table.values() if c["kind"] in (claims.TODO, claims.CONSTRAINT)]
    closed = [c for c in tracked if c["state"] == "closed" and c["in_body"]]
    loose = [c for c in tracked if c["state"] in ("open", "doubt") and not c["in_body"]]
    lines = []
    if closed:
        lines.append("- Items that now have settling evidence; remove them from the body:" if en
                     else "- 已有办结依据的事项，应从正文移除：")
        lines += ["  - <!--m:%s--> %s (%s)" % (c["id"], claims.title(c["text"]), claims.basis_text(c["basis"], en))
                  if en else "  - <!--m:%s--> %s（%s）" % (c["id"], claims.title(c["text"]),
                                                         claims.basis_text(c["basis"], en)) for c in closed]
    if loose:
        lines.append("- Open items an earlier rewrite removed without evidence. Put back those that still "
                     "matter, keeping the anchor; the rest stay listed outside the body:" if en
                     else "- 之前的整理移出了正文、但没有办结依据的未结事项。仍然重要的请带着锚点放回正文，"
                          "其余会继续列在正文之外：")
        lines += ["  - %s <!--m:%s-->" % (c["text"], c["id"]) for c in loose]
    return lines


def _ws_context(host, ws):
    if not getattr(host, "workspace_context", None):
        return {}
    try:
        return host.workspace_context(ws) or {}
    except Exception:
        return {}


def _input_lines(item, en=False):
    """备忘、本批流水和任务账本：两种通道共用的内联输入。"""
    lines = []
    memos = item.get("memos") or []
    if memos:
        lines.append("- Task memos for this round (high-priority input):" if en
                     else "- 本轮任务备忘（高优先级输入）：")
        for memo in memos:
            body = _IMG_RE.sub("[image]" if en else "[图]", str(memo.get("content") or ""))[:MEMO_LIMIT]
            task = memo.get('task') or ("assistant note" if en else "助理散记")
            lines += [f"  - {memo.get('nid') or '-'} / {task}", "```", body, "```"]
    batch = item.get("batch") or []
    backlog = int(item.get("backlog") or 0)
    if en:
        lines.append(f"- New event log rows since the previous model ({len(batch)} rows; columns: "
                     "row id | time | kind | topic | text):")
    else:
        lines.append(f"- 上一版底图之后新增的流水（{len(batch)} 行；各列为 行编号 | 时间 | 类别 | 事项短名 | 内容）：")
    lines += event_input.render(batch, en, lookup=item.get("event_lookup")) or [
        ("  - (none)" if en else "  - （没有新增）")
    ]
    if backlog:
        lines.append(f"  - {backlog} later rows are not included in this batch; do not guess their content."
                     if en else f"  - 之后还有 {backlog} 行留待下一批读入，不要猜测其内容。")
    lines.append("- Task ledger, current state:" if en else "- 任务账本的当前状态：")
    lines += event_input.render_tasks(item.get("tasks"), en)
    lines += _claim_lines(item, en)
    return lines


def _intro_lines_en(done, pending, inline=False):
    target = "this workspace" if inline else "each workspace"
    lines = [
        f"You are the Caroline memory engine. Write a clear, human-readable current project memory for {target}, "
        "read directly by the user and by later conversations.",
        "This is not a history log or database table: write in complete, natural sentences like a clear briefing from "
        "a colleague; remove overturned, finished or stale items, while keeping rejected approaches and why.",
        f"Produce only one current project memory for {target}; do not keep producing more history notes.",
        "The previous model is the starting point: update it from the new event log rows and the task ledger, "
        "preserving the meaning of still-valid decisions and constraints.",
    ]
    if inline:
        lines.append("No file reading or command tools are available this time. Rely only on the "
                     "materials attached below; do not claim to have checked repositories or "
                     "other files.")
    else:
        lines.append("Do not modify any input file; write only the staging file given for each "
                     "workspace.")
    lines += [
        "Current project memory coverage (mechanical scan, only for checking migration state):",
        "- With rollup: " + (", ".join(done) if done else "none"),
        "- Without rollup: " + (", ".join(pending) if pending else "none"),
        "",
    ]
    return lines


def _intro_lines(done, pending, inline=False, en=False):
    if en:
        return _intro_lines_en(done, pending, inline)
    target = "这个工作区" if inline else "每个工作区"
    lines = [
        f"你是 Caroline 记忆引擎。请为{target}写一份清晰、自然、便于人直接阅读的当前项目记忆，同时供后续会话使用。",
        "这不是历史流水，也不是数据库报表：请用完整、通顺的句子来写，像一位熟悉全局的同事在交代现状；"
        "删掉已被推翻、完成或过期的内容，保留已排除的做法及原因，避免重复讨论。",
        f"{target}只生成一份当前项目记忆（底图），不要再生成越来越多的历史 notes。",
        "上一版底图是本次改写的起点：结合新增流水、任务账本和备忘更新内容，保留仍有效的已定方案与长期约束的含义。",
    ]
    if inline:
        lines.append("本次不提供文件读取或命令工具，只依据下面附上的材料；不要声称核对过代码仓或其他文件。")
    else:
        lines.append("不要修改任何输入文件，只写每个工作区指定的 staging 文件。")
    lines += [
        "当前项目记忆覆盖（机械扫描，仅用于核对迁移状态）：",
        "- 已有 rollup：" + ("、".join(done) if done else "无"),
        "- 尚无 rollup：" + ("、".join(pending) if pending else "无"),
        "",
    ]
    return lines


def _contract_lines_en(style, inline=False):
    heads = " → ".join(EN_HEADINGS)
    first = ("1. Output the complete content of this one file directly: the first line is ---, "
             "followed by YAML frontmatter and the Markdown body; add no code fences, explanations "
             "or any other text." if inline else
             "1. Every staging file must be Markdown with YAML frontmatter; do not output the body "
             "in chat.")
    return [
        "Output contract:",
        first,
        "2. Machine metadata goes ONLY in YAML frontmatter, never as prose noise. The frontmatter must contain:",
        "   id: project-memory-<workspace> (replace characters other than letters, digits, "
        "underscores and hyphens with hyphens)",
        "   type: project / tier: notes / kind: judgment / confidence: reported / role: rollup",
        "   summary: the project name or one short title (display name only, not a memory summary)",
        "   status: one of ok, needs attention, blocked - the overall state of this workspace",
        "   pending_decisions: non-negative integer count of unresolved decisions waiting on the user",
        "   pending_actions: non-negative integer count of hands-on actions waiting on the user",
        "   top_risk: one short phrase or sentence (at most 80 characters) naming the top open risk or issue, "
        "or empty string \"\" when there is none",
        "   adopted: a YAML list of the event log row ids from the new rows above whose content you used; "
        "write [] when there are none",
        "   Dates and coverage fields are filled in by the program; do not output generated, "
        "covered_event, covered_ts, covered_tasks, caught_up or backlog.",
        f"3. The body allows exactly four level-2 headings in this fixed order: {heads}. Use these "
        "English headings exactly.",
        "   - Project context: 1 to 2 short, complete paragraphs stating what this project works on, "
        "its current focus or branch, and overall state.",
        "   - Needs your input: everything currently waiting on the user, written as plain, self-contained "
        "bullets with bold short titles. Use level-3 subheadings \"### Decisions\" and \"### Actions\" only "
        "for groups that have items; if nothing waits on the user, write one plain sentence. For each pending "
        "decision, explain the question, options, your recommendation (if any), and what it affects; for each "
        "action, state what the user needs to check or do and why. Drop anything already decided or done.",
        "   - Progress and risks: active workstreams under plain level-3 headings (\"### Topic name\", no raw "
        "slug tags). Under each, summarize progress, next step and anything unverified in 1 to 3 complete "
        "sentences or short bullets; remove finished threads that no longer affect upcoming work. If open risks "
        "or unresolved bugs exist, add \"### Risks and open issues\" at the end with self-contained bullets "
        "explaining the problem, impact and plan.",
        "   - Decisions and constraints: durable choices in force (with rejected approaches and why) and active "
        "rules or boundaries. When there are more than a handful of items, organize them under thematic level-3 "
        "subheadings instead of one flat wall of bullets.",
        "4. Human-readable prose rules (strict):",
        "   - Never use Markdown tables in the body; use paragraphs and grouped bullet lists.",
        "   - Never write inline event ids such as (ev_...) or (source: previous model) in the body; "
        "record adopted row ids only in frontmatter.",
        "   - Never rely on opaque internal reference codes (such as D1, R1 or bare 4-character task ids) to "
        "cross-reference across sections; make every bullet understandable on its own.",
        "   - Write complete, natural sentences; never compress prose into telegraphic fragments.",
        "5. Keeping decisions and constraints accurate without verbatim lock: preserve the meaning of every "
        "still-valid decision and constraint from the previous model and never drop them silently. Strip old "
        "source markers, group related rules by theme, merge overlapping sentences cleanly, and remove or update "
        "any old rule explicitly superseded by a newer decision or correction so contradictions do not remain.",
        "6. Using the new rows: a row of kind decided may enter Decisions and constraints (replacing any earlier "
        "rule it supersedes). A row marked unconfirmed old candidate may only enter Needs your input or "
        "unverified notes under Progress and risks, never Decisions and constraints. Task change rows only "
        "update active progress.",
        "7. The task ledger is the authority for the current state of tasks; when the body and "
        "the ledger disagree, follow the ledger. Do not write temporary versions, PIDs, command "
        "logs or directory listings.",
        "8. Write what has not been verified explicitly as unverified; do not state it as a conclusion. "
        "Remove overturned, completed or stale temporary content from the first three sections.",
        "9. sealed always stays separate. Conversations receive the full body directly; original "
        "history is searched on demand.",
        "10. The memory coverage scan is only for scheduling; do not write it into the body, and "
        "do not treat maintenance as a project conclusion.",
        f"11. Length budget: keep typical projects concise (around 1,500-3,500 characters); the Markdown body "
        f"(excluding frontmatter) has a hard limit of {BODY_CHAR_LIMIT:,} characters. When tightening, merge "
        "redundant details and drop finished temporary status; never truncate mechanically and never turn "
        "sentences into telegraphic fragments.",
        "12. Each paragraph or list item states one clear thing; write no scheduling records "
        "or fixed openings. Keep necessary commands, names and evidence boundaries; use no emoji.",
        "13. The style.md text below is the writing standard; old style in the materials does not "
        "replace it. The file output contract and the length limit still apply.",
        "14. Item anchors: in the previous model, each bullet under Needs your input and Decisions and "
        "constraints, and each level-3 heading under Progress and risks, ends with an anchor such as "
        "<!--m:m_ab12-->. When you keep an item, carry its anchor unchanged at the end of the same line "
        "(you may reword the text). Under Needs your input, merge only items about the same matter: every "
        "separate matter keeps its own bullet, and the number of bullets must match pending_decisions and "
        "pending_actions. When you merge several items into one, put all their ids in one "
        "anchor, e.g. <!--m:m_ab12 m_cd34-->. For a new item write <!--m:new--> and optionally list the "
        "row ids from this batch it rests on, e.g. <!--m:new ev_...-->; a kept item that gains new "
        "evidence may list row ids after its id. When a pending item is the same matter as a task in the "
        "task ledger, add task:<task id> to its anchor, e.g. <!--m:m_ab12 task:fc5e-->; the program then "
        "marks the item settled once that task is done, so write it only when they truly are the same "
        "matter. Never alter or invent ids. Anchors are removed before publishing and do not count toward "
        "the length limit.",
        "15. Removing items: remove the items listed above as having settling evidence. Any other pending "
        "item or constraint may be removed only when this batch contains a task row that completes it, or "
        "a decided or correction row that replaces it; list each as \"<item id> <row id>\" in a "
        "frontmatter list named resolved (write [] when there are none). Without such a row, keep the "
        "item; if you only infer it is settled, keep it and say so in its text. An item you drop without "
        "evidence does not disappear: the program lists it as uncertain.",
        "16. Do not write fast-changing runtime state (running version, whether a process is online, who "
        "is running now); if it must be mentioned, give the time it was sampled.",
        "", "## Writing standard (style.md)", style,
    ]


def _pi_system(prompt):
    return PI_SYSTEM_EN if EN_STYLE_MARKER in str(prompt or "") else PI_SYSTEM


def _contract_lines(host, inline=False, style_contract=None):
    _version, style = style_contract if style_contract is not None else (FORMAT_VERSION, _style_text())
    if _is_english(style):
        return _contract_lines_en(style, inline)
    heads = " → ".join(HEADINGS)
    first = ("1. 直接输出这一份文件的完整内容：第一行是 ---，随后是 YAML frontmatter 与 Markdown 正文；"
             "不要加代码围栏、解释或其他任何文字。" if inline else
             "1. 每个 staging 文件必须是带 YAML frontmatter 的 Markdown；不要在聊天输出正文。")
    return [
        "输出契约：",
        first,
        "2. 机器汇总与审计字段只写在 YAML frontmatter，不混入正文。frontmatter 必须包含：",
        "   id: project-memory-<工作区>（非字母数字、下划线、连字符替换为连字符）",
        "   type: project / tier: notes / kind: judgment / confidence: reported / role: rollup",
        "   summary: 项目名或一句短标题（仅作显示名称，不是记忆摘要）",
        "   status: 正常、需关注、受阻三者之一，表示本工作区的总体状态",
        "   pending_decisions: 非负整数，表示“待你处理”中尚未拍板的待决定事项数量（没有填 0）",
        "   pending_actions: 非负整数，表示“待你处理”中需要用户亲自动手的事项数量（没有填 0）",
        "   top_risk: 一句简短的话（不超过 80 字），概括当前最需要关注的风险或问题；没有时填空串 \"\"",
        "   adopted: 本次写进正文的流水行编号，YAML 列表；只能取自上面新增流水中的行编号，没有则写 []",
        "   日期和覆盖范围由程序填写，不要输出 generated、covered_event、covered_ts、covered_tasks、"
        "caught_up、backlog。",
        f"3. 正文只允许四个二级标题且顺序固定：{heads}。不要输出英文分类标题。",
        "   - 项目概况：一至两段完整、自然的短文，说明这个助理负责什么、当前所处阶段或分支，以及整体状态。",
        "   - 待你处理：所有当前需要用户拍板或亲自动手的事。有内容时按需用“### 待决定”和“### 待操作”分组，"
        "空分组省略；两者都没有时只写一句自然的话（如“目前没有需要你决定或操作的事项。”）。每条用列表项加粗短标题"
        "起头，用完整句子说明白：待决定写清要决定的事、可选方案、你的倾向（如有）和影响；待操作写清要做什么以及目的。"
        "已经定下或完成的事项直接删掉。",
        "   - 当前进展与风险：正在推进的事项用自然的三级标题“### 事项名”分段（不要在标题里挂英文短名或状态标签），"
        "每段用 1 至 3 句完整的话或简洁列表交代进展、下一步和尚未验证的部分；已结束且不影响后续工作的事项删掉。"
        "存在未解决的风险或问题时，在末尾加“### 风险与未解问题”，用完整句子逐条写清问题、影响和计划；没有则省略。",
        "   - 已定方案与长期约束：写清当前仍然有效的架构/产品选择（含已排除的做法及原因）与长期边界。"
        "条目较多时，按主题加三级标题分组（如“### 界面与交互”“### 记录与记忆”），避免平铺几十条无序列表。",
        "4. 正文可读性硬要求：",
        "   - 正文中禁止使用 Markdown 表格，一律改用分段或分组列表。",
        "   - 正文中禁止出现内联来源标记，如（ev_0123456789abcdef012）或（来源：旧底图）；流水编号只写在 frontmatter 的 adopted。",
        "   - 不要用 D1、R1 或孤立的 4 位任务编号做跨节跳转索引；每条表述都应独立可读，直接说清事情本身。",
        "   - 保持完整自然的中文句子，严禁为了省字压成电报体或断句（如“移 / 不移”“错分”“体验”）。",
        "5. “已定方案与长期约束”的保留与整理规则：上一版中仍有效的决定和长期约束必须保留其完整含义，不得静默删减或弱化；"
        "同时允许并鼓励去掉旧版来源标记、按主题归类、把重复或零散的相关规则合并为通顺的句子。如果新增流水中的“决定”或“修正”"
        "明确取代了某条旧规则（包括原先标有“来源：旧底图”的规则），应直接更新或删去被取代的旧内容，不要让新旧矛盾并存。",
        "6. 新增流水的用法：类别为“决定”的行可写入“已定方案与长期约束”，若取代旧规则则同步更新旧表述。标为“未确认的旧候选”的行"
        "只能进入“待你处理”或“当前进展与风险”中的未验证说明，不得写入“已定方案与长期约束”。任务变更行只用于更新事项进展。",
        "7. 任务当前状态以任务账本为准；正文与账本不一致时按账本写。不写临时版本号、PID、命令日志和目录清单。",
        "8. 没有验证过的内容要明确写成未验证，不写成结论。前三节中被推翻、已完成或过期的临时信息及时删除。",
        "9. sealed 始终独立。会话直接注入完整正文，原始历史按需检索。",
        "10. 项目记忆覆盖扫描只用于调度，不写入正文；不要把维护过程当项目结论。",
        f"11. 篇幅控制：常规项目保持在 1,500 至 3,500 字，Markdown 正文（不含 frontmatter）硬上限 {BODY_CHAR_LIMIT:,} 字符。"
        "超出时优先合并同类表述、删去已结束的临时状态；严禁机械截断，也不得靠删主语和写成电报体来凑字数。",
        "12. 每段或每个列表项只说明一件事，不写调度记录或固定开场白。"
        "保留必要的命令、名称和证据边界，不使用 emoji。",
        "13. 以下 style.md 正文是表达规范；材料中的旧文风不能替代它。文件输出契约与长度上限仍须遵守。",
        "14. 事项锚点：上一版底图里，“待你处理”“已定方案与长期约束”的每个列表项、“当前进展与风险”的每个三级标题，"
        "行末都带有形如 <!--m:m_ab12--> 的锚点。保留一个事项时，在同一行末尾原样带上它的锚点（文字可以改写）；"
        "“待你处理”中只有同一件事才能合并，不同的事必须各占一条，条数要与 pending_decisions、pending_actions 一致；"
        "把几项合并成一项时，把它们的编号写进同一个锚点，如 <!--m:m_ab12 m_cd34-->；新增事项写 <!--m:new-->，"
        "并可在其后列出所依据的本批流水行编号，如 <!--m:new ev_…-->；保留的事项有新依据时，也可在编号后加行编号。"
        "待办与任务账本中的某个任务是同一件事时，在它的锚点里加 task:任务号，如 <!--m:m_ab12 task:fc5e-->；"
        "任务完成后程序会据此把这一项标为已办结，所以只在确实是同一件事时才写。"
        "不要改动或编造编号。锚点在发布前由程序去掉，不计入字数上限。",
        "15. 移除事项：上面列出的“已有办结依据的事项”应从正文移除。其余待办和长期约束，只有当本批流水中有完成它的"
        "任务变更行、或取代它的决定行或修正行时才能移除，并在 frontmatter 的 resolved 列表里逐条写"
        "“事项编号 流水行编号”（没有则写 []）。没有这类记录就保留；只是推断它已解决时，保留并在文字里写明你的判断。"
        "没有依据就移除的事项不会消失，程序会把它列为存疑。",
        "16. 不写很快会变的运行状态（运行版本、进程是否在线、谁正在运行）；确需提到时写明采样时间。",
        "", "## 表达规范（style.md）", style,
    ]


def build_prompt(host, ws_items):
    """构造一次性记忆引擎提示。输出先落 staging，宿主验证后才替换成品。"""
    done, pending = _coverage_snapshot(host.mem_root)
    style_contract = (FORMAT_VERSION, _style_text())
    en = _is_english(style_contract[1])
    lines = _intro_lines(done, pending, en=en)
    for ws, item in ws_items:
        item["style_contract"] = style_contract
        context = _ws_context(host, ws)
        current = model_path(host.mem_root, ws)
        has_model = os.path.isfile(current)
        if has_model:
            current = _annotated_previous(host.mem_root, ws, item) or current
        if en:
            lines += [f"## Workspace {ws}",
                      "- Previous model (the starting point of this rewrite): "
                      + (current if has_model else "none")]
        else:
            lines += [f"## 工作区 {ws}",
                      "- 上一版底图（本次改写的起点）：" + (current if has_model else "无")]
        lines.append(f"- Output: {item['staging']}" if en else f"- 输出：{item['staging']}")
        if context.get("description"):
            lines.append(f"- Workspace purpose: {context['description']}" if en
                         else f"- 工作区定位：{context['description']}")
        if context.get("repos"):
            lines.append(("- Current repositories (check them when implementation state matters): "
                          + ", ".join(context["repos"])) if en else
                         "- 当前代码仓（涉及实现状态时必须核对）：" + "、".join(context["repos"]))
        lines += _input_lines(item, en=en)
        lines.append("")
    return "\n".join(lines + _contract_lines(host, style_contract=style_contract))


def _annotated_previous(mem_root, ws, item):
    """上一版底图的带锚点副本，供模型改写时沿用事项编号。没有可标注的事项时返回空串。"""
    snap = item.get("claims") or {}
    if not snap.get("body") or not any(claim_id for _item, claim_id in snap.get("located") or ()):
        return ""
    fm, _body = read_note(model_path(mem_root, ws))
    path = _staging_path(mem_root, ws)[:-3] + ".previous.md"
    write_note(path, fm, claims.annotate(snap["body"], snap["located"]))
    return path


def _read_material(mem_root, path, limit, keep_tail=False, en=False):
    """只读记忆根内、sealed 之外的材料；超长时保留头部（journal 保留尾部）并标明省略。"""
    root = os.path.realpath(mem_root) + os.sep
    sealed = os.path.realpath(os.path.join(mem_root, "_sealed")) + os.sep
    real = os.path.realpath(path)
    if not real.startswith(root) or real.startswith(sealed):
        raise ValueError(f"材料不在允许范围内：{path}")
    with open(real, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if len(text) <= limit:
        return text
    cut = len(text) - limit
    if en:
        if keep_tail:
            return f"[first {cut} characters omitted by the material limit]\n" + text[-limit:]
        return text[:limit] + f"\n[last {cut} characters omitted by the material limit]"
    if keep_tail:
        return f"[前 {cut} 字符因材料上限省略]\n" + text[-limit:]
    return text[:limit] + f"\n[后 {cut} 字符因材料上限省略]"


def build_inline_prompt(host, ws, item, coverage=None):
    """Pi 通道的单工作区提示：材料全部内联，模型不需要也不能读文件。"""
    done, pending = coverage or _coverage_snapshot(host.mem_root)
    item["style_contract"] = (FORMAT_VERSION, _style_text())
    en = _is_english(item["style_contract"][1])
    context = _ws_context(host, ws)
    lines = _intro_lines(done, pending, inline=True, en=en) + [
        f"## Workspace {ws}" if en else f"## 工作区 {ws}"]
    if context.get("description"):
        lines.append(f"- Workspace purpose: {context['description']}" if en
                     else f"- 工作区定位：{context['description']}")
    lines += _input_lines(item, en=en)
    lines += ["", "## Materials" if en else "## 材料", ""]
    open_mark, close_mark = ("<<<material start", "material end>>>") if en else ("<<<材料开始", "材料结束>>>")
    current = model_path(host.mem_root, ws)
    if os.path.isfile(current):
        text = _read_material(host.mem_root, _annotated_previous(host.mem_root, ws, item) or current,
                              INLINE_FILE_LIMIT, en=en)
        title = ("Previous model (the starting point of this rewrite)" if en
                 else "上一版底图（本次改写的起点）")
        lines += [f"### {title}", open_mark, text.strip(), close_mark, ""]
    else:
        lines += ["(This workspace has no previous model; rely only on the inputs above.)" if en
                  else "（本工作区还没有底图，只依据上面的输入。）", ""]
    return "\n".join(lines + _contract_lines(host, inline=True, style_contract=item["style_contract"]))


def _section_matches(body):
    return list(re.finditer(r"(?m)^## ([^#\n].*?)\s*$", body))


def _sections(body):
    """按二级标题切分正文，标题换成中文名。返回 ``[(标题, 内容)]``。"""
    matches = _section_matches(body)
    out = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        out.append((HEADING_ALIASES.get(match.group(1), match.group(1)), body[match.end():end].strip()))
    return out


def _section_bodies(body):
    """解析固定四节；返回 ``[(heading, content)]``，结构不合法时返回 None。"""
    parts = _sections(body)
    return parts if tuple(name for name, _text in parts) == HEADINGS else None


def _status(value):
    word = str(value or "").strip()
    return word if word in STATUSES else STATUS_ALIASES.get(word.lower(), "")


def _non_neg_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _clean_top_risk(value):
    if value is None:
        return ""
    text = " ".join(str(value).split()).strip("*` ")
    if event_input.is_empty_placeholder(text):
        return ""
    return text[:TOP_RISK_CHARS]


def _bullets(text):
    """顶层列表项数量；缩进的子项不算。"""
    return len(re.findall(r"(?m)^[-*+] +\S|^\d+[.)] +\S", str(text or "")))


def _structure_problem(fm, body, item=None):
    """待办是否一事一条、约束是否仍是列表。合格返回空串，否则返回可直接退回给模型的说明。

    待办条数同时对照两个基准：模型自己申报的数量，以及上一版条数减去有办结依据的条数。
    前者发现“申报 37 项、正文 16 条”，后者防止连申报数一起压低。
    """
    parts = _section_bodies(body)
    if parts is None:
        return ""                      # 标题问题由 _validate 报告
    todo, rules = _bullets(parts[1][1]), _bullets(parts[3][1])
    declared = (_non_neg_int(fm.get("pending_decisions")) or 0) + (_non_neg_int(fm.get("pending_actions")) or 0)
    if declared >= 3 and todo < declared * 0.8:
        return f"“待你处理”申报 {declared} 项，正文只有 {todo} 条列表；不同的事须各占一条"
    before = ((item or {}).get("previous") or {}).get("body") or ""
    old = _section_bodies(before) if before else None
    if old is None:
        return ""
    table = ((item or {}).get("claims") or {}).get("table") or {}
    settled = sum(1 for c in table.values()
                  if c.get("kind") == claims.TODO and c.get("in_body") and c.get("state") == "closed")
    resolved = fm.get("resolved")
    settled += len(resolved) if isinstance(resolved, list) else 0
    expected = _bullets(old[1][1]) - settled
    if expected >= 5 and todo < expected * 0.6:
        return f"“待你处理”上一版扣除已办结后有 {expected} 条，现在只有 {todo} 条；没有依据不得移除或并条"
    old_rules = _bullets(old[3][1])
    if old_rules >= 6 and rules < old_rules * 0.5 and len(event_input.released((item or {}).get("batch"))) < old_rules:
        return f"“已定方案与长期约束”上一版有 {old_rules} 条列表，现在只有 {rules} 条；须保持列表并保留仍有效的约束"
    return ""


def _validate(path, ws, item=None):
    """校验一份生成结果。给出 ``item`` 时同时核对长期约束的防清空与防误升格规则。"""
    try:
        fm, body = read_note(path)
    except Exception as exc:
        return False, f"frontmatter 无效：{exc}"
    expected = model_id(ws)
    if str(fm.get("id") or "") != expected:
        return False, f"id 应为 {expected}"
    expected_meta = {"type": "project", "tier": "notes", "kind": "judgment",
                     "confidence": "reported", "role": ROLE}
    if any(fm.get(key) != value for key, value in expected_meta.items()):
        return False, "type/tier/kind/confidence/role 不符合项目记忆契约"
    if not _status(fm.get("status")):
        return False, "status 须为 正常、需关注、受阻 之一"
    if _non_neg_int(fm.get("pending_decisions")) is None:
        return False, "pending_decisions 须为非负整数"
    if _non_neg_int(fm.get("pending_actions")) is None:
        return False, "pending_actions 须为非负整数"
    if fm.get("top_risk") is not None and not isinstance(fm.get("top_risk"), str):
        return False, "top_risk 须为字符串"
    if fm.get("adopted") is not None and not isinstance(fm.get("adopted"), list):
        return False, "adopted 须为列表"
    sections = _section_bodies(body)
    if sections is None:
        return False, "四节标题缺失、顺序错误或存在额外二级标题"
    anchored, body = body, claims.strip_anchors(body)
    if len(body) > BODY_CHAR_LIMIT:
        return False, f"正文超过 {BODY_CHAR_LIMIT} 字符：{len(body)}；必须按决策价值重写，不能机械截断"
    if fm.get("resolved") is not None and not isinstance(fm.get("resolved"), list):
        return False, "resolved 须为列表"
    snap = (item or {}).get("claims") or {}
    known = [claim_id for _item, claim_id in snap.get("located") or () if claim_id]
    if len(known) >= 3 and "<!--" not in anchored:
        return False, f"上一版有 {len(known)} 个带锚点的事项，输出中一个锚点都没有；保留的事项须带上原锚点"
    marker = event_input.find_audit_marker(body)
    if marker:
        return False, f"正文中不应保留内联来源标记：{marker}；流水行编号只写在 frontmatter 的 adopted 列表中"
    if event_input.has_markdown_table(body):
        return False, "正文中不要使用 Markdown 表格，请改用完整句子的分段或列表表达"
    if item is not None and isinstance(item.get("previous"), dict):
        ok, why = event_input.check_constraints(
            sections[-1][1], item["previous"], item.get("batch"), has_memos=bool(item.get("memos"))
        )
        if not ok:
            return False, why
    problem = _structure_problem(fm, body, item)
    if problem:
        return False, problem
    return True, ""


def _stamp(staging, target, item=None):
    """日期、覆盖范围和是否追平由宿主填写，不采用模型给的值。

    模型不知道当天日期，2026-10-03 的重建把 updated 写成了 2026-06-26，界面据此显示的
    “更新于”会误导人。updated 取今天；created 沿用上一版模型，首次生成取今天。
    “生成时间”晚不代表内容新：读取方看的是“覆盖到”和“是否追平”。
    """
    from datetime import date, datetime
    fm, body = read_note(staging)
    today = date.today().isoformat()
    created, old = today, {}
    try:
        old, _ = read_note(target)
        value = str(old.get("created") or "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) and value <= today:
            created = value
    except Exception:
        old = {}
    fm["created"], fm["updated"] = created, today
    # 只清理已通过正文校验的新成品；旧模型在成功重建前保持原样。
    fm.pop("capsule", None)
    fm["status"] = _status(fm.get("status")) or STATUSES[0]
    dec = _non_neg_int(fm.get("pending_decisions"))
    act = _non_neg_int(fm.get("pending_actions"))
    fm["pending_decisions"] = dec if dec is not None else 0
    fm["pending_actions"] = act if act is not None else 0
    top_risk = _clean_top_risk(fm.get("top_risk"))
    if top_risk:
        fm["top_risk"] = top_risk
    else:
        fm.pop("top_risk", None)
    claimed = fm.pop("adopted", None)
    # 仅规范化通过校验的生成暂存文件；不直接修改旧模型或流水。
    body = re.sub(r"(?m)^## ([^#\n].*?)[ \t]*$",
                  lambda m: "## " + HEADING_ALIASES.get(m.group(1), m.group(1)), body)
    if item is not None:
        batch = item.get("batch") or []
        last = batch[-1] if batch else {}
        fm["generated"] = datetime.now().astimezone().isoformat(timespec="seconds")
        fm["covered_event"] = str(last.get("id") or item.get("cursor") or old.get("covered_event") or "")
        fm["covered_ts"] = str(last.get("ts") or old.get("covered_ts") or "")
        fm["covered_tasks"] = len(item.get("tasks") or [])
        fm["caught_up"] = not item.get("backlog")
        fm["backlog"] = int(item.get("backlog") or 0)
        ids = {row["id"] for row in batch}
        named = {str(i) for i in claimed or () if str(i) in ids}
        # 采纳记录：模型申报的行编号，加上正文里实际引用到的行编号。
        item["adopted"] = sorted(named | set(event_input.cited(body, batch)))
    resolved = fm.pop("resolved", None)
    snap = item.get("claims") if item is not None else None
    if snap is not None:
        # 变更记录先于正文写入并带版本号；正文替换前中断时，这条记录不在版本链上，读取时忽略。
        try:
            op, kept = claims.plan(snap["table"], body, item.get("batch") or [], resolved=resolved or (),
                                   ver=snap["ver"], base=snap["base"], cursor=fm.get("covered_event") or "",
                                   task_ids={str(t.get("t") or "") for t in item.get("tasks") or ()})
            claims.append_ops(item["mem_root"], item["ws"], [op])
            fm["claims_ver"], item["claims_kept"] = snap["ver"], kept
        except Exception as exc:
            # 登记失败不丢正文：沿用上一版的事项版本，下一次改写再登记。
            fm.pop("claims_ver", None)
            if snap["base"] is not None:
                fm["claims_ver"] = snap["base"]
            item["claims_error"] = str(exc)[:ERR_KEEP]
    elif old.get("claims_ver") is not None:
        fm["claims_ver"] = old["claims_ver"]
    body = claims.strip_anchors(body)
    write_note(staging, fm, body)


def _tag(kind, t_wall, t_mono):
    slept = (time.time() - t_wall) - (time.monotonic() - t_mono)
    return f"host-slept/{kind}" if slept > SLEEP_SLACK else kind


def _remove_staging(ws_items):
    """坏 staging 不能留给下一轮误读；删除失败只影响清理，不改变恢复判断。"""
    for _ws, item in ws_items:
        try:
            os.remove(item["staging"])
        except OSError:
            pass


def _recoverable_output_reason(reason):
    return str(reason or "") in RECOVERABLE_OUTPUT_REASONS


def _workspace_errors(state):
    errors = state.get("workspace_errors")
    if not isinstance(errors, dict):
        errors = {}
        state["workspace_errors"] = errors
    return errors


def _mark_workspace_error(state, due, reason, detail):
    now = int(time.time())
    errors = _workspace_errors(state)
    for ws, item in due:
        old = errors.get(ws) if isinstance(errors.get(ws), dict) else {}
        fingerprint = item.get("fingerprint")
        previous = int(old.get("fails") or 0) if old.get("fingerprint") == fingerprint else 0
        errors[ws] = {"fails": previous + 1, "fingerprint": fingerprint,
                      "reason": reason, "detail": str(detail or "")[:ERR_KEEP], "ts": now,
                      **({"target": item["target"]} if item.get("target") else {})}


def _clear_workspace_errors(state, due):
    errors = state.get("workspace_errors")
    if not isinstance(errors, dict):
        return
    for ws, _item in due:
        errors.pop(ws, None)
    if not errors:
        state.pop("workspace_errors", None)


def _command():
    configured = env_get("CMD")
    if configured:
        return shlex.split(configured)
    # 项目记忆会把工作区材料发给所配置的模型。默认只使用本机已登录的 Claude Code；
    # 需要其它通道（例如自托管模型）时显式配置 MEMORY_ENGINE_CMD。失败不自动换通道。
    claude = cli_path.which("claude")
    if not claude:
        return []
    # 不把后台记忆更新写进 ~/.claude/projects/，避免污染 Claude Code 与外部导入工具的会话列表。
    cmd = [claude, "--dangerously-skip-permissions", "--no-session-persistence", "-p"]
    model = env_get("MODEL", "").strip()
    return cmd + (["--model", model] if model else [])


def pi_models(mem_root):
    """返回 ``(模型列表, 配置错误)``。配置文件存在但无效时报错，不悄悄退回其他通道。"""
    raw = env_get("PI_MODELS", "").strip()
    if raw:
        return [m.strip() for m in raw.split(",") if m.strip()], ""
    path = os.path.join(_state_dir(mem_root), CHANNEL_FILE)
    if not os.path.exists(path):
        return [], ""
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f).get("pi_models")
    except Exception as exc:
        return [], f"{path} 无法解析：{exc}"
    if not isinstance(value, list) or not value or not all(isinstance(m, str) and m.strip() for m in value):
        return [], f"{path} 的 pi_models 必须是非空字符串列表"
    return [m.strip() for m in value], ""


def channel_config(mem_root):
    """通道配置；文件不存在时为空。存在但无效时抛 ValueError，不悄悄退回其他通道。"""
    path = os.path.join(_state_dir(mem_root), CHANNEL_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as exc:
        raise ValueError(f"{path} 无法解析：{exc}") from None
    if not isinstance(value, dict):
        raise ValueError(f"{path} 必须是 JSON 对象")
    return value


def host_choice(host):
    """返回宿主通道的选择（``follow`` 或“引擎:模型”）；不走宿主通道时返回空串。

    顺序：``CMD``、``PI_MODELS`` 环境变量 → 设置里的选择 → 已有的 Pi 模型列表 → 跟随助理当前引擎。
    """
    if (env_get("CMD") or env_get("PI_MODELS", "").strip()
            or not callable(getattr(host, "text_generate", None))):
        return ""
    config = channel_config(host.mem_root)
    target = config.get("target")
    if target is not None and (not isinstance(target, str) or not target.strip()):
        raise ValueError("channel.json 的 target 必须是 follow 或“引擎:模型”")
    if target and target != "custom":
        return target.strip()
    return "" if "pi_models" in config else "follow"


def set_target(mem_root, target):
    """保存设置里的选择，并解除此前的失败暂停；不改动用户自己写的 pi_models。"""
    config = channel_config(mem_root)
    if target == "custom" and "pi_models" not in config:
        raise ValueError("没有自定义的 Pi 模型列表")
    config["target"] = target
    path = os.path.join(_state_dir(mem_root), CHANNEL_FILE)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False)
    os.replace(tmp, path)
    clear_failures(mem_root)


def clear_failures(mem_root):
    """用户改了设置或点“立即运行”时，解除失败暂停；游标和已有正文不变。"""
    path = state_path(mem_root)
    state = load_state(path)
    if state.get("fails") or state.get("workspace_errors"):
        state["fails"] = 0
        state.pop("workspace_errors", None)
        save_state(path, state)


def pi_thinking(mem_root):
    """Pi 的思考强度；未设置返回空串，取值无效时抛 ValueError。"""
    value = env_get("PI_THINKING", "").strip()
    path = os.path.join(_state_dir(mem_root), CHANNEL_FILE)
    if not value and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            value = json.load(f).get("thinking") or ""
    if value and value not in PI_THINKING:
        raise ValueError(f"thinking 取值无效：{value!r}，可用 {'、'.join(PI_THINKING)}")
    return value


def _provider_args():
    """只加载 Caroline 审核过的 Provider；--no-extensions 仍关闭自动发现。"""
    from pi_extensions import provider_extension_args
    return provider_extension_args()


def _body_len(body):
    return len(claims.strip_anchors(body))


def _shorten_prompt(body, size, en=False):
    """按节给出字数目标的压缩请求；只带上一稿，不重复附材料。"""
    matches, rows = _section_matches(body), []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        part = _body_len(body[match.start():end])
        goal = part * SHORTEN_GOAL // max(size, 1)
        rows.append(f"- {match.group(1)}: {part} characters now, at most {goal}" if en
                    else f"- {match.group(1)}：现有 {part} 字符，压到 {goal} 以内")
    if en:
        return (f"The project memory body below has {size} characters; the limit is {BODY_CHAR_LIMIT}. "
                f"Shorten it to at most {SHORTEN_GOAL}.\n\nTargets per section:\n" + "\n".join(rows) +
                "\n\nRules: keep the second-level headings and their order; shorten sentence by sentence, "
                "drop background, minor numbers and repetition; under Needs your input keep one bullet per "
                "matter and never merge different matters; elsewhere merge only overlapping rules and keep "
                "bullet lists as lists; keep the core conclusion of every pending item and long-term "
                "constraint; keep HTML comment markers on "
                "the items they belong to; add nothing new and use no tables. Output only the shortened "
                "body, starting from the first \"## \".\n\n" + body)
    return (f"下面是一份项目记忆正文，共 {size} 个字符，上限 {BODY_CHAR_LIMIT}。请缩短到 {SHORTEN_GOAL} 以内。\n\n"
            "各节目标：\n" + "\n".join(rows) +
            "\n\n规则：二级标题及顺序不变；逐条缩短句子，删去背景、数字细节和重复说明；“待你处理”一事一条，"
            "不得把不同的事并进同一条；其他各节只合并重复的规则，列表仍写成列表；"
            "待处理事项和长期约束每条的核心结论都要留下；HTML 注释形式的标记原样保留在所属条目上；"
            "不新增内容，不用表格。只输出缩短后的正文，从第一个“## ”开始。\n\n" + body)


def _split_prompt(body, problem, en=False):
    """待办被并条或列表被改成长段时的退回请求；只带上一稿。"""
    if en:
        return (f"The project memory body below has a structure problem: {problem}\n\n"
                "Rewrite it as lists: under Needs your input every matter gets its own \"- \" bullet with a "
                "bold short title; split bullets that hold several matters, and drop none. Write rules under "
                "Decisions and constraints as bullets grouped by level-3 headings. Keep the second-level "
                "headings, their order and the wording of other parts; keep HTML comment markers on the items "
                f"they belong to; stay within {SHORTEN_GOAL} characters. Output only the body, starting from "
                "the first \"## \".\n\n" + body)
    return (f"下面这份项目记忆正文的结构不合格：{problem}\n\n"
            "请改回列表：“待你处理”中每件事单独占一条，以“- **短标题**：”开头；把装了几件事的条目拆开，一件都不能少。"
            "“已定方案与长期约束”按三级标题分组，逐条写成列表。二级标题、顺序和其他部分的意思不变；"
            f"HTML 注释形式的标记原样保留在所属条目上；全文控制在 {SHORTEN_GOAL} 字符以内。"
            "只输出改好的正文，从第一个“## ”开始。\n\n" + body)


def _finish_pi_output(text, call, en=False, item=None):
    """补齐程序固定的元数据；正文超长或结构不合格时退回同一模型重写。

    ``call(prompt, system)`` 与 ``_run_pi`` 返回相同。返回 ``(文本或 None, 失败类别, 说明, [用量…])``。
    frontmatter 无法解析时原样返回，由 ``_validate`` 报错。
    """
    try:
        fm, body = parse_note(text, "pi-output")
    except Exception:
        return text, "", "", []
    # 这五项是程序的契约常量，不是模型的判断；id 仍由 _validate 核对，防止写错工作区。
    fm.update(type="project", tier="notes", kind="judgment", confidence="reported", role=ROLE)
    usages = []
    for _round in range(SHORTEN_ROUNDS):
        size = _body_len(body)
        problem = _structure_problem(fm, body, item)
        if size <= BODY_CHAR_LIMIT and not problem:
            break
        # 超长先压缩；长度合格后再处理并条，避免拆条后又超长时来回反复。
        over = size > BODY_CHAR_LIMIT
        action = "压缩" if over else "结构重写"
        short, reason, detail, usage = call(
            _shorten_prompt(body, size, en) if over else _split_prompt(body, problem, en),
            PI_SHORTEN_SYSTEM_EN if en else PI_SHORTEN_SYSTEM)
        usages.append(usage)
        if short is None:
            return None, reason, f"正文 {size} 字符，{action}失败：{detail}", usages
        first = re.search(r"(?m)^## ", short)
        if not first:
            return None, "invalid-output", f"正文 {size} 字符，{action}结果没有二级标题", usages
        body = short[first.start():]
    return dump_note(fm, body), "", "", usages


def _sum_usage(rows):
    keys = ("input", "output", "cached", "cache_write")
    return {key: (sum(row.get(key) or 0 for row in rows)
                  if any(row.get(key) is not None for row in rows) else None) for key in keys}


def _clean_inline_output(text):
    """去掉模型偶尔加上的代码围栏或前言，保留从 frontmatter 开始的完整文件。"""
    text = str(text or "").strip()
    fenced = re.fullmatch(r"\x60{3}[\w-]*\n([\s\S]*?)\n\x60{3}", text)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("---"):
        at = text.find("\n---\n")
        if at >= 0:
            text = text[at + 1:]
    # 实测 deepseek-flash 会漏掉 frontmatter 的结束分隔线；第一个二级标题之前补上，
    # 其余格式问题仍交给 _validate 判定。
    if text.startswith("---\n"):
        heading = text.find("\n## ")
        closing = text.find("\n---\n", 3)
        if heading >= 0 and (closing < 0 or closing > heading):
            text = text[:heading].rstrip() + "\n---\n" + text[heading:]
    return text + "\n" if text else ""


def _model_env(*, pi=False):
    """Background models have no turn, remote access or host-control identity."""
    allowed = set("""
        HOME PATH USER LOGNAME SHELL TMPDIR TMP TEMP LANG LANGUAGE LC_ALL LC_CTYPE TZ
        USERPROFILE SYSTEMROOT WINDIR COMSPEC APPDATA LOCALAPPDATA PATHEXT PROGRAMFILES
        XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME CLAUDE_CODE_GIT_BASH_PATH
        HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY NODE_EXTRA_CA_CERTS SSL_CERT_DIR
        SSL_CERT_FILE REQUESTS_CA_BUNDLE PYTHONUTF8 PYTHONIOENCODING
    """.split())
    if pi:
        allowed.add('PI_CODING_AGENT_DIR')
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.setdefault('PATH', os.defpath)
    if pi:
        env['PI_OFFLINE'] = '1'
    return env


def _run_pi(pi, model, prompt, cwd, system=PI_SYSTEM, timeout=PI_TIMEOUT, thinking="",
            *, clean=True, env=None, providers=None, execute=None):
    """调用一次 Pi。返回 ``(正文或 None, 失败类别, 说明, 用量)``。

    ``env``、``providers`` 供受管连接使用隔离环境；``execute`` 供调用方接管进程以便取消。
    """
    try:
        providers = _provider_args() if providers is None else providers
    except Exception as exc:
        return None, "config", f"Provider 扩展不可用：{type(exc).__name__}: {exc}", {}
    cmd = [pi, "-p", "--mode", "json", "--no-session", "--no-tools", "--no-extensions", *providers,
           "--no-skills", "--no-context-files", "--model", model, "--system-prompt", system]
    if thinking:
        cmd += ["--thinking", thinking]
    t_wall, t_mono = time.time(), time.monotonic()
    try:
        # Decode in the caller, not Windows subprocess reader threads: their
        # UnicodeDecodeError can otherwise become only a warning plus stdout=None.
        result = (execute or subprocess.run)(
            cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, cwd=cwd,
            env=_model_env(pi=True) if env is None else env)
        stdout = result.stdout.decode("utf-8")
        stderr = result.stderr.decode("utf-8")
    except subprocess.TimeoutExpired:
        return None, _tag("timeout", t_wall, t_mono), f"超过 {timeout} 秒未结束", {}
    except UnicodeDecodeError as exc:
        return None, "invalid-output", f"进程输出不是 UTF-8：{exc}", {}
    except OSError as exc:
        return None, "spawn", f"{type(exc).__name__}: {exc}", {}
    message = {}
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "message_end" and (event.get("message") or {}).get("role") == "assistant":
            message = event["message"]
    raw = message.get("usage") if isinstance(message.get("usage"), dict) else {}
    usage = {"input": raw.get("input"), "output": raw.get("output"),
             "cached": raw.get("cacheRead"), "cache_write": raw.get("cacheWrite")}
    if result.returncode != 0:
        tail = stderr.strip()[-ERR_KEEP:]
        return None, _tag("exit", t_wall, t_mono), f"退出码 {result.returncode}" + (f"：{tail}" if tail else ""), usage
    if message.get("stopReason") == "error" or str(message.get("errorMessage") or "").strip():
        return None, "exit", "服务端错误：" + str(message.get("errorMessage") or "")[:ERR_KEEP], usage
    text = "".join(b.get("text") or "" for b in (message.get("content") or [])
                   if isinstance(b, dict) and b.get("type") == "text")
    if clean:
        text = _clean_inline_output(text)
    if not text:
        return None, "invalid-output", "输出为空", usage
    return text, "", "", usage


def run_short(mem_root, prompt, system, timeout=60):
    """按项目记忆的 Pi 模型顺序做一次短文本生成（如会话标题）。

    返回 ``(正文或 None, 所用模型, [{model, reason, detail, usage}...], 成功那次的用量)``。
    未配置 Pi 通道时返回 ``(None, "", [], {})``，由调用方退回原做法。
    """
    models, error = pi_models(mem_root)
    pi = cli_path.which("pi") if models and not error else None
    if not pi:
        return None, "", ([{"model": "", "reason": "config", "detail": error, "usage": {}}] if error else []), {}
    try:
        thinking = pi_thinking(mem_root)
    except (OSError, ValueError) as exc:
        return None, "", [{"model": "", "reason": "config", "detail": str(exc), "usage": {}}], {}
    attempts = []
    for model in models:
        text, reason, detail, usage = _run_pi(pi, model, prompt, _state_dir(mem_root), system, timeout,
                                              thinking)
        if text is not None:
            return text.strip(), model, attempts, usage
        attempts.append({"model": model, "reason": reason, "detail": str(detail)[:ERR_KEEP], "usage": usage})
    return None, "", attempts, {}


def _record_usage(host, model, usage, outcome, engine="pi"):
    recorder = getattr(host, "record_usage", None)
    if not callable(recorder) or not any(usage.values()):
        return
    try:
        recorder("memory-rebuild", model, usage, outcome, **({} if engine == "pi" else {"engine": engine}))
    except Exception:
        pass


def _note_fallback(host, ws, used, attempts):
    entry = {"ts": int(time.time()), "ws": ws, "used": used, "failed": attempts}
    path = os.path.join(_state_dir(host.mem_root), FALLBACK_LOG)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    first = attempts[0]
    try:
        host.log("memory", f"项目记忆 {ws}：{first['model']} 失败（{first['reason']}），已改用 {used}")
    except Exception:
        pass


def fallbacks_since(mem_root, ts):
    path = os.path.join(_state_dir(mem_root), FALLBACK_LOG)
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if int(entry.get("ts") or 0) >= int(ts):
                    out.append(entry)
    except OSError:
        pass
    return out


def _run_pi_engine(host, ws_items, models):
    """逐个工作区调用 Pi，按模型顺序尝试；全部工作区合格后才一起替换成品。"""
    pi = cli_path.which("pi")
    if not pi:
        return False, "no-engine", "已配置 Pi 记忆通道，但 PATH 里找不到 pi"
    try:
        thinking = pi_thinking(host.mem_root)
    except (OSError, ValueError) as exc:
        return False, "config", str(exc)
    state_dir = _state_dir(host.mem_root)
    mark = os.path.join(state_dir, "running")
    coverage = _coverage_snapshot(host.mem_root)
    _remove_staging(ws_items)
    try:
        with open(mark, "w", encoding="utf-8") as f:
            f.write(f"{int(time.time())} ws={','.join(ws for ws, _ in ws_items)} channel=pi\n")
        for ws, item in ws_items:
            try:
                prompt = build_inline_prompt(host, ws, item, coverage=coverage)
            except Exception as exc:
                _remove_staging(ws_items)
                return False, "input", f"{ws}: 材料读取失败：{exc}"[:ERR_KEEP]
            attempts = []
            for model in models:
                def call(text, system, model=model):
                    return _run_pi(pi, model, text, state_dir, system, thinking=thinking)
                text, reason, detail, usage = call(prompt, _pi_system(prompt))
                if text is not None:
                    text, reason, detail, more = _finish_pi_output(
                        text, call, en=_pi_system(prompt) == PI_SYSTEM_EN, item=item)
                    if more:
                        usage = _sum_usage([usage, *more])
                if text is not None:
                    os.makedirs(os.path.dirname(item["staging"]), exist_ok=True)
                    with open(item["staging"], "w", encoding="utf-8") as f:
                        f.write(text)
                    ok, why = _validate(item["staging"], ws, item)
                    if ok:
                        _record_usage(host, model, usage, "ok")
                        if attempts:
                            _note_fallback(host, ws, model, attempts)
                        break
                    _remove_staging([(ws, item)])
                    reason, detail = "invalid-output", why
                _record_usage(host, model, usage, "invalid" if reason == "invalid-output" else "failed")
                attempts.append({"model": model, "reason": reason, "detail": str(detail)[:ERR_KEEP]})
            else:
                _remove_staging(ws_items)
                hard = [a["reason"] for a in attempts if a["reason"] != "invalid-output"]
                summary = "；".join(f"{a['model']} {a['reason']}：{a['detail']}" for a in attempts)
                return False, (hard[0] if hard else "invalid-output"), f"{ws}: {summary}"[:ERR_KEEP * 2]
        for ws, item in ws_items:
            target = model_path(host.mem_root, ws)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            _stamp(item["staging"], target, item)
            os.replace(item["staging"], target)
        return True, "", ""
    finally:
        try:
            os.remove(mark)
        except OSError:
            pass


def _run_host_engine(host, ws, item, choice):
    """用助理当前或用户选定的引擎整理一个工作区；失败时不改用其他引擎。"""
    try:
        target = host.text_target(ws, choice)
    except Exception as exc:
        return False, "target", str(exc)[:ERR_KEEP]
    item["target"] = target["label"]
    state_dir = _state_dir(host.mem_root)
    mark = os.path.join(state_dir, "running")
    _remove_staging([(ws, item)])
    try:
        with open(mark, "w", encoding="utf-8") as f:
            f.write(f"{int(time.time())} ws={ws} channel=host\n")
        try:
            prompt = build_inline_prompt(host, ws, item)
        except Exception as exc:
            return False, "input", f"材料读取失败：{exc}"[:ERR_KEEP]

        def call(text, system):
            t_wall, t_mono = time.time(), time.monotonic()
            out, reason, detail, usage = host.text_generate(target, text, system, state_dir, TIMEOUT)
            if out is None:
                return None, _tag(reason, t_wall, t_mono), detail, usage
            return out, "", "", usage

        system = _pi_system(prompt)
        text, reason, detail, usage = call(prompt, system)
        if text is not None:
            text, reason, detail, more = _finish_pi_output(
                _clean_inline_output(text), call, en=system == PI_SYSTEM_EN, item=item)
            usage = _sum_usage([usage, *more]) if more else usage
        if text is not None:
            os.makedirs(os.path.dirname(item["staging"]), exist_ok=True)
            with open(item["staging"], "w", encoding="utf-8") as f:
                f.write(text)
            ok, why = _validate(item["staging"], ws, item)
            if ok:
                _record_usage(host, target["model"], usage, "ok", target["engine"])
                final = model_path(host.mem_root, ws)
                os.makedirs(os.path.dirname(final), exist_ok=True)
                _stamp(item["staging"], final, item)
                os.replace(item["staging"], final)
                return True, "", ""
            reason, detail = "invalid-output", f"{target['label']}：{why}"
        _record_usage(host, target["model"], usage,
                      "invalid" if reason == "invalid-output" else "failed", target["engine"])
        return False, reason, str(detail)[:ERR_KEEP]
    finally:
        _remove_staging([(ws, item)])
        try:
            os.remove(mark)
        except OSError:
            pass


def run_engine(host, ws_items):
    """运行一次无头记忆引擎，验证 staging 后原子替换成品。"""
    try:
        choice = host_choice(host)
    except ValueError as exc:
        return False, "config", str(exc)
    if choice:
        for ws, item in ws_items:
            ok, reason, detail = _run_host_engine(host, ws, item, choice)
            if not ok:
                return False, reason, detail
        return True, "", ""
    if not env_get("CMD"):
        models, error = pi_models(host.mem_root)
        if error:
            return False, "config", error
        if models:
            return _run_pi_engine(host, ws_items, models)
    base_cmd = _command()
    if not base_cmd:
        return False, "no-engine", "PATH 里找不到可用的记忆引擎命令"
    state_dir = _state_dir(host.mem_root)
    mark = os.path.join(state_dir, "running")
    sent = os.path.join(state_dir, "process-ok")
    for _ws, item in ws_items:
        os.makedirs(os.path.dirname(item["staging"]), exist_ok=True)
        try:
            os.remove(item["staging"])
        except OSError:
            pass
    try:
        prompt = build_prompt(host, ws_items)
    except Exception as exc:
        _remove_staging(ws_items)
        return False, "input", f"生成提示读取失败：{exc}"[:ERR_KEEP]
    last = ""
    last_reason = "spawn"
    for _attempt in range(1 + SPAWN_RETRY):
        t_wall, t_mono = time.time(), time.monotonic()
        try:
            _remove_staging(ws_items)
            try:
                os.remove(sent)
            except OSError:
                pass
            with open(mark, "w", encoding="utf-8") as f:
                f.write(f"{int(t_wall)} ws={','.join(ws for ws, _ in ws_items)}\n")
            import oscompat
            result = oscompat.run_with_success_marker(
                base_cmd, "MEMORY_ENGINE_PROCESS_OK", sent, env=_model_env(),
                input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT, cwd=host.mem_root,
            )
            if not os.path.exists(sent):
                detail = (result.stderr or result.stdout or "").strip()[-ERR_KEEP:]
                return False, _tag("no-sentinel", t_wall, t_mono), detail
            for ws, item in ws_items:
                ok, why = _validate(item["staging"], ws, item)
                if not ok:
                    last = f"{ws}: {why}"
                    last_reason = "invalid-output"
                    _remove_staging([(ws, item)])
                    break
            else:
                for ws, item in ws_items:
                    target = model_path(host.mem_root, ws)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    _stamp(item["staging"], target, item)
                    os.replace(item["staging"], target)
                return True, "", ""
            time.sleep(3)
            continue
        except subprocess.TimeoutExpired as exc:
            tail = ((exc.stderr or "") + (exc.stdout or "")).strip()[-ERR_KEEP:]
            return False, _tag("timeout", t_wall, t_mono), f"超过 {TIMEOUT} 秒未结束" + (f"；末尾输出：{tail}" if tail else "")
        except UnicodeDecodeError as exc:
            last = f"进程输出不是 UTF-8：{exc}"[:ERR_KEEP]
            last_reason = "invalid-output"
            _remove_staging(ws_items)
            time.sleep(3)
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"[:ERR_KEEP]
            last_reason = "spawn"
            time.sleep(3)
        finally:
            try:
                os.remove(mark)
            except OSError:
                pass
    if last:
        _remove_staging(ws_items)
        return False, last_reason, last[:ERR_KEEP]
    return False, _tag("spawn", t_wall, t_mono), last


def _reset_workspace(mem_root, ws):
    """成功生成后清理旧的历史 notes。journal.md、旧 SOT 与 sealed 都留在原处，不自动删除。"""
    lay = layout.workspace_layout(mem_root, ws)
    target = os.path.realpath(model_path(mem_root, ws))
    try:
        names = os.listdir(lay["notes"])
    except OSError:
        names = []
    for name in names:
        path = os.path.join(lay["notes"], name)
        if name.endswith(".md") and os.path.isfile(path) and os.path.realpath(path) != target:
            os.remove(path)


def _record_success(host, state, due, reset_legacy=False):
    """记账：游标前移到本批最后一行，写采纳记录。只在成品替换成功后调用。"""
    now = int(time.time())
    fingerprints, last_ws = _state_map(state, "fingerprints"), _state_map(state, "last_run_ws")
    cursors, recents = _state_map(state, "event_cursors"), _state_map(state, "event_recent")
    adopted, last_adopted = _state_map(state, "adopted"), _state_map(state, "last_adopted")
    for ws, item in due:
        if reset_legacy:
            _reset_workspace(host.mem_root, ws)
        batch = item.get("batch") or []
        if batch:
            # 只前移到构造提示时读入的最后一行；生成期间新追加的流水留给下一次。
            cursors[ws] = batch[-1]["id"]
            recents[ws] = event_input.recent_after(batch, cursors[ws], recents.get(ws) or ())
        ids = list(item.get("adopted") or [])
        last_adopted[ws] = {"ts": now, "covered_event": cursors.get(ws) or "", "ids": ids}
        if ids:
            adopted[ws] = (list(adopted.get(ws) or []) + ids)[-ADOPTED_KEEP:]
        memos = item.get("memos") or []
        if memos and getattr(host, "memos_done", None):
            try:
                host.memos_done(ws, memos)
            except Exception:
                pass
        # 本轮备忘成功后已被消费；指纹按“没有待处理备忘”记，新备忘会让它再次变化。
        fingerprints[ws] = source_fingerprint(host.mem_root, ws, (), style_contract=item.get("style_contract"))
        last_ws[ws] = now
    _clear_workspace_errors(state, due)
    state.pop("journal_marks", None)
    state.update({"fingerprints": fingerprints, "last_run_ws": last_ws, "event_cursors": cursors,
                  "event_recent": recents, "adopted": adopted, "last_adopted": last_adopted,
                  "last_ok": now, "fails": 0, "last_error": None})
    save_state(state_path(host.mem_root), state)


def _drain(host, sp, done):
    """一次重建内连续分批读完积压。某一批失败时停在上一批的结果，游标不动。

    返回附在调度报告后的说明；没有积压时返回空串。
    """
    waiting = [ws for ws, item in done if item.get("backlog")]
    batches = 0
    while waiting and batches < MAX_BATCHES:
        batches += 1
        state = load_state(sp)
        try:
            due = candidates(host, state=state, workspaces=waiting)
        except (OSError, ValueError) as exc:
            return f"；积压分批中断（input：{str(exc)[:120]}）"
        due = [(ws, item) for ws, item in due if item.get("batch")]
        if not due:
            break
        ok, reason, detail = run_engine(host, due)
        if not ok:
            state["last_error"] = {"ts": int(time.time()), "reason": reason, "detail": str(detail)[:ERR_KEEP],
                                   "ws": [ws for ws, _ in due]}
            if _recoverable_output_reason(reason) or _per_workspace(host):
                if not str(reason).startswith("host-slept"):
                    _mark_workspace_error(state, due, reason, detail)
            elif not str(reason).startswith("host-slept"):
                state["fails"] = int(state.get("fails") or 0) + 1
            save_state(sp, state)
            return (f"；积压分批在第 {batches + 1} 批失败（{reason}），游标停在上一批末尾，"
                    f"未追平的工作区：{'、'.join(ws for ws, _ in due)}")
        _record_success(host, state, due)
        waiting = [ws for ws, item in due if item.get("backlog")]
    if waiting:
        return f"；{'、'.join(waiting)} 仍有积压，下一轮继续"
    return f"；积压另分 {batches} 批读完" if batches else ""


def refresh(host, workspaces=None, force=False, reset_legacy=False):
    """刷新一批项目记忆，返回一行供调度报告展示；改用过备用模型时附上说明。"""
    started = int(time.time())
    line = _refresh(host, workspaces=workspaces, force=force, reset_legacy=reset_legacy)
    used = fallbacks_since(host.mem_root, started)
    if used:
        names = "、".join(f"{e.get('ws')}→{e.get('used')}" for e in used)
        line += (f"；{len(used)} 个工作区主模型失败后改用备用模型（{names}），"
                 f"原因见 {os.path.join(_state_dir(host.mem_root), FALLBACK_LOG)}")
    return line


def _per_workspace(host):
    """宿主通道下各助理可能用不同的引擎，失败只记在该助理名下。配置无效仍按全局失败处理。"""
    try:
        return bool(host_choice(host))
    except ValueError:
        return False


def _refresh_each(host, sp, due, reset_legacy=False):
    """逐个助理整理：一个助理的引擎不可用，不影响其他助理。"""
    done, failed, tail = [], [], ""
    for one in due:
        ws = one[0]
        ok, reason, detail = run_engine(host, [one])
        state = load_state(sp)
        if ok:
            _record_success(host, state, [one], reset_legacy=reset_legacy)
            done.append(ws)
            tail += _drain(host, sp, [one])
            continue
        failed.append(f"{ws}（{reason}）")
        state["last_error"] = {"ts": int(time.time()), "reason": reason,
                               "detail": str(detail)[:ERR_KEEP], "ws": [ws]}
        state["fails"] = 0
        if not str(reason).startswith("host-slept"):
            _mark_workspace_error(state, [one], reason, detail)
        save_state(sp, state)
    parts = ([f"已更新 {len(done)} 个工作区（{'、'.join(done)}）"] if done else []) + (
        [f"{len(failed)} 个工作区失败：{'、'.join(failed)}"] if failed else [])
    return "记忆引擎：" + "；".join(parts) + tail


def _paused(error, item, now):
    """连续失败后暂停。材料变化后重试；引擎类失败可能因登录或网络恢复而好转，隔一段时间再试。"""
    if (int((error or {}).get("fails") or 0) < FAIL_STOP
            or error.get("fingerprint") != item["fingerprint"]):
        return False
    return (_recoverable_output_reason(error.get("reason"))
            or now - int(error.get("ts") or 0) < ENGINE_RETRY_S)


def _refresh(host, workspaces=None, force=False, reset_legacy=False):
    if not force and not enabled():
        return "记忆引擎：off(MEMORY_ENGINE_PROJECT_MEMORY/CAROLINE_PROJECT_MEMORY)"
    sp = state_path(host.mem_root)
    state = load_state(sp)
    each = _per_workspace(host)
    if (not force and not each and int(state.get("fails") or 0) >= FAIL_STOP
            and not _recoverable_output_reason((state.get("last_error") or {}).get("reason"))):
        return f"记忆引擎：连续 {state['fails']} 轮失败已停；修复后把 {sp} 的 fails 置 0"
    if _recoverable_output_reason((state.get("last_error") or {}).get("reason")) and int(state.get("fails") or 0):
        # 旧版本把模型坏输出计入全局停机；新版按工作区隔离，不让历史状态继续卡住整机。
        state["fails"] = 0
    now = int(time.time())
    try:
        due = candidates(host, state=state, force=force, workspaces=workspaces)
    except (OSError, ValueError) as exc:
        state["last_error"] = {"ts": now, "reason": "input", "detail": str(exc)[:ERR_KEEP]}
        save_state(sp, state)
        return "记忆引擎：本轮失败（input，表达规范或项目材料读取失败；原模型保留）"
    last_ws = state.get("last_run_ws") if isinstance(state.get("last_run_ws"), dict) else {}
    if not force:
        due = [(ws, item) for ws, item in due if now - int(last_ws.get(ws) or 0) >= MIN_GAP_S]
        errors = state.get("workspace_errors") if isinstance(state.get("workspace_errors"), dict) else {}
        # 失败预算绑定当时的输入；规范或材料已修复时允许自动重试。
        skipped = [(ws, item) for ws, item in due
                   if _paused(errors.get(ws), item, now)]
        due = [(ws, item) for ws, item in due if ws not in {sws for sws, _ in skipped}]
        if skipped and not due:
            return "记忆引擎：工作区输出连续失败已暂停（" + "、".join(ws for ws, _ in skipped) + "）；修复输入或 force 后重试"
    due = due[:MAX_WS]
    if not due:
        return "记忆引擎：项目记忆已是最新"
    if each:
        return _refresh_each(host, sp, due, reset_legacy=reset_legacy)
    ok, reason, detail = run_engine(host, due)
    if ok:
        _record_success(host, state, due, reset_legacy=reset_legacy)
        return (f"记忆引擎：已更新 {len(due)} 个工作区（{'、'.join(ws for ws, _ in due)}）"
                + _drain(host, sp, due))
    if _recoverable_output_reason(reason):
        successes, failures = [], []
        if len(due) > 1:
            for one in due:
                ok1, reason1, detail1 = run_engine(host, [one])
                if ok1:
                    successes.append(one)
                elif _recoverable_output_reason(reason1):
                    failures.append((one, detail1))
                else:
                    state["last_error"] = {"ts": now, "reason": reason1, "detail": detail1,
                                           "ws": [one[0]]}
                    if not str(reason1).startswith("host-slept"):
                        state["fails"] = int(state.get("fails") or 0) + 1
                    save_state(sp, state)
                    return f"记忆引擎：本轮失败（{reason1}，连续 {int(state.get('fails') or 0)}/{FAIL_STOP}）"
        else:
            failures = [(due[0], detail)]
        if successes:
            _record_success(host, state, successes, reset_legacy=reset_legacy)
            state = load_state(sp)
        if failures:
            _mark_workspace_error(state, [one for one, _detail in failures], reason, "; ".join(str(d) for _one, d in failures))
            state["last_error"] = {"ts": now, "reason": reason,
                                   "detail": "; ".join(str(d) for _one, d in failures)[:ERR_KEEP],
                                   "ws": [one[0] for one, _detail in failures]}
            state["fails"] = 0
            save_state(sp, state)
        if successes:
            return (f"记忆引擎：已更新 {len(successes)} 个工作区（{'、'.join(ws for ws, _ in successes)}）；"
                    f"{len(failures)} 个工作区输出无效已跳过，不计全局停机" + _drain(host, sp, successes))
        return f"记忆引擎：本轮输出无效已丢弃（invalid-output，不计全局停机，工作区 {'、'.join(one[0] for one, _d in failures)}）"
    state["last_error"] = {"ts": now, "reason": reason, "detail": detail,
                           "ws": [ws for ws, _ in due]}
    if not str(reason).startswith("host-slept"):
        state["fails"] = int(state.get("fails") or 0) + 1
    save_state(sp, state)
    return f"记忆引擎：本轮失败（{reason}，连续 {int(state.get('fails') or 0)}/{FAIL_STOP}）"


def rebuild_all(host, reset_legacy=False):
    """显式全量重建。每批成功才清该批旧记忆，失败即停止，返回各批状态。"""
    pending = _workspace_names(host.mem_root)
    lines = []
    while pending:
        batch = pending[:MAX_WS]
        line = refresh(host, workspaces=batch, force=True, reset_legacy=reset_legacy)
        lines.append(line)
        if "本轮失败" in line:
            break
        pending = pending[MAX_WS:]
    return lines


def freshness(mem_root, ws, fm, rows=None):
    """这份底图现在落后多少。每次读取时计算，不采用生成时写下的 ``caught_up``。

    ``rows`` 是本助理的全部流水行；为 None 表示读不到，这时状态是“无法核实”，不按零条处理。
    返回 ``{state, unread, processing, error, generated, covered_ts}``，``state`` 取
    ``caught_up``、``pending``、``unknown``。
    """
    out = {"state": "unknown", "unread": None, "processing": "idle", "error": None,
           "generated": str(fm.get("generated") or ""), "covered_ts": str(fm.get("covered_ts") or "")}
    cursor = str(fm.get("covered_event") or "")
    state = load_state(state_path(mem_root))
    if rows is not None and event_input.valid_cursor(cursor):
        recents = ()
        if _state_map(state, "event_cursors").get(ws) == cursor:
            recents = _state_map(state, "event_recent").get(ws) or ()
        try:
            unread = len(event_input.pending(event_input.usable(rows, ws), cursor, recents))
            out.update(unread=unread, state="pending" if unread else "caught_up")
        except Exception:
            pass
    try:
        with open(os.path.join(_state_dir(mem_root), "running"), encoding="utf-8") as f:
            mark = f.read()
        if ws in re.split(r"[,\s]", mark.partition("ws=")[2]):
            out["processing"] = "running"
    except OSError:
        pass
    failed = _state_map(state, "workspace_errors").get(ws)
    last = state.get("last_error") if isinstance(state.get("last_error"), dict) else None
    if not isinstance(failed, dict) and last and ws in (last.get("ws") or [ws]):
        failed = last
    if isinstance(failed, dict) and int(failed.get("ts") or 0) > int(_state_map(state, "last_run_ws").get(ws) or 0):
        out["error"] = {"ts": int(failed.get("ts") or 0), "reason": str(failed.get("reason") or "")}
        if out["processing"] == "idle":
            out["processing"] = "failed"
    return out


def failure(mem_root, ws):
    """某个助理最近一次整理失败：``{ts, reason, detail, target}``；之后已成功或没失败过时为 None。"""
    state = load_state(state_path(mem_root))
    row = _state_map(state, "workspace_errors").get(ws)
    last = state.get("last_error") if isinstance(state.get("last_error"), dict) else None
    if not isinstance(row, dict) and last and ws in (last.get("ws") or [ws]):
        row = last
    if (not isinstance(row, dict)
            or int(row.get("ts") or 0) <= int(_state_map(state, "last_run_ws").get(ws) or 0)):
        return None
    return {"ts": int(row.get("ts") or 0), "reason": str(row.get("reason") or ""),
            "detail": str(row.get("detail") or "")[:200], "target": str(row.get("target") or "")}


def open_items(mem_root, ws, rows, tasks=None):
    """回合记录时给模型看的未结事项：``[{id, kind, text}]``。事项功能关闭时为空。"""
    if not claims.enabled():
        return []
    try:
        fm, body = read_note(model_path(mem_root, ws))
    except FileNotFoundError:
        fm, body = {}, ""
    table, _located = claims.load(mem_root, ws, body.strip(), fm.get("claims_ver"), rows=rows, tasks=tasks)
    return claims.open_list(table, rows, ws, cursor=str(fm.get("covered_event") or ""))


def entry_knowledge(mem_root, ws, rows, tasks=None):
    """截断回退的流水摘要要用的两件事：哪些流水条目所支撑的事项已全部办结，哪些条目已被底图采纳。

    返回 ``({流水行编号: 办结依据所在轮次}, 已采纳的行编号集合)``；没有底图时两者都为空。
    一条流水支撑多个事项时，只有这些事项全部办结才算办结。
    """
    try:
        fm, body = read_note(model_path(mem_root, ws))
    except FileNotFoundError:
        return {}, set()
    adopted = set(_state_map(load_state(state_path(mem_root)), "adopted").get(ws) or ())
    if not claims.enabled():
        return {}, adopted
    table, _located = claims.load(mem_root, ws, body.strip(), fm.get("claims_ver"), rows=rows, tasks=tasks)
    by_source = {}
    for claim in table.values():
        if claim["kind"] == claims.TODO and claim["state"] != "gone":
            for source in claim["sources"]:
                by_source.setdefault(source, []).append(claim)
    settled = {source: int((group[0]["basis"] or {}).get("round") or 0)
               for source, group in by_source.items() if all(c["state"] == "closed" for c in group)}
    return settled, adopted


def _body_english(body):
    return bool(re.search(r"(?m)^## Project context\s*$", body))


def read_view(mem_root, ws, events=None, tasks=None, now=None):
    """各读取方共用的一份判断：时效、事项状态和带标记的正文。没有底图时返回 None。

    ``events``、``tasks`` 是按助理取数据的函数；缺失或读取失败时相应部分记为无法核实，
    不把事项显示成已办结。本函数只读，不调用模型。
    """
    try:
        fm, body = read_note(model_path(mem_root, ws))
    except FileNotFoundError:
        return None
    if not body.strip():
        return None
    rows = task_rows = None
    if callable(events):
        try:
            rows = list(events(ws) or ())
        except Exception:
            rows = None
    if callable(tasks):
        try:
            task_rows = list(tasks(ws) or ())
        except Exception:
            task_rows = None
    out = {"id": model_id(ws), "fm": fm, "body": body.strip(), "en": _body_english(body),
           "freshness": freshness(mem_root, ws, fm, rows), "claims": None, "claims_state": "off"}
    if claims.enabled():
        out["claims_state"] = "unknown"
        if rows is not None:
            try:
                table, located = claims.load(mem_root, ws, body.strip(), fm.get("claims_ver"),
                                             rows=rows, tasks=task_rows, now=now)
                out["claims"] = claims.view(table, located, body.strip(), generated=fm.get("generated"),
                                            en=out["en"], now=now)
                # 任务账本读不到时，按任务核销的部分没有算进去。
                out["claims_state"] = "ok" if task_rows is not None else "partial"
            except Exception:
                out["claims"] = None
    return out


def freshness_line(view, en=False):
    """一句话说明底图的时效，各读取方显示同一句。"""
    fm, fresh = view["fm"], view["freshness"]
    if not fresh["covered_ts"]:
        return ""
    if fresh["state"] == "caught_up":
        line = (f"covers the event log through {fresh['covered_ts']}, caught up" if en
                else f"覆盖到 {fresh['covered_ts']} 的流水，已追平")
    elif fresh["state"] == "pending":
        line = (f"covers the event log through {fresh['covered_ts']}; {fresh['unread']} later rows are not "
                "in the text yet" if en
                else f"覆盖到 {fresh['covered_ts']} 的流水，之后新增 {fresh['unread']} 条尚未整理进正文")
    else:
        line = (f"covers the event log through {fresh['covered_ts']}; whether later rows exist could not be "
                "verified" if en
                else f"覆盖到 {fresh['covered_ts']} 的流水，之后是否有新流水无法核实")
    if fresh["processing"] == "running":
        line += "; a rewrite is running" if en else "；正在整理"
    elif fresh["processing"] == "failed":
        reason = (fresh["error"] or {}).get("reason") or ""
        line += (f"; the last rewrite failed ({reason}), the previous text is kept" if en
                 else f"；上次整理失败（{reason}），正文沿用上一版")
    return line


def notes_lines(view, en=False, limit=claims.OVERFLOW_SHOWN):
    """程序叠加在正文之前的说明：有多少事项状态已变，哪些未结事项不在正文里。"""
    data = view.get("claims")
    if view["claims_state"] == "unknown":
        return ["Item states could not be verified this time; marks are omitted." if en
                else "本次无法核实事项状态，正文未加标记。"]
    if not data:
        return []
    counts, lines = data["counts"], []
    if counts["closed"] or counts["doubt"]:
        lines.append((f"Marked by the program from the event log and task ledger (the text has not been "
                      f"rewritten yet): {counts['closed']} items settled, {counts['doubt']} uncertain. "
                      "They are flagged in 〔〕 below; an item flagged settled is no longer pending." if en
                      else f"程序依据流水和任务账本标注（正文尚未重写）：{counts['closed']} 项已有办结依据，"
                           f"{counts['doubt']} 项存疑，下文用〔〕标出；标为已办结的事项不再是待办。"))
    loose = data["overflow"]
    if loose:
        lines.append((f"{len(loose)} open items are not shown in the text:" if en
                      else f"另有 {len(loose)} 项未结事项不在正文中："))
        for row in loose[:limit]:
            note = f"；存疑：{row['basis']}" if row["state"] == "doubt" and not en else (
                f"; uncertain: {row['basis']}" if row["state"] == "doubt" else "")
            lines.append(f"- {row['text']}（{row['id']}{note}）" if not en else f"- {row['text']} ({row['id']}{note})")
        if len(loose) > limit:
            lines.append((f"- {len(loose) - limit} more: `caroline-events claims --workflow <assistant>`" if en
                          else f"- 其余 {len(loose) - limit} 项用 `caroline-events claims --workflow <助理>` 查看"))
    return lines


def context_state(mem_root, ws, events=None, tasks=None):
    """正文之外会随流水变化的那部分状态，供系统提示冻结后的变化摘要比较。

    只含时效、事项编号与状态，不含正文和流水内容；没有底图时返回 None。
    """
    view = read_view(mem_root, ws, events=events, tasks=tasks)
    if view is None:
        return None
    fresh, data = view["freshness"], view["claims"] or {}
    return {"id": view["id"], "ws": str(ws or "").split(":")[0], "en": bool(view["en"]),
            "line": freshness_line(view, view["en"]),
            "covered_ts": fresh["covered_ts"] or "", "unread": fresh["unread"],
            "failed": fresh["processing"] == "failed",
            "marks": [{"id": row["id"], "state": row["state"], "title": row["title"]}
                      for row in data.get("changes") or ()],
            "overflow": [{"id": row["id"], "title": row["title"]} for row in data.get("overflow") or ()]}


def project_context(mem_root, ws, events=None, tasks=None):
    """供应本工作流项目模型的完整正文，并叠加程序算出的时效和事项状态。

    ``events``、``tasks`` 是按助理取流水和任务账本的函数，只用来核对时效与事项状态，
    流水内容不进入返回值；未提供时照实说明“无法核实”。旧模型的 capsule 忽略，不能作为
    正文缺失时的替代。正文不机械截断，字符上限由生成校验保证；只读消费不改写旧模型。
    """
    view = read_view(mem_root, ws, events=events, tasks=tasks)
    if view is None:
        return ""
    fm, en = view["fm"], view["en"]
    updated = str(fm.get("updated") or fm.get("created") or "未记录")
    head = f"项目模型：`{view['id']}`；更新时间：{updated}"
    line = freshness_line(view)
    if line:
        # 生成时间晚不代表内容新；是否过时看覆盖到哪一行流水、之后还有没有未读入的行。
        head += "；" + line
    notes = notes_lines(view, en)
    body = view["claims"]["body"] if view["claims"] else view["body"]
    return head + ("\n\n" + "\n".join(notes) if notes else "") + "\n\n" + body
