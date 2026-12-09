/** Caroline 在 Pi RPC 模式下的唯一显式扩展。
 *
 * Pi 本身没有沙箱或权限系统；tool_call hook 是执行前的 fail-closed 闸。RPC 侧把 confirm
 * 转成 extension_ui_request，Caroline 收到人的决定后再回 extension_ui_response。
 */
import { existsSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, isAbsolute, resolve } from "node:path";
import {
	getDocsPath,
	getExamplesPath,
	getReadmePath,
	type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";

// This credential belonged to the retired Volcengine adapter. Remove stale local config
// before any model-visible tool can spawn a child process.
delete process.env.VOLCENGINE_WEB_SEARCH_API_KEY;

const SAFE_READ = new Set(["read", "grep", "find", "ls", "ask_question", "web_search", "web_fetch"]);
const SAFE_EDIT = new Set(["edit", "write"]);
const PREFIX = "CAROLINE_PERMISSION:";
// Text below reaches the model. Caroline sets the Conversation language for this process.
const EN = process.env.CAROLINE_PROMPT_LOCALE === "en";
const L = (zh: string, en: string): string => (EN ? en : zh);
// 与 memory_engine.gate.PATTERN_JS 同源；测试用 check_js_sync() 防止两侧漂移。
const MEM_BLOCK = /(^|\/)\.memory\/(_sealed|[\w.-]+\/(sot|shared)|local\/(private|shared))(\/|$)|(^|\/)memory\/(private|shared)(\/|$)/;
const MEM_MSG = L(
	"拒绝：_sealed 与已退役的 <工作流>/sot 不能直接写或编辑。" +
		"_sealed 条目请使用 memory skill 的 mem_add.py --tier sealed / mem_update.py。",
	"Denied: _sealed and the retired <workspace>/sot cannot be written or edited directly. " +
		"For a _sealed entry use mem_add.py --tier sealed / mem_update.py from the memory skill.",
);
// 与 memory_engine.gate.JOURNAL_PATTERN 等价：受管主会话只能请求 recap，不能直接写 journal。
const JOURNAL_BLOCK = /(^|\/)\.memory\/[^/]+\/(journal|s0)(\/|$)/;
const JOURNAL_MSG = L(
	"拒绝：受管 Caroline 主会话不能直接写 journal，也不能自己提供日志摘要。" +
		"需要立即留存时运行 python .claude/skills/journal/scripts/journal_append.py --request。",
	"Denied: a managed Caroline main conversation cannot write the journal directly or supply " +
		"its own log summary. To save something immediately, run python " +
		".claude/skills/journal/scripts/journal_append.py --request.",
);
// 归档回读规则与 memory_engine.gate 的 SNAPSHOT_PATTERN_JS / ARCHIVE_PATTERN_JS 同源；
// 测试用 check_js_snapshot_sync() 防止两侧漂移。
const SNAPSHOT_BLOCK = new RegExp("(^|\\/)adapter\\/.*\\/request-contexts(\\/|$)|(^|\\/)live-request-context-[^\\/]*\\.txt$");
const ARCHIVE_BLOCK = new RegExp("(^|\\/)adapter\\/.*\\/(tool-results|tool-inputs|rounds|messages)(\\/|$)");
const ARCHIVE_BULK_BYTES = 32 * 1024;
const SNAPSHOT_PREFIX = "live-request-context-";
const SNAPSHOT_MSG = L(
	"拒绝：请求快照是某次请求的完整模型输入，不是任务状态文件，回读不提供新信息，还会逐轮放大上下文。" +
		"恢复进度请查任务账本（caroline-task list）、代码 diff 与测试结果。",
	"Denied: a request snapshot is the full model input of one request, not a task state file. " +
		"Reading it back adds nothing and grows the context turn after turn. To recover progress, " +
		"check the task ledger (caroline-task list), the code diff and test results.",
);
const archiveMsg = (path: string, size: number): string => L(
	`拒绝：整份读回 adapter 归档 ${path}（${size} 字节）会二次进入上下文并被再次归档。请用 grep 定位关键行，或带 offset/limit 读取指定区间。`,
	`Denied: reading back the whole adapter archive ${path} (${size} bytes) would enter the context again and be archived again. Use grep to locate the key lines, or read a range with offset/limit.`,
);
const KN_CACHE = new Set(["cache", "deepwiki", "alert-rules", "coverage", "__pycache__", "temp", "staging"]);
const KN_EXEMPT = new Set(["INDEX.md", "KB-INDEX.md", "index.md", "README.md", "access-gaps.md"]);
const KN_RE = /(?:^|\/)knowledge\/(.+)$/;
const SH_WRITE_RE = /(?:>>?|\btee\b|\bsed\b[^|;&\n]*?-[a-z]*i[a-z]*|\bcp\b|\bmv\b|\bdd\b[^|;&\n]*?\bof=)[\s=]*(['"]?)([^\s"'|;&>()]+)\1/g;
// 读类命令的操作数解析与 memory_engine.gate.shell_read_operands 同一套规则：取出全部操作数，
// 选项的独立取值（head -n 5 的 5）也算操作数，它不指向归档，判定时自然落空。
const READ_CMD_RE = /(?<![\w.-])(cat|head|tail|less|more|bat|nl|xxd|od)(?=\s)([^|;&\n()]*)/g;
// 整份读回只认会吐出全文的命令；head/tail/less 自带截断。
const BULK_READ_CMDS = new Set(["cat", "bat", "nl", "xxd", "od"]);
// 带长度上限的读法（xxd -l 64 / od -N 64）是定位读，不算整份读回。
const BULK_LIMIT_FLAGS: Record<string, string[]> = { xxd: ["-l", "-len"], od: ["-N"] };
const SH_TOKEN_RE = /"([^"]*)"|'([^']*)'|(\S+)/g;
const SH_STDIN_RE = /<\s*(["']?)([^\s"'|;&<>()]+)\1/g;

export function shellReadOperands(command: string, bulk = false): string[] {
	const out: string[] = [];
	for (const match of command.matchAll(READ_CMD_RE)) {
		const name = match[1];
		if (bulk && !BULK_READ_CMDS.has(name)) continue;
		const operands: string[] = [];
		let limited = false;
		let skipNext = false;
		let optionsDone = false;
		for (const token of (match[2] || "").matchAll(SH_TOKEN_RE)) {
			const quoted = token[1] !== undefined || token[2] !== undefined;
			const word = token[1] ?? token[2] ?? token[3] ?? "";
			if (skipNext) {
				skipNext = false;
				continue;
			}
			if (!quoted && /^\d*[<>]/.test(word)) {
				// `> out`、`2>` 后面的词是重定向目标；`>out` 连写时没有后续词要跳过。
				skipNext = word.replace(/^\d*[<>]+&?/, "") === "";
				continue;
			}
			if (!quoted && !optionsDone && word.startsWith("-") && word !== "-") {
				if (word === "--") optionsDone = true;
				else if ((BULK_LIMIT_FLAGS[name] || []).some(
					(flag) => word === flag || (flag.length === 2 && word.startsWith(flag)),
				)) limited = true;
				continue;
			}
			if (word) operands.push(word);
		}
		if (!(bulk && limited)) out.push(...operands);
	}
	return out;
}

function knowledgeWriteBlocked(path: string): boolean {
	if (path.includes("/imports/")) return false;
	const match = KN_RE.exec(path);
	if (!match) return false;
	const parts = match[1].split("/");
	const base = parts.at(-1) || "";
	if (!base.endsWith(".md") || KN_EXEMPT.has(base)) return false;
	return !parts.slice(0, -1).some((part) => KN_CACHE.has(part) || part.startsWith("."));
}

/** 读操作数展开成待判定的路径：补全相对路径，并附上符号链接解析后的真实路径。 */
function readTargets(value: string, cwd: string): string[] {
	if (!value) return [];
	let raw = value.startsWith("~") ? homedir() + value.slice(1) : value;
	if (!isAbsolute(raw)) raw = resolve(cwd || process.cwd(), raw);
	const out = [raw.replace(/\\/g, "/")];
	try {
		const real = realpathSync(raw).replace(/\\/g, "/");
		if (real !== out[0]) out.push(real);
	} catch {
		// 路径不存在或含通配符时只按字面判定
	}
	return out;
}

function snapshotBlocked(value: string, cwd: string): boolean {
	return readTargets(value, cwd).some(
		(path) => SNAPSHOT_BLOCK.test(path) || basename(path).startsWith(SNAPSHOT_PREFIX),
	);
}

function archiveBulkBlocked(value: string, cwd: string): number | undefined {
	for (const path of readTargets(value, cwd)) {
		if (!ARCHIVE_BLOCK.test(path) || !existsSync(path)) continue;
		try {
			const size = statSync(path).size;
			if (size > ARCHIVE_BULK_BYTES) return size;
		} catch {
			// 取不到大小就放行
		}
	}
	return undefined;
}

function writeBlocked(path: string, cwd: string): string | undefined {
	const full = (isAbsolute(path) ? path : resolve(cwd || process.cwd(), path)).replace(/\\/g, "/");
	if (process.env.CAROLINE_RECAP_REQUEST_PATH && JOURNAL_BLOCK.test(full)) return JOURNAL_MSG;
	if (MEM_BLOCK.test(full)) return MEM_MSG;
	if (knowledgeWriteBlocked(full)) {
		return L("拒绝写入已退役的 knowledge 目录：该目录不再接受新内容。", "Denied: the knowledge directory is retired and no longer accepts new content.");
	}
	return undefined;
}

export function protectedReason(tool: string, input: Record<string, unknown>, cwd = ""): string | undefined {
	const path = String(input.path || input.filePath || input.file || input.filename || "");
	if (tool === "read" && path) {
		if (snapshotBlocked(path, cwd)) return SNAPSHOT_MSG;
		if (!(input.offset || input.limit)) {
			const size = archiveBulkBlocked(path, cwd);
			if (size !== undefined) return archiveMsg(path, size);
		}
	}
	if (SAFE_EDIT.has(tool) && path) {
		const blocked = writeBlocked(path, cwd);
		if (blocked) return blocked;
	}
	if (tool !== "bash") return undefined;
	const command = String(input.command || "");
	for (const match of command.matchAll(SH_WRITE_RE)) {
		const blocked = writeBlocked(match[2] || "", cwd);
		if (blocked) return blocked;
	}
	const reads = [
		...shellReadOperands(command),
		...[...command.matchAll(SH_STDIN_RE)].map((match) => match[2] || ""),
	];
	for (const value of reads) {
		if (snapshotBlocked(value, cwd)) return SNAPSHOT_MSG;
	}
	for (const value of shellReadOperands(command, true)) {
		const size = archiveBulkBlocked(value, cwd);
		if (size !== undefined) return archiveMsg(value, size);
	}
	return undefined;
}

export default function (pi: ExtensionAPI) {
	pi.on("before_agent_start", (event, ctx) => {
		event.systemPromptOptions.sections.docs = [
			L("仅在用户询问 Pi 本身、SDK、扩展、主题、技能或 TUI 时读取：", "Read only when the user asks about Pi itself, its SDK, extensions, themes, skills or TUI:"),
			`- ${getReadmePath()}`,
			`- ${getDocsPath()}`,
			`- ${getExamplesPath()}`,
			L("实现前读完相关 Markdown 及其引用。", "Before implementing, read the relevant Markdown files and the files they reference."),
		].join("\n");
		return undefined;
	});
	pi.on("tool_call", async (event, ctx) => {
		// recap 支线沿用主回合的工具定义以命中提示缓存，但不允许执行任何工具，
		// 包括只读工具。宿主在收到第一条助手完成帧后就结束进程。
		if (process.env.CAROLINE_PI_RECAP === "1") {
			return { block: true, reason: L("recap 隔离支线禁止调用工具", "Tools are disabled in the isolated recap thread") };
		}
		const input = (event.input || {}) as Record<string, unknown>;
		const protectedBlock = protectedReason(event.toolName, input, ctx.cwd || "");
		if (protectedBlock) return { block: true, reason: protectedBlock };
		const mode = process.env.CAROLINE_PI_PERMISSION_MODE || "default";
		if (mode === "bypassPermissions" || SAFE_READ.has(event.toolName)) return undefined;
		if (mode === "acceptEdits" && SAFE_EDIT.has(event.toolName)) return undefined;
		if (!ctx.hasUI) {
			return { block: true, reason: L("Caroline 权限界面不可用，已安全拒绝", "The Caroline approval interface is unavailable; denied for safety") };
		}
		const confirmed = await ctx.ui.confirm(
			PREFIX + event.toolName,
			JSON.stringify({ tool: event.toolName, input }),
			{ timeout: 300_000, signal: ctx.signal },
		);
		if (!confirmed) {
			return { block: true, reason: L("用户在 Caroline 拒绝了该操作", "The user denied this operation in Caroline") };
		}
		return undefined;
	});
}
