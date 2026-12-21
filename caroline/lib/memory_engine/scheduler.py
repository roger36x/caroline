"""记忆引擎调度：定期刷新项目记忆（底图），并写运行状态。

会话自动采集不在本调度器里做:Caroline 引擎适配器在回合收尾后用 recap 写入流水。
旧版离线扫描会话文件并写 `[capture]` 指针的链路已于 2026-08-28 退役；两轴 GC 分析与
经 journal 的候选通知随 curator 下线停用（规划第二阶段），本模块不再调用任何 curator 命令。

可观测契约:tick 成功刷 last-run 清 last-error;失败写 last-error(带栈)
且按 RETRY 短间隔重试;首轮延后 START_GRACE 避宿主启动期竞态;status() 一条命令查死活。

有新流水时提前整理:宿主注入 ``Host.events_stamp`` 后,调度线程在两轮之间每 POLL 秒看一次
流水文件的写入时间(只看时间,不读内容)。写入停了 EVENT_QUIET 秒,或从第一条新记录算起已过
EVENT_MAX_WAIT 秒,就提前跑一轮;没有新流水时不提前,也不调用模型。同一助理两次整理之间的
最小间隔仍由 project_memory.MIN_GAP_S 保证。

env(MEMORY_ENGINE_* 优先,CAROLINE_* 兼容):DREAM=off 关;DREAM_INTERVAL 秒(默认 1800);
EVENT_TRIGGER=off 关闭提前整理,只按固定间隔。
"""
import os
import threading
import time
from datetime import datetime

from . import layout, project_memory
from .project_memory import env_get

START_GRACE = 90     # 首轮延后(秒):宿主启动期可能在做布局迁移/供给,即刻 tick 会竞态失败
RETRY = 300          # tick 失败后的重试间隔(秒)
POLL = 20            # 两轮之间查看流水写入时间的间隔(秒)
EVENT_QUIET = 60     # 流水停止写入这么久后提前整理(秒)
EVENT_MAX_WAIT = 300  # 流水持续写入时,从第一条新记录起最迟这么久整理一次(秒)


def _dream_dir(mem_root):
    d = layout.state_dir(mem_root, "dream")
    os.makedirs(d, exist_ok=True)
    return d


