"""English for task ledger messages that `caroline-task` and review hints show the model.

The ledger keeps one Chinese source text: the backend stores it, the panel shows
it, and receipts compare it. Only the copy handed to an English Conversation is
translated, at the edge (``caroline-task`` output and the close-out hint). Unknown
text is returned unchanged.
"""
from __future__ import annotations

import re

EN = {
    # task_ledger.py
    "助理 id 非法": "Invalid assistant id",
    "任务 id 不存在，请重读清单；不得以新建替代更新":
        "The task id does not exist; reread the list. Do not create a new task in place of an update",
    "同名任务不唯一，请使用稳定任务 id": "Several tasks have this title; use the stable task id",
    "找不到任务": "Task not found",
    "标题为空": "The title is empty",
    "intent 非法": "Invalid intent",
    "review 只核对已有证据；请先 progress 登记结果":
        "review only checks existing evidence; record the result with progress first",
    "先声明完成条件再登记证据": "Declare completion conditions before recording evidence",
    "回执对应的任务已删除或属于其他助理，请重读清单":
        "The task for this receipt was deleted or belongs to another assistant; reread the list",
    "回执对应的任务已删除，不得重复创建":
        "The task for this receipt was deleted; do not create it again",
    "recap 不能定义完成条件或登记交付证据":
        "recap cannot define completion conditions or record delivery evidence",
    "recap 只能按稳定 id 补充已有任务；新增和认领由主会话显式处理":
        "recap can only update existing tasks by stable id; the main conversation creates and claims tasks explicitly",
    "任务缺少稳定 id": "The task has no stable id",
    "契约任务由确定性证据核对维护；recap 仅记录日志":
        "Contract tasks are maintained by deterministic evidence checks; recap only writes the log",
    "任务已完成；如需重开，请由用户明确恢复为待办":
        "The task is done; only the user can reopen it as to-do",
    "任务状态由用户调整；recap 仅可凭新的明确完成证据自动关闭":
        "The user changed the task state; recap may close it only with new, explicit completion evidence",
    "recap 只能补充本会话已关联的任务": "recap can only update tasks linked to this conversation",
    "recap 完成任务需要明确结果，且没有未完成步骤或阻碍":
        "recap can complete a task only with an explicit result and no open steps or blockers",
    "任务状态已被其他操作更新，请重读后重试":
        "Another operation updated the task state; reread and try again",
    "契约任务更新需要 revision；请先重读任务":
        "Updating a contract task needs revision; reread the task first",
    "完成条件已固定；不得随进展扩大或缩减验收范围":
        "Completion conditions are fixed; do not widen or narrow the acceptance scope as work progresses",
    "旧任务未启用完成条件；请按原流程核对或显式声明 contract":
        "This older task has no completion conditions; check it the original way or declare a contract explicitly",
    "step_add / step_done 须为列表": "step_add / step_done must be lists",
    "步骤只能由主会话在 create/claim/progress/block/complete 时登记":
        "Steps can only be recorded by the main conversation with create/claim/progress/block/complete",
    "步骤名为空": "The step name is empty",
    "指派只能在 create/claim/progress/block 时进行":
        "Assignment is only possible with create/claim/progress/block",
    "只有主助理可以指派任务": "Only the main assistant can assign tasks",
    # assistant_team.py
    "当前助理没有子助理，无法指派": "This assistant has no sub-assistants to assign to",
    # task_evidence.py
    "contract 只接受 criteria": "contract accepts only criteria",
    "完成条件须为 1–8 项": "Completion conditions must have 1 to 8 items",
    "条件需要 id、kind、summary": "Each condition needs id, kind and summary",
    "条件 id 非法或重复": "Condition id is invalid or duplicated",
    "条件 kind 非法": "Invalid condition kind",
    "试点每项任务只绑定一个代码仓及交付提交":
        "During the pilot each task binds only one repository and delivery commit",
    "evidence 须为 1–8 项": "evidence must have 1 to 8 items",
    "证据字段非法": "Invalid evidence field",
    "证据必须绑定一个未重复的完成条件": "Evidence must bind one completion condition not used before",
    "commit 证据不接受 subject/result；验证结果由系统生成":
        "commit evidence does not accept subject/result; the system produces the verification result",
    "commit 证据需要绝对仓库路径和完整提交 SHA":
        "commit evidence needs an absolute repository path and a full commit SHA",
    "无法验证 Git 提交": "Cannot verify the Git commit",
    "Git 提交不存在或不是 commit 对象": "The Git commit does not exist or is not a commit object",
    "非 commit 证据用 subject 绑定所验证的提交":
        "Non-commit evidence binds the verified commit with subject",
    "非 commit 证据需要 result: passed 或 failed": "Non-commit evidence needs result: passed or failed",
    "subject 必须是完整提交 SHA": "subject must be a full commit SHA",
    "未启用完成条件；按原任务人工收口": "No completion conditions; close the task by hand as before",
    "缺少交付摘要": "Delivery summary missing",
    # tasks.py
    "清单已变(行号越界),请刷新": "The list changed (line out of range); refresh it",
    "清单已变(该行已被改动),请刷新": "The list changed (that line was edited); refresh it",
    "id 非法": "Invalid id",
    # bin/caroline-task
    "无法确定助理；请使用 --domain": "Cannot determine the assistant; use --domain",
    "show 需要 --task-id": "show needs --task-id",
    "任务不存在": "The task does not exist",
    "JSON 文件超过 32KiB": "The JSON file exceeds 32 KiB",
    "待验收": "awaiting acceptance",
    "已提交，待主助理验收；任务保持进行中":
        "Submitted; awaiting the main assistant's acceptance. The task stays in progress",
}

