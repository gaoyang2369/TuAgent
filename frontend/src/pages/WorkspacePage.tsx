import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  Plus,
  Search,
  PanelLeftClose,
  PanelLeftOpen,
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
  FileCheck2,
} from "lucide-react";
import { sessionsApi } from "../api/sessions";
import { diagnosesApi } from "../api/diagnoses";
import { telemetryApi } from "../api/telemetry";
import { streamRun } from "../api/sse";
import type { DiagnosisDetail, SessionDetail, Source } from "../api/types";
import {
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
import LiveAnalysisPanel from "../components/LiveAnalysisPanel";
import { ActionMenu, ResizablePane } from "../components/primitives";
import { extractLiveEvidence } from "../lib/liveEvidence";
import TelemetryChartPanel from "../components/TelemetryChartPanel";
import CitationPreview, {
  type CitationTarget,
} from "../components/CitationPreview";
const suggestions = [
  "分析最近 1 小时的跳闸原因",
  "查询 F30002 的手册原因与适用范围",
  "生成设备运行健康报告",
  "对比故障前后的电流与转速变化",
];
export default function WorkspacePage() {
  const [params, setParams] = useSearchParams(),
    selected = params.get("session") || "";
  const [sidebarOpen, setSidebarOpen] = useState(() => !selected || window.innerWidth >= 1440);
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
    if (!running) {
      setParams({ session: id });
      if (window.innerWidth < 1440) setSidebarOpen(false);
    }
  }
  function createSession() {
    void action.run(async () => {
      const item = await sessionsApi.create();
      select(item.id);
      setRevision((v) => v + 1);
    });
  }
  const showSidebar = sidebarOpen || !selected;
  return (
      <div className={`workspace ${showSidebar ? "sessions-open" : ""}`}>
        {showSidebar && <aside className="session-sidebar" aria-label="会话列表">
          <div className="session-sidebar-top">
            <button
              className="primary full"
              disabled={action.busy || running}
              onClick={createSession}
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
        </aside>}
        {selected ? (
          <Conversation
            key={selected}
            id={selected}
            sidebarOpen={sidebarOpen}
            onToggleSidebar={() => setSidebarOpen((value) => !value)}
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
            <h1>诊断工作台</h1>
            <p>选择或新建会话，开始设备信号与手册分析</p>
            <button className="primary" disabled={action.busy} onClick={createSession}><Plus size={16} />新建诊断会话</button>
          </div>
        )}
      </div>
  );
}
function Conversation({
  id,
  sources,
  sourcesError,
  sidebarOpen,
  onToggleSidebar,
  onRunning,
  onChanged,
  onDeleted,
}: {
  id: string;
  sources: Source[];
  sourcesError: unknown;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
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
      sidebarOpen={sidebarOpen}
      onToggleSidebar={onToggleSidebar}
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
  sidebarOpen,
  onToggleSidebar,
  onRunning,
  onChanged,
  onDeleted,
}: {
  initial: SessionDetail;
  sources: Source[];
  sourcesError: unknown;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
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
    [tab, setTab] = useState("analysis"),
    [inspectorVisible, setInspectorVisible] = useState<boolean | null>(null);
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
              setTab("analysis");
              setInspectorVisible(true);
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
  const evidence = useMemo(() => extractLiveEvidence(session.messages, tools), [session.messages, tools]);
  const hasEvidence = !!(session.diagnosis_records.length || liveRecord || evidence.healthSnapshot ||
    evidence.eventSnapshots.length || evidence.manualHits.length || evidence.steps.length);
  const rightVisible = inspectorVisible ?? !!(session.messages.length || hasEvidence || running);
  const onCitation = (document_number: string, edition: string, pdf_page: number) => {
    setCitation({ document_number, edition, pdf_page }); setTab("pdf"); setInspectorVisible(true);
  };
  function submit(e: FormEvent) {
    e.preventDefault();
    if (prompt.trim()) void run(prompt.trim());
  }
  return (
    <div className={`conversation-area ${rightVisible ? "inspector-open" : ""}`}>
      <ResizablePane storageKey="tuagent-inspector-width" defaultRightWidth={420} minRightWidth={340} maxRightWidth={640}
        rightVisible={rightVisible} right={<aside className="evidence-column" aria-label="实时分析检查器">
          <div className="evidence-tabs" role="tablist" aria-label="证据与分析">
            {([["analysis", "分析", FileCheck2], ["telemetry", "波形", Waves], ["pdf", "原文", BookOpen]] as const).map(([key, label, Icon]) =>
              <button role="tab" id={`inspector-tab-${key}`} aria-controls="inspector-panel" aria-selected={tab === key}
                key={key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>
                <Icon size={16} />{label}
              </button>)}
          </div>
          <div className="evidence-body" role="tabpanel" id="inspector-panel" aria-labelledby={`inspector-tab-${tab}`}>
            {rightVisible && tab === "analysis" && <LiveAnalysisPanel session={session} tools={tools} running={running}
              diagnosis={record} liveRecord={liveRecord} recordId={recordId} onRecordChange={setRecordId}
              diagnosisLoading={diagnosis.loading} diagnosisError={diagnosis.error}
              onCitation={onCitation} onWaveform={() => setTab("telemetry")}
              runId={running ? undefined : activeRun} revision={revision} />}
            {rightVisible && tab === "telemetry" && <TelemetryChartPanel session={session} diagnosis={record} inferred={evidence.inferredTelemetry} />}
            {rightVisible && tab === "pdf" && <CitationPreview target={citation} />}
          </div>
        </aside>} >
      <div className="chat-column">
        <div className="chat-header">
          <div className="chat-heading">
            <button className="sidebar-toggle" aria-label={sidebarOpen ? "折叠会话侧栏" : "展开会话侧栏"} onClick={onToggleSidebar}>
              {sidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
            </button>
        {renaming ? (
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
        ) : <h2><button className="session-title-button" disabled={running || action.busy} onClick={() => setRenaming(true)}>{session.title}</button></h2>}
          </div>
          <div className="icon-actions">
            <ActionMenu aria-label="更多操作" disabled={running || action.busy} items={[
              { label: "重命名会话", icon: <Pencil size={15} />, onSelect: () => setRenaming(true) },
              { label: "重置会话", icon: <RotateCcw size={15} />, onSelect: () => {
                if (confirm("清空当前会话消息？已归档报告和 Trace 会保留。"))
                  void action.run(async () => {
                    await sessionsApi.reset(session.id);
                    setSession(await sessionsApi.get(session.id));
                    setCanContinue(false); setLivePrompt(""); setTurns({}); setTools([]);
                    onChanged();
                  });
              } },
              { type: "separator" },
              { label: "归档会话", icon: <Trash2 size={15} />, danger: true, onSelect: () => {
                if (confirm("归档此会话？报告和运行记录会保留。"))
                  void action.run(async () => { await sessionsApi.delete(session.id); onDeleted(); });
              } },
            ]} />
            <button className="inspector-toggle" aria-label={rightVisible ? "折叠证据面板" : "展开证据面板"}
              aria-expanded={rightVisible} onClick={() => setInspectorVisible(!rightVisible)}>
              {rightVisible ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
              {!rightVisible && (running || hasEvidence) && <span className="inspector-dot" aria-hidden="true" />}
            </button>
          </div>
        </div>
        <ErrorNotice error={action.error} />
        <div className="chat-messages"><div className="chat-reading">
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
        </div></div>
        <div className="composer-region">
          <ErrorNotice error={sourcesError} />
          <SessionContext session={session} sources={sources} disabled={running || action.busy} inferred={evidence.inferredTelemetry}
            onChange={(changes) => void action.run(async () => {
              const changed = await sessionsApi.update(session.id, changes);
              setSession((value) => ({ ...value, ...changed })); onChanged();
            })} />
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
        </div>
      </div>

      </ResizablePane>
    </div>
  );
}
