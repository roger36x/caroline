"""Caroline → memory-engine 的宿主适配层:把 Caroline 侧候选与运行信息注入引擎 Host。

- memos:备忘候选(memory_inputs.collect_candidates;notepad / TASKS 是 Caroline 数据,引擎不认识)
- log:deskcfg.log(统一 [模块] 前缀,进日志悬浮窗)

- events / tasks:流水(event_store)与任务账本当前状态,底图重建的输入

会话流水由各引擎适配器的 recap 路径写入 event_store,不再经 Host 注入离线会话源。

引擎不 import Caroline;依赖方向单向(Caroline → engine)。
deskcfg 在 import 时读 sys.argv(ui_server 进程形状),故本模块也只能惰性构造。
"""
import os


def events_of(ws):
    """本助理的全部流水行。读取失败向上抛：底图重建把它当作输入错误，不当作“没有新流水”。"""
    import event_store
    from deskcfg import DATA_HOME
    return [row for row in event_store.scan(DATA_HOME) if row.get("workflow") == ws]


def tasks_of(ws):
    """任务账本的当前状态：``[{t, title, state, done, next, blocker, steps}]``。"""
    import task_ledger
    import tasks
    from deskcfg import REPO_ROOT, DATA_HOME
    path = tasks.tasks_md_path(ws, REPO_ROOT)
    if not path:
        return []
    out = []
    for item in task_ledger.enrich(DATA_HOME, ws, tasks.tasks_summary(path)).get("items") or []:
        ledger = item.get("ledger") if isinstance(item.get("ledger"), dict) else {}
        steps = tasks.task_steps(item)
        out.append({
            "t": item.get("t") or "", "title": item.get("title") or "",
            "state": item.get("state") or "", "done": ledger.get("done") or "",
            "next": ledger.get("next") or "", "blocker": ledger.get("blocker") or "",
            "steps": "%d/%d" % (sum(1 for s in steps if s.get("done")), len(steps)) if steps else ""})
    return out


def events_stamp():
    """流水文件最近一次写入的时间；没有流水时为 0。调度器据此判断是否有新记录，不读内容。"""
    import event_store
    from deskcfg import DATA_HOME
    latest = 0.0
    try:
        with os.scandir(event_store.root(DATA_HOME)) as entries:
            for entry in entries:
                if entry.name.endswith(".jsonl"):
                    latest = max(latest, entry.stat().st_mtime)
    except OSError:
        return 0.0
    return latest


def project_view(ws):
    """页面、右栏和接口共用的项目记忆视图；没有底图时返回 None。"""
    from memory_engine import project_memory
    from memory_store import _memory_root
    return project_memory.read_view(_memory_root(), ws, events=events_of, tasks=tasks_of)


def build_host():
    from deskcfg import REPO_ROOT, DATA_HOME, log
    from memory_engine.providers import Host
    from memory_store import _memory_root

    def _memos():
        import memory_inputs
        return memory_inputs.collect_candidates(REPO_ROOT) if memory_inputs.enabled() else {}

    def _memos_done(ws, memos):
        import memory_inputs
        memory_inputs.mark_done(REPO_ROOT, ws, memos)

    def _workspace_context(ws):
        import domains
        entry = domains._domain_entry(ws) or {}
        runtime_dir = os.path.join(REPO_ROOT, "domains", ws)
        repos = [item.get("dir") for item in domains._repo_items(ws) if item.get("dir")]
        return {
            "description": entry.get("desc") or "",
            "workspace_dir": runtime_dir if os.path.isdir(runtime_dir) else "",
            "repos": repos,
        }

    def _record_usage(kind, model, usage, outcome, engine="pi"):
        from usage_stats import record_sidecar
        record_sidecar(DATA_HOME, kind, engine=engine, model=model, usage=usage, outcome=outcome)

    import memory_targets
    return Host(
        text_target=memory_targets.resolve,
        text_generate=memory_targets.generate,
        repo_root=REPO_ROOT,
        mem_root=_memory_root(),
        knowledge_root=os.path.join(REPO_ROOT, "knowledge"),
        memos=_memos,
        memos_done=_memos_done,
        events=events_of,
        events_stamp=events_stamp,
        tasks=tasks_of,
        workspace_context=_workspace_context,
        record_usage=_record_usage,
        log=log,
    )