def tick(host, verbose=False):
    """跑一轮：刷新项目记忆并写运行状态。返回待人审的候选数，现恒为 0。

    两轴 GC 分析和经 journal 的候选通知随 curator 下线停用；``candidates=0`` 保留在
    last-run 中，供 ``agents_status`` 按原格式读取。
    """
    engine_line = project_memory.refresh(host)
    # 还没有登记过事项的底图在这里登记一次,不必等下一次重写;只读正文,不调用模型。
    seeded = project_memory.seed_claims(host.mem_root)

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"# dreaming 报告 {stamp}", "",
             "> 记忆引擎维护每个工作区的一份当前项目模型（底图）。",
             "",
             "## 自动采集(recap)",
             "- 回合收尾后由引擎适配器写入流水；记忆引擎按游标读入新增流水并整篇重写项目模型",
             f"- {engine_line}"]
    if seeded:
        lines.append(f"- 首次登记事项：{seeded} 个工作区")
    state = project_memory.load_state(project_memory.state_path(host.mem_root))
    lines += ["", "## 项目记忆"]
    try:
        pending = project_memory.candidates(host, state=state)
        if pending:
            lines.append("- 待刷新：" + "、".join(ws for ws, _ in pending))
        else:
            lines.append("- 全部工作区已是最新")
    except (OSError, ValueError) as exc:
        lines.append(f"- 输入读取失败：{str(exc)[:200]}")
    total = 0
    dd = _dream_dir(host.mem_root)
    with open(os.path.join(dd, "latest.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(dd, "last-run"), "w", encoding="utf-8") as f:
        f.write(f"{int(time.time())} candidates={total}\n")
    err_p = os.path.join(dd, "last-error")
    if os.path.exists(err_p):
        try:
            os.remove(err_p)   # 本轮成功,清旧失败痕:last-error 只表示「最近一轮失败」
        except OSError:
            pass
    if verbose:
        print("\n".join(lines))
        print(f"\n报告 {os.path.join(dd, 'latest.md')}")
    return total


def record_error(host, exc):
    """tick 失败落痕:.curator/dream/last-error(时间 + 栈)。"""
    import traceback
    msg = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {type(exc).__name__}: {exc}\n{traceback.format_exc()}"
    try:
        with open(os.path.join(_dream_dir(host.mem_root), "last-error"), "w", encoding="utf-8") as f:
            f.write(msg)
    except Exception:
        host.log("dreaming", f"tick 失败(无处落痕):{msg}")


def event_trigger_enabled():
    return env_get("EVENT_TRIGGER").lower() not in ("off", "0", "false")


def wait_for_next(host, wait, seen, sleep=time.sleep, clock=time.time):
    """等到下一轮。返回 ``(原因, 最新的流水写入时间)``,原因取 ``interval`` 或 ``events``。

    ``seen`` 是上一轮开始前的流水写入时间。读取写入时间失败时不提前,只按固定间隔。
    """
    stamp_of = getattr(host, "events_stamp", None)
    if not callable(stamp_of) or not event_trigger_enabled():
        sleep(wait)
        return "interval", seen
    deadline, first = clock() + wait, None
    while True:
        now = clock()
        if now >= deadline:
            return "interval", seen
        try:
            stamp = float(stamp_of() or 0)
        except Exception:
            stamp = seen
        if stamp > seen:
            first = first if first is not None else now
            if now - stamp >= EVENT_QUIET or now - first >= EVENT_MAX_WAIT:
                return "events", stamp
        sleep(min(POLL, max(1, deadline - now)))


def _stamp(host):
    stamp_of = getattr(host, "events_stamp", None)
    try:
        return float(stamp_of() or 0) if callable(stamp_of) else 0.0
    except Exception:
        return 0.0


def interval():
    try:
        return max(300, int(env_get("DREAM_INTERVAL", "1800")))
    except ValueError:
        return 1800


def enabled():
    return env_get("DREAM").lower() not in ("off", "0", "false")


def start_background(host, guard=None):
    """宿主调用:daemon 线程按间隔 tick。首轮延后 START_GRACE 秒(避开宿主启动期竞态),
    之后每轮成功等正常间隔、失败落 last-error 并按 RETRY 短间隔重试。"""
    if not enabled():
        return None
    def loop():
        time.sleep(START_GRACE)
        while True:
            seen = _stamp(host)
            try:
                if guard:
                    with guard() as admitted:
                        if admitted:
                            tick(host)
                else:
                    tick(host)
                wait = interval()
            except Exception as e:
                record_error(host, e)
                wait = min(RETRY, interval())
                # 失败后只按重试间隔再试,不因为同一批流水反复提前。
                time.sleep(wait)
                continue
            wait_for_next(host, wait, seen)
    t = threading.Thread(target=loop, name="memory-dreaming", daemon=True)
    t.start()
    host.log("dreaming", f"调度器已启动(间隔 {interval()}s,首轮 {START_GRACE}s 后)")
    return t


def status_lines(host):
    """「调度器在不在工作」:上次 tick 时间/候选数/是否超期、最近失败、报告位置。"""
    dd = layout.state_dir(host.mem_root, "dream")
    out = [f"开关:{'on' if enabled() else 'off(MEMORY_ENGINE_DREAM/CAROLINE_DREAM)'};间隔 {interval()}s"]
    lr = os.path.join(dd, "last-run")
    if os.path.isfile(lr):
        with open(lr, encoding="utf-8") as f:
            parts = f.read().split()
        ts = int(parts[0])
        age = int(time.time()) - ts
        stale = age > interval() * 2
        out.append(f"上次 tick:{datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M')}({age // 60} 分钟前,"
                   f"{'超期,线程可能没在跑' if stale else '正常'});{' '.join(parts[1:])}")
    else:
        out.append("上次 tick:无记录(从未成功跑过)")
    le = os.path.join(dd, "last-error")
    if os.path.isfile(le):
        with open(le, encoding="utf-8") as f:
            head = f.read().strip().splitlines()
        out.append(f"最近失败:{head[0] if head else '(空)'}(全文 {le})")
    else:
        out.append("最近失败:无")
    rep = os.path.join(dd, "latest.md")
    out.append(f"报告:{rep if os.path.isfile(rep) else '(尚无)'}")
    return out