# Field names inside "<name> 必须是非空字符串，最多 <n> 字".
_FIELDS = {"条件 id": "condition id", "条件说明": "condition summary",
           "证据摘要": "evidence summary", "证据引用": "evidence reference"}

_ITEM_PATTERNS = (
    (re.compile(r"^仍有下一步：(.*)$", re.S), lambda m: "Next step still open: " + m.group(1)),
    (re.compile(r"^仍有阻碍：(.*)$", re.S), lambda m: "Blocker still open: " + m.group(1)),
    (re.compile(r"^用户已调整任务，需重新确认交付证据(?:：(.*))?$", re.S),
     lambda m: "The user changed the task; confirm the delivery evidence again"
               + (": " + m.group(1) if m.group(1) else "")),
    (re.compile(r"^还有未完成的步骤：(.*)；先用 --step-done 勾掉$", re.S),
     lambda m: "Steps still open: " + m.group(1).replace("、", ", ") + "; check them off with --step-done first"),
    (re.compile(r"^子助理名称不唯一，请改用会话号：(.*)$", re.S),
     lambda m: "Several sub-assistants have this name; use the session id: " + m.group(1).replace("、", ", ")),
    (re.compile(r"^找不到这个子助理；现有：(.*)$", re.S),
     lambda m: "No such sub-assistant; existing: " + m.group(1).replace("、", ", ")),
    (re.compile(r"^步骤已存在：(.*)$", re.S), lambda m: "Step already exists: " + m.group(1)),
    (re.compile(r"^步骤不存在：(.*)$", re.S), lambda m: "No such step: " + m.group(1)),
    (re.compile(r"^步骤超过 (\d+) 个；.*$", re.S),
     lambda m: "More than " + m.group(1) + " steps; merge steps of one item or split it into separate tasks"),
    (re.compile(r"^([\w.-]+)：验证尚未通过$"), lambda m: m.group(1) + ": verification has not passed"),
    (re.compile(r"^([\w.-]+)：证据未绑定当前交付提交$"),
     lambda m: m.group(1) + ": evidence is not bound to the current delivery commit"),
    (re.compile(r"^([\w.-]+)：缺少(.*)$", re.S), lambda m: m.group(1) + ": missing " + m.group(2)),
    (re.compile(r"^(.+) 必须是非空字符串，最多 (\d+) 字$", re.S),
     lambda m: _FIELDS.get(m.group(1), m.group(1)) + " must be a non-empty string of at most "
               + m.group(2) + " characters"),
)
_UNMET = "未满足完成条件："


def _item(text):
    if text in EN:
        return EN[text]
    for pattern, render in _ITEM_PATTERNS:
        match = pattern.match(text)
        if match:
            return render(match)
    return text


def localize(text, locale) -> str:
    """English copy of a ledger message for an English Conversation."""
    import prompt_locale
    value = str(text if text is not None else "")
    if prompt_locale.normalize(locale) != "en" or not value:
        return value
    if value.startswith(_UNMET):
        return "Completion conditions not met: " + "; ".join(
            _item(part) for part in value[len(_UNMET):].split("；"))
    return _item(value)
