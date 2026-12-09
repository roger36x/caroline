"""memory-engine:可独立使用的记忆引擎。

分层:本包(布局契约、笔记读写、命令纪律、写入与回读拦截规则、项目记忆生成)→
宿主(Caroline 等:注入备忘、流水与任务,接线 recap 与 UI)。

宿主接入面:providers.Host(memos / memos_done / log 注入)+
scheduler.start_background(host)。引擎不 import 任何宿主代码。
设计:docs/knowledge-memory-management.md。
"""
from . import layout, journal, gate, commands, providers, project_memory, scheduler  # noqa: F401

__version__ = "0.1.0"
