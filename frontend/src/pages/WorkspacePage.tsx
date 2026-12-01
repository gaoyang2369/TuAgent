import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { useSearchParams } from "react-router-dom";
import { createPortal } from "react-dom";
import {
  Activity,
  Plus,
  Search,
  SlidersHorizontal,
  PanelRightClose,
  PanelRightOpen,
  Square,
  Send,
  Pencil,
  RotateCcw,
  Trash2,
  Sparkles,
  BookOpen,
  Waves,
  ListTree,
  FileCheck2,
} from "lucide-react";
import { sessionsApi } from "../api/sessions";
import { diagnosesApi } from "../api/diagnoses";
import { telemetryApi } from "../api/telemetry";
import { streamRun } from "../api/sse";
import type { DiagnosisDetail, SessionDetail, Source } from "../api/types";
import {
  Badge,
  Empty,
  ErrorNotice,
  Loading,
  Pagination,
  useAction,
  useAsync,
} from "../components/ui";
import Markdown from "../components/Markdown";
import ToolCallTimeline, {
  historyTools,
  type ToolState,
} from "../components/ToolCallTimeline";
import SessionContext from "../components/SessionContext";
import DiagnosisEvidencePanel from "../components/DiagnosisEvidencePanel";
import TelemetryChartPanel from "../components/TelemetryChartPanel";
import CitationPreview, {
  type CitationTarget,
} from "../components/CitationPreview";
import TraceWaterfallPanel from "../components/TraceWaterfallPanel";
const suggestions = [
  "分析最近 1 小时的跳闸原因",
  "查询 F30002 的手册原因与适用范围",
  "生成设备运行健康报告",
  "对比故障前后的电流与转速变化",
];
export default function WorkspacePage() {
  const [params, setParams] = useSearchParams(),
    selected = params.get("session") || "";
  const [q, setQ] = useState(""),
    [page, setPage] = useState(1),
    [revision, setRevision] = useState(0),
    [running, setRunning] = useState(false);
  const list = useAsync(
    useCallback(() => {
      void revision;
      return sessionsApi.list(q, page);
    }, [q, page, revision]),
  );
  const sources = useAsync(useCallback(() => telemetryApi.sources(), [])),
    action = useAction();
  function select(id: string) {
    if (!running) setParams({ session: id });
  }
  return (
    <>
      <header className="page-header">
        <div>
          <span className="eyebrow">DIAGNOSTIC WORKBENCH</span>
          <h1>诊断工作台</h1>
        </div>
        <div className="header-meta">
          <Badge> SINAMICS G120 </Badge>
          <span>遥测与知识协同分析</span>
        </div>
      </header>
      <div className="workspace">
        <aside className="session-sidebar">
          <div className="session-sidebar-top">
            <button
              className="primary full"
              disabled={action.busy || running}
              onClick={() =>
                void action.run(async () => {
                  const item = await sessionsApi.create();
                  select(item.id);
                  setRevision((v) => v + 1);
                })
              }
            >
              <Plus size={17} />
              新建诊断会话
            </button>
            <div className="search-input">
              <Search size={16} />
              <input
                aria-label="搜索会话"
                placeholder="搜索会话…"
                maxLength={160}
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setPage(1);
                }}
              />
            </div>
          </div>
          <ErrorNotice error={action.error || list.error} />
          <div className="session-list">
            <div className="section-caption">
              最近会话 <span>{list.data?.total || 0}</span>
            </div>
            {list.loading && <Loading />}
            {list.data?.items.map((item) => (
              <button
                disabled={running && item.id !== selected}
                key={item.id}
                className={`session-item ${item.id === selected ? "active" : ""}`}
                onClick={() => select(item.id)}
              >
                <Activity size={17} />
                <div>
                  <strong>{item.title}</strong>
                  <small>
                    {item.message_count} 条消息 ·{" "}
                    {item.total_tokens.toLocaleString()} Token
                  </small>
                </div>
              </button>
            ))}
            {!list.loading && !list.data?.items.length && (
              <Empty title="暂无会话">新建会话，开始设备诊断。</Empty>
            )}
          </div>
          {list.data && list.data.total > 20 && (
            <Pagination
              page={page}
              total={list.data.total}
              onChange={setPage}
            />
          )}
          <div id="session-context" />
          <div className="session-footer">
            <SlidersHorizontal size={16} />
            每个会话独立保存诊断上下文
          </div>
        </aside>
        {selected ? (
          <Conversation
            key={selected}
            id={selected}
            sources={sources.data?.items || []}
            sourcesError={sources.error}
            onRunning={setRunning}
            onChanged={() => setRevision((v) => v + 1)}
            onDeleted={() => {
              setParams({});
              setRevision((v) => v + 1);
            }}
          />
        ) : (
          <div className="workspace-welcome">
            <div className="welcome-symbol">
              <Activity size={42} />
            </div>
            <span className="eyebrow">从一个问题，找到故障的线索</span>
            <h2>你的工业诊断工作空间</h2>
            <p>新建或选择会话，将设备信号、工具分析与手册证据连接起来。</p>
            <div className="welcome-capabilities">
              <span>
                <Waves />
                遥测波形
              </span>
              <span>
                <BookOpen />
                手册溯源
              </span>
              <span>
                <ListTree />
                执行链路
              </span>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
function Conversation({
  id,
  sources,
  sourcesError,
  onRunning,
  onChanged,
  onDeleted,
}: {
  id: string;
  sources: Source[];
  sourcesError: unknown;
  onRunning: (value: boolean) => void;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const detail = useAsync(useCallback(() => sessionsApi.get(id), [id]));
  if (detail.loading)
    return (
      <div className="conversation-loading">
        <Loading />
      </div>
    );
  if (!detail.data || detail.error)
    return (
      <div className="conversation-loading">
        <ErrorNotice error={detail.error} />
        <button onClick={detail.reload}>重新加载</button>
      </div>
    );
  return (
    <ActiveConversation
      initial={detail.data}
      sources={sources}
      sourcesError={sourcesError}
      onRunning={onRunning}
      onChanged={onChanged}
      onDeleted={onDeleted}
    />
  );
}
function ActiveConversation({
  initial,
  sources,
  sourcesError,
  onRunning,
  onChanged,
  onDeleted,
}: {
  initial: SessionDetail;
  sources: Source[];
  sourcesError: unknown;
  onRunning: (value: boolean) => void;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const [session, setSession] = useState(initial),
    [prompt, setPrompt] = useState(""),
    [running, setRunning] = useState(false),
    [activeRun, setActiveRun] = useState<string>(),
    [canContinue, setCanContinue] = useState(
      ["user", "tool_result"].includes(initial.messages.at(-1)?.role || ""),
    );
  const [livePrompt, setLivePrompt] = useState(""),
    [turns, setTurns] = useState<Record<number, string>>({}),
    [tools, setTools] = useState<ToolState[]>([]),
    [tab, setTab] = useState("evidence"),
    [collapsed, setCollapsed] = useState(false),
    [contextOpen, setContextOpen] = useState(true);
  const [recordId, setRecordId] = useState(
      initial.diagnosis_records[0]?.id || "",
    ),
    [revision, setRevision] = useState(0),
    [citation, setCitation] = useState<CitationTarget | null>(null),
    [renaming, setRenaming] = useState(false),
    [title, setTitle] = useState(initial.title);
  const controller = useRef<AbortController | null>(null),
    mounted = useRef(true),
    bottom = useRef<HTMLDivElement>(null),
    action = useAction(),
    [runError, setRunError] = useState<unknown>();
  const diagnosis = useAsync(
    useCallback(
      () =>
        recordId ? diagnosesApi.get(recordId) : Promise.resolve(undefined),
      [recordId],
    ),
  );
  const [liveRecord, setLiveRecord] = useState<DiagnosisDetail>();
  const onRunningRef = useRef(onRunning);
  onRunningRef.current = onRunning;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      controller.current?.abort();
      onRunningRef.current(false);
    };
  }, []);
  useEffect(() => {
    if (running) bottom.current?.scrollIntoView({ block: "nearest" });
  }, [turns, tools, running]);
  useEffect(() => {
    if (!running) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [running]);
  async function run(text: string | null) {
    if (controller.current) return;
    const abort = new AbortController();
    controller.current = abort;
    setRunning(true);
    onRunning(true);
    setRunError(undefined);
    setCanContinue(false);
    setLivePrompt(text || "");
    setTurns({});
    setTools([]);
    setActiveRun(undefined);
    let ended = false;
    try {
      await streamRun(
        session.id,
        text,
        (event) => {
          if (!mounted.current) return;
          const data = event.data;
          switch (event.event) {
            case "run_start":
              setActiveRun(data.run_id);
              break;
            case "text_delta": {
              const d = event.data;
              setTurns((t) => ({
                ...t,
                [d.turn]: (t[d.turn] || "") + d.delta,
              }));
              break;
            }
            case "assistant_tool_calls": {
              const d = event.data;
              setTools((t) => [
                ...t,
                ...d.tool_calls.map((call) => ({
                  ...call,
                  turn: d.turn,
                  runId: d.run_id,
                  state: "pending" as const,
                })),
              ]);
              break;
            }
            case "tool_start": {
              const d = event.data;
              setTools((t) =>
                t.map((call) =>
                  call.id === d.tool_call_id
                    ? { ...call, state: "running" }
                    : call,
                ),
              );
              break;
            }
            case "tool_end": {
              const d = event.data;
              setTools((t) =>
                t.map((call) =>
                  call.id === d.tool_call_id
                    ? {
                        ...call,
                        state: d.is_error ? "error" : "success",
                        duration_ms: d.duration_ms,
                        summary: d.summary,
                        error_code: d.error_code,
                      }
                    : call,
                ),
              );
              break;
            }
            case "diagnosis_record": {
              const d = event.data;
              setLiveRecord({
                ...d.record,
                record_json: d.record,
                id: d.record_id,
                session_id: session.id,
                run_id: d.run_id,
                markdown_report: null,
                primary_code: null,
                created_at: new Date().toISOString(),
              });
              setRecordId(d.record_id);
              setTab("evidence");
              setCollapsed(false);
              break;
            }
            case "run_end":
              ended = true;
              setCanContinue(event.data.can_continue);
              setRevision((v) => v + 1);
              break;
            case "error":
              setRunError(
                new Error(`${event.data.message}（${event.data.code}）`),
              );
              break;
          }
        },
        abort.signal,
      );
      if (!ended)
        throw new Error("连接已断开，运行可能仍在结算。请刷新会话后确认状态。");
      if (text !== null) setPrompt("");
      const updated = await sessionsApi.get(session.id);
      if (mounted.current) {
        setSession(updated);
        setLivePrompt("");
        setTurns({});
        setTools([]);
        setLiveRecord(undefined);
        onChanged();
      }
    } catch (e) {
      if (mounted.current && !abort.signal.aborted) setRunError(e);
    } finally {
      controller.current = null;
      if (mounted.current) {
        setRunning(false);
        onRunning(false);
      }
    }
  }
  const record =
    diagnosis.data?.id === recordId
      ? diagnosis.data
      : liveRecord?.id === recordId
        ? liveRecord
        : undefined;
  const restored = historyTools(session.messages);
  function submit(e: FormEvent) {
    e.preventDefault();
    if (prompt.trim()) void run(prompt.trim());
  }
  return (
    <div
      className={`conversation-area ${collapsed ? "evidence-collapsed" : ""}`}
    >
      <div className="chat-column">
        <div className="chat-header">
          <div>
            <h2>{session.title}</h2>
            <small>
              {session.default_source || "待指定设备源"} ·{" "}
              {session.manual_scope === "all"
                ? "全部可见手册"
                : session.manual_scope === "global"
                  ? "全局手册"
                  : "私有手册"}
            </small>
          </div>
          <div className="icon-actions">
            <button
              title="诊断上下文"
              aria-label="诊断上下文"
              onClick={() => setContextOpen(!contextOpen)}
            >
              <SlidersHorizontal size={17} />
            </button>
            <button
              title="重命名会话"
              aria-label="重命名会话"
              disabled={running || action.busy}
              onClick={() => setRenaming(!renaming)}
            >
              <Pencil size={16} />
            </button>
            <button
              title="重置会话"
              aria-label="重置会话"
              disabled={running || action.busy}
              onClick={() => {
                if (confirm("清空当前会话消息？已归档报告和 Trace 会保留。"))
                  void action.run(async () => {
                    await sessionsApi.reset(session.id);
                    setSession(await sessionsApi.get(session.id));
                    setCanContinue(false);
                    onChanged();
                  });
              }}
            >
              <RotateCcw size={16} />
            </button>
            <button
              title="归档会话"
              aria-label="归档会话"
              disabled={running || action.busy}
              onClick={() => {
                if (confirm("归档此会话？报告和运行记录会保留。"))
                  void action.run(async () => {
                    await sessionsApi.delete(session.id);
                    onDeleted();
                  });
              }}
            >
              <Trash2 size={16} />
            </button>
            <button
              aria-label={collapsed ? "展开证据面板" : "折叠证据面板"}
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? (
                <PanelRightOpen size={18} />
              ) : (
                <PanelRightClose size={18} />
              )}
            </button>
          </div>
        </div>
        {renaming && (
          <form
            className="rename-form"
            onSubmit={(e) => {
              e.preventDefault();
              void action.run(async () => {
                const changed = await sessionsApi.update(session.id, {
                  title: title.trim(),
                });
                setSession((s) => ({ ...s, ...changed }));
                setRenaming(false);
                onChanged();
              });
            }}
          >
            <input
              aria-label="会话标题"
              maxLength={160}
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <button disabled={action.busy} className="primary">
              保存
            </button>
          </form>
        )}
        {contextOpen &&
          document.getElementById("session-context") &&
          createPortal(
            <div className="context-drawer">
              <ErrorNotice error={sourcesError} />
              <SessionContext
                session={session}
                sources={sources}
                disabled={running || action.busy}
                onChange={(changes) =>
                  void action.run(async () => {
                    const changed = await sessionsApi.update(
                      session.id,
                      changes,
                    );
                    setSession((s) => ({ ...s, ...changed }));
                    onChanged();
                  })
                }
              />
            </div>,
            document.getElementById("session-context")!,
          )}
        <ErrorNotice error={action.error} />
        <div className="chat-messages">
          {!session.messages.length && !livePrompt && (
            <div className="chat-empty">
              <span className="assistant-symbol">
                <Sparkles size={26} />
              </span>
              <h2>从设备现象开始诊断</h2>
              <p>描述故障、指定时间窗，或从以下问题开始。</p>
              <div className="suggestions">
                {suggestions.map((text) => (
                  <button
                    key={text}
                    disabled={running}
                    onClick={() => setPrompt(text)}
                  >
                    {text}
                  </button>
                ))}
              </div>
            </div>
          )}
          {session.messages
            .filter((m) => m.role !== "tool_result" && m.role !== "system")
            .map((message) => (
              <article className={`message ${message.role}`} key={message.id}>
                <div className="message-label">
                  {message.role === "user" ? "你" : "TuAgent"}
                  <small>
                    {message.role === "user" ? "工程师" : "诊断助手"}
                  </small>
                </div>
                {message.content && <Markdown>{message.content}</Markdown>}
                {message.tool_calls_json?.length ? (
                  <ToolCallTimeline
                    tools={restored.filter(
                      (t) =>
                        t.runId === message.run_id &&
                        message.tool_calls_json!.some(
                          (call) => call.id === t.id,
                        ),
                    )}
                  />
                ) : null}
              </article>
            ))}
          {livePrompt && (
            <article className="message user">
              <div className="message-label">你</div>
              <Markdown>{livePrompt}</Markdown>
            </article>
          )}
          {Array.from(
            new Set([
              ...Object.keys(turns).map(Number),
              ...tools.map((t) => t.turn),
            ]),
          )
            .sort((a, b) => a - b)
            .map((turn) => (
              <article className="message assistant" key={turn}>
                <div className="message-label">
                  TuAgent <small>Turn {turn}</small>
                </div>
                {turns[turn] && <Markdown>{turns[turn]}</Markdown>}
                <ToolCallTimeline
                  tools={tools.filter((t) => t.turn === turn)}
                />
              </article>
            ))}
          {running && <Loading text="诊断正在进行…" />}
          <ErrorNotice error={runError} />
          {!running && !!runError && (
            <button
              onClick={() =>
                void action.run(async () => {
                  const updated = await sessionsApi.get(session.id);
                  setSession(updated);
                  setLivePrompt("");
                  setTurns({});
                  setTools([]);
                  setCanContinue(
                    ["user", "tool_result"].includes(
                      updated.messages.at(-1)?.role || "",
                    ),
                  );
                  setRunError(undefined);
                  onChanged();
                })
              }
            >
              刷新会话结算状态
            </button>
          )}
          {canContinue && !running && (
            <button className="continue-button" onClick={() => void run(null)}>
              继续生成
            </button>
          )}
          <div ref={bottom} />
        </div>
        <form className="composer" onSubmit={submit}>
          <textarea
            aria-label="诊断问题"
            placeholder="描述设备现象，或输入故障代码…"
            value={prompt}
            disabled={running}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                if (!running && prompt.trim()) void run(prompt.trim());
              }
            }}
          />
          <div className="composer-bottom">
            <small>Enter 发送 · Shift + Enter 换行</small>
            {running ? (
              <button
                type="button"
                className="stop-button"
                disabled={!activeRun || action.busy}
                onClick={() =>
                  void action.run(async () => {
                    await sessionsApi.abort(activeRun!);
                  })
                }
              >
                <Square size={15} />
                停止生成
              </button>
            ) : (
              <button
                className="primary"
                disabled={!prompt.trim() || action.busy}
              >
                <Send size={16} />
                开始诊断
              </button>
            )}
          </div>
        </form>
        <p className="chat-footnote">
          诊断结论基于当前证据，现场操作请遵循设备安全规程。
        </p>
      </div>
      {!collapsed && (
        <aside className="evidence-column">
          <div className="evidence-title">
            <FileCheck2 size={18} />
            <strong>证据与分析</strong>
            <Badge>可追溯</Badge>
          </div>
          <div className="evidence-tabs" role="tablist" aria-label="证据与分析">
            {[
              ["evidence", "证据", FileCheck2],
              ["telemetry", "波形", Waves],
              ["pdf", "原文", BookOpen],
              ["trace", "链路", ListTree],
            ].map(([key, label, Icon]) => {
              const TabIcon = Icon as typeof Waves;
              return (
                <button
                  role="tab"
                  aria-selected={tab === key}
                  key={String(key)}
                  className={tab === key ? "active" : ""}
                  onClick={() => setTab(String(key))}
                >
                  <TabIcon size={16} />
                  {String(label)}
                </button>
              );
            })}
          </div>
          <div className="evidence-body" role="tabpanel">
            {tab === "evidence" && (
              <>
                <div className="record-selector">
                  <select
                    aria-label="选择诊断记录"
                    value={recordId}
                    onChange={(e) => setRecordId(e.target.value)}
                  >
                    <option value="">选择诊断记录</option>
                    {session.diagnosis_records.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.title}
                      </option>
                    ))}
                    {liveRecord &&
                      !session.diagnosis_records.some(
                        (r) => r.id === liveRecord.id,
                      ) && (
                        <option value={liveRecord.id}>
                          {liveRecord.title}
                        </option>
                      )}
                  </select>
                </div>
                <ErrorNotice error={diagnosis.error} />
                {diagnosis.loading && !record ? (
                  <Loading />
                ) : (
                  <DiagnosisEvidencePanel
                    diagnosis={record}
                    onCitation={(document_number, edition, pdf_page) => {
                      setCitation({ document_number, edition, pdf_page });
                      setTab("pdf");
                    }}
                  />
                )}
              </>
            )}
            {tab === "telemetry" && (
              <TelemetryChartPanel session={session} diagnosis={record} />
            )}{" "}
            {tab === "pdf" && <CitationPreview target={citation} />}{" "}
            {tab === "trace" && (
              <TraceWaterfallPanel
                sessionId={session.id}
                runId={running ? undefined : activeRun}
                revision={revision}
              />
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
