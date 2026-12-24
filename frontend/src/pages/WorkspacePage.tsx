import sztuLogo from "../assets/sztu-logo.png";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import VoiceOverlay from "../components/VoiceOverlay";
import VoiceControl from "../components/VoiceControl";
import { useVoiceAssistant } from "../lib/voice/useVoiceAssistant";
import { takeVoiceDraft } from "../lib/voice/handoff";
import { useSearch } from "../lib/useSearch";
import { createRunControl } from "../lib/runControl";
import ConfirmModal, { type Confirmation } from "../components/ConfirmModal";
import {
  Plus,
  Search,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Square,
  Send,
} from "lucide-react";
import { ApiError } from "../api/client";
import { refreshHistory, type ChatSession } from "../lib/sessionHistory";
import { sessionsApi } from "../api/sessions";
import { telemetryApi } from "../api/telemetry";
import { streamRun } from "../api/sse";
import type { AnalysisPlan, Session, Source } from "../api/types";
import {
  Empty,
  ErrorNotice,
  Loading,
  Pagination,
  Modal,
  useAction,
  useAsync,
} from "../components/ui";
import Markdown from "../components/Markdown";
import AnswerActions from "../components/AnswerActions";
import type { ToolState } from "../lib/toolState";
import ThinkingPlanPanel from "../components/ThinkingPlanPanel";
import { conversationView, readPlan, runProcess, processLabel, visibleAnswer, type RunProcess } from "../lib/conversationView";
import { displayDeviceText } from "../lib/devices";
import SessionContext from "../components/SessionContext";
import { ActionMenu, ResizablePane, Tooltip } from "../components/primitives";
import CitationPreview, {
  type CitationTarget,
} from "../components/CitationPreview";
import SessionRows, { sessionActions, type SessionAction } from "../components/SessionRows";
import { useAuth } from "../store/auth";
import DiagnosticSuggestions from "../components/DiagnosticSuggestions";

export default function WorkspacePage() {
  const [params, setParams] = useSearchParams(),
    selected = params.get("session") || "";
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth >= (selected ? 1440 : 1000));
  const { q, setQ, query, page, setPage, reset } = useSearch();
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [resetVersion, setResetVersion] = useState(0);
  const [renamed, setRenamed] = useState<Pick<Session, "id" | "title">>();
  const currentId = useRef(selected);
  currentId.current = selected;
  const location = useLocation();
  const draftKey = location.key;
  const promoted = useRef<{ id: string; key: string } | null>(null);
  useEffect(() => {
    setRenamed(undefined);
    if (selected !== promoted.current?.id) promoted.current = null;
  }, [selected, location.key]);
  useEffect(() => { if (location.state?.newDraft) reset(); }, [location.key, location.state, reset]);
  const [revision, setRevision] = useState(0),
    [running, setRunning] = useState(false);
  const list = useAsync(
    useCallback(() => {
      void revision;
      return sessionsApi.list(query, page);
    }, [query, page, revision]),
  );
  const sources = useAsync(useCallback(() => telemetryApi.sources(), [])),
    action = useAction();
  function select(id: string) {
    if (!running) {
      setParams({ session: id });
      if (window.innerWidth < 1440) setSidebarOpen(false);
    }
  }
  function newDraft() {
    setParams({}, { state: { newDraft: true } });
    if (window.innerWidth < 1000) setSidebarOpen(false);
  }
  function manage(item: Pick<Session, "id" | "title">, operation: SessionAction) {
    const archive = operation === "archive";
    const name = displayDeviceText(item.title, sources.data?.items);
    setConfirmation({
      title: archive ? "归档会话" : "重置会话",
      message: archive ? `归档「${name}」？报告和运行记录会保留。` : `清空「${name}」的消息？已归档报告和 Trace 会保留。`,
      action: async () => {
        if (archive) await sessionsApi.delete(item.id);
        else await sessionsApi.reset(item.id);
        if (currentId.current === item.id) {
          if (archive) newDraft();
          else {
            promoted.current = null;
            setResetVersion((v) => v + 1);
          }
        }
        setRevision((v) => v + 1);
      },
    });
  }
  const collapseSidebar = useCallback(() => setSidebarOpen(false), []);
  const common = {
    sidebarOpen, collapseSidebar, onToggleSidebar: () => setSidebarOpen((value) => !value),
    sources: sources.data?.items || [], sourcesError: sources.error, onRunning: setRunning,
    onChanged: () => setRevision((v) => v + 1),
    onManage: manage, renamed,
  };
  return (
      <div className={`workspace ${sidebarOpen ? "sessions-open" : ""}`}>
        {sidebarOpen && <aside className="session-sidebar" aria-label="会话列表">
          <div className="session-sidebar-top">
            <button
              className="primary full"
              disabled={action.busy || running}
              onClick={newDraft}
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
            <SessionRows items={list.data?.items || []} sources={common.sources} selected={selected}
              running={running} busy={action.busy} onSelect={select} onManage={manage}
              onRename={async (id, title) => {
                let saved = false;
                await action.run(async () => {
                  const result = await sessionsApi.update(id, { title });
                  if (id === currentId.current) setRenamed(result);
                  saved = true;
                  common.onChanged();
                });
                return saved;
              }} />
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
        {selected && selected !== promoted.current?.id
          ? <Conversation key={`${selected}:${resetVersion}`} id={selected} {...common} />
          : <ActiveConversation key={selected ? promoted.current?.key : draftKey} {...common}
              onCreated={(id) => {
                promoted.current = { id, key: draftKey };
                setParams({ session: id }, { replace: true });
                reset();
                common.onChanged();
              }} />}
        {confirmation && <ConfirmModal {...confirmation} onClose={() => setConfirmation(null)} />}
      </div>
  );
}
interface ConversationProps {
  sources: Source[];
  sourcesError: unknown;
  sidebarOpen: boolean;
  collapseSidebar: () => void;
  onToggleSidebar: () => void;
  onRunning: (value: boolean) => void;
  onChanged: () => void;
  onManage: (item: Pick<Session, "id" | "title">, action: SessionAction) => void;
  renamed?: Pick<Session, "id" | "title">;
}
function Conversation({ id, ...props }: ConversationProps & { id: string }) {
  const detail = useAsync(useCallback(() => sessionsApi.history(id), [id]));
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
  return <ActiveConversation initial={detail.data} {...props} />;
}

type RunRequest = {
  userId: string;
  sessionId: string;
  key: string;
  text: string | null;
  source: string | null;
  draftVersion: number;
};
type PendingRun = { runId?: string; request?: RunRequest; running?: boolean };

function isAccessError(error: unknown): error is ApiError {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

// An empty delta or a committed tool batch alone cannot establish the outcome.
async function readRunStatus(history: ChatSession, runId?: string, signal?: AbortSignal) {
  if (!runId) return;
  if (history.messages.some(m => m.run_id === runId && m.role === "assistant" &&
    !m.tool_calls_json?.length && m.content.trim())) return "answered";
  try {
    const trace = await sessionsApi.trace(runId, signal);
    if (trace.run_id === runId && trace.session_id === history.id) return trace.status;
  } catch (error) {
    if (isAccessError(error)) throw error;
    // A failed optional status read leaves the result unknown.
  }
}

const emptyDraft: ChatSession = { id: "", title: "新对话", default_source: null, messages: [], older_cursor: null, latest_cursor: null };
function ActiveConversation({
  initial = emptyDraft, onCreated, sources, sourcesError, sidebarOpen, collapseSidebar, onToggleSidebar, onRunning, onChanged, onManage, renamed,
}: ConversationProps & { initial?: ChatSession; onCreated?: (id: string) => void }) {
  const location = useLocation(), navigate = useNavigate();
  const user = useAuth((state) => state.user);
  const guest = user?.role === "guest";
  const unassigned = user?.role === "engineer" && user.allowed_sources?.length === 0;
  const composer = useRef<HTMLTextAreaElement>(null);
  const prefilled = useRef<string | null>(null);
  const prefill = (location.state as { prefillPrompt?: unknown } | null)?.prefillPrompt;
  const [session, setSession] = useState(initial),
    [prompt, setPrompt] = useState(""),
    [running, setRunning] = useState(false),
    [activeRun, setActiveRun] = useState<string>(),
    [canContinue, setCanContinue] = useState(
      !!conversationView(initial.messages).timeline.at(-1)?.interrupted,
    );
  const [livePrompt, setLivePrompt] = useState(""),
    [turns, setTurns] = useState<Record<number, string>>({}),
    [tools, setTools] = useState<ToolState[]>([]),
    [toolTurns, setToolTurns] = useState<number[]>([]),
    [plan, setPlan] = useState<AnalysisPlan>(),
    [live, setLive] = useState(false),
    [liveGoal, setLiveGoal] = useState(""),
    [runStatus, setRunStatus] = useState<RunProcess["status"]>("running"),
    [durationMs, setDurationMs] = useState<number>(),
    [inspectorVisible, setInspectorVisible] = useState(false),
    [selectedProcess, setSelectedProcess] = useState<string | null>(null),
    [citation, setCitation] = useState<CitationTarget | null>(null),
    [renaming, setRenaming] = useState(false),
    [title, setTitle] = useState(displayDeviceText(initial.title, sources));
  useEffect(() => {
    if (typeof prefill !== "string" || !prefill.trim() || prefilled.current === location.key) return;
    prefilled.current = location.key;
    draftVersion.current++;
    setPrompt(displayDeviceText(prefill));
    composer.current?.focus();
    void navigate(location.pathname + location.search, { replace: true, state: null });
  }, [prefill, location.key, location.pathname, location.search, navigate]);
  const controller = useRef<AbortController | null>(null),
    mounted = useRef(true),
    scrolling = useRef<HTMLDivElement>(null),
    reading = useRef<HTMLDivElement>(null),
    action = useAction(),
    [runError, setRunError] = useState<unknown>();
  const activeControl = useRef<ReturnType<typeof createRunControl> | null>(null);
  const followBottom = useRef(true);
  const [pending, setPending] = useState<PendingRun>();
  const [confirmed, setConfirmed] = useState(false);
  const [accessError, setAccessError] = useState<ApiError>();
  const anchor = useRef<{ element: Element; top: number } | null>(null);
  const openAtTail = useRef(!!initial.older_cursor);
  useLayoutEffect(() => {
    const node = scrolling.current;
    if (!node) return;
    if (anchor.current) {
      const { element, top } = anchor.current;
      node.scrollTop += element.getBoundingClientRect().top - top;
      anchor.current = null;
    } else if (openAtTail.current) {
      node.scrollTop = node.scrollHeight;
      openAtTail.current = false;
    }
  }, [session.messages]);
  useEffect(() => {
    if (renamed?.id === session.id) setSession((value) => ({ ...value, title: renamed.title }));
  }, [renamed, session.id]);
  useLayoutEffect(() => {
    if (!inspectorVisible) return;
    const fitPanels = () => { if (window.innerWidth < 1360) collapseSidebar(); };
    fitPanels();
    window.addEventListener("resize", fitPanels);
    return () => window.removeEventListener("resize", fitPanels);
  }, [inspectorVisible, collapseSidebar]);
  useLayoutEffect(() => {
    const input = composer.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  }, [prompt, sidebarOpen, inspectorVisible]);
  function beginRename() { setTitle(displayDeviceText(session.title, sources)); setRenaming(true); }
  const manualPanel = useRef(false);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  function clearCloseTimer() { clearTimeout(closeTimer.current); }
  function manualVisibility(open: boolean) {
    manualPanel.current = true;
    clearCloseTimer();
    setInspectorVisible(open);
  }
  function openProcess(id: string) {
    setSelectedProcess(id);
    manualVisibility(true);
  }
  function autoOpen() {
    if (!manualPanel.current) setInspectorVisible(true);
  }
  const onRunningRef = useRef(onRunning);
  onRunningRef.current = onRunning;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      clearCloseTimer();
      activeControl.current?.cancel();
      onRunningRef.current(false);
    };
  }, []);
  useLayoutEffect(() => {
    const node = scrolling.current;
    if (node && running && followBottom.current) node.scrollTop = node.scrollHeight;
  }, [turns, tools, running, session.messages, live]);
  useEffect(() => {
    if (!running || !reading.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      const node = scrolling.current;
      if (node && followBottom.current) node.scrollTop = node.scrollHeight;
    });
    observer.observe(reading.current);
    return () => observer.disconnect();
  }, [running]);
  useEffect(() => {
    if (!running) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [running]);
  const creating = useRef(false);
  const draftVersion = useRef(0);
  function submitVoice(text: string, source?: string) {
    draftVersion.current++;
    setPrompt(text);
    void run(text, source);
  }
  const voice = useVoiceAssistant({ question: submitVoice });
  const voiceNonce = location.state?.voiceHandoff;
  useEffect(() => {
    if (!voiceNonce) return;
    const timer = setTimeout(() => {
      const draft = takeVoiceDraft(voiceNonce, user?.id);
      if (!draft || !user?.allowed_sources?.includes(draft.source)) return;
      setSession((value) => ({ ...value, default_source: draft.source }));
      voice.assistant.resumeHandoff(draft.text, draft.source);
    }, 0);
    return () => clearTimeout(timer);
  }, [voiceNonce, user, voice.assistant]);
  function denyAccess(error: unknown) {
    if (!isAccessError(error)) return false;
    setPending(undefined);
    setAccessError(error);
    return true;
  }
  function clearSubmitted(request: RunRequest) {
    if (request.text !== null && request.draftVersion === draftVersion.current) setPrompt("");
  }
  async function syncHistory(
    reason: "older" | "settled" | "manual" | "confirm",
    id = session.id, signal?: AbortSignal, check = reason === "manual" ? pending : undefined,
  ) {
    const older = reason === "older";
    try {
      const updated = await refreshHistory({ ...session, id }, older ? "older" : "newer", signal);
      if (!mounted.current) return;
      if (older && !updated.replaced) {
        const element = reading.current?.querySelector(".message");
        if (element) anchor.current = { element, top: element.getBoundingClientRect().top };
      }
      const status = check && !updated.replaced ? await readRunStatus(updated, check.runId, signal) : undefined;
      signal?.throwIfAborted();
      if (!mounted.current) return;
      setSession(updated);
      if (older && !updated.replaced) return;
      if (updated.replaced) {
        setPending(undefined);
        setConfirmed(false);
        setRunError(undefined);
      } else if (check) {
        const { runId, request } = check;
        const answered = status === "answered";
        if (answered || status === "completed" || status === "cancelled" || status === "failed") {
          setPending(undefined);
          if (request) clearSubmitted(request);
          setConfirmed(answered);
          if (answered) setRunError(undefined);
          else if (status === "completed") setRunError(new Error("运行已完成，请刷新会话读取回答。"));
          else setRunError(new Error(status === "cancelled" ? "运行已取消。" : "运行失败。"));
        } else {
          const stillRunning = status === "running";
          const retry = !stillRunning && request?.source === updated.default_source;
          setPending({ runId, request: retry ? request : undefined, running: stillRunning });
          setRunError(new Error(stillRunning ? "会话仍在运行，请稍后刷新。" : "连接已断开，运行结果尚未确认。"));
          // Keep partial text when the automatic read added nothing.
          if (reason === "confirm" && updated.messages.length === session.messages.length) return;
        }
      } else if (reason === "manual") setRunError(undefined);
      setLivePrompt("");
      setLive(false);
      if (reason === "manual" || reason === "confirm" || updated.replaced) {
        openAtTail.current = updated.replaced;
        setTurns({}); setTools([]); setActiveRun(undefined);
        clearCloseTimer(); setPlan(undefined); setToolTurns([]); setDurationMs(undefined);
        setRunStatus("running"); setLiveGoal(""); setSelectedProcess(null);
        setInspectorVisible(false); manualPanel.current = false; setCitation(null);
        activeControl.current = null;
        setCanContinue(status !== "running" && !!conversationView(updated.messages).timeline.at(-1)?.interrupted);
      }
      onChanged();
    } catch (error) {
      if (mounted.current) denyAccess(error);
      throw error;
    }
  }
  async function run(text: string | null, source = session.default_source, retry?: RunRequest) {
    if (controller.current || creating.current || action.busy || accessError || !user) return;
    if (retry && (retry !== pending?.request || retry.sessionId !== session.id ||
      retry.userId !== user.id || retry.text !== text || retry.source !== source)) return;
    const submittedVersion = draftVersion.current;
    let sessionId = session.id;
    if (!sessionId) {
      if (!text) return;
      creating.current = true;
      onRunning(true);
      await action.run(async () => {
        const created = await sessionsApi.create({ default_source: source });
        if (!mounted.current) return;
        sessionId = created.id;
        setSession({ ...emptyDraft, ...created });
        onCreated?.(created.id);
      });
      creating.current = false;
      if (!mounted.current) return;
      if (!sessionId) { onRunning(false); return; }
    }
    if (useAuth.getState().user?.id !== user.id) return;
    const request = retry ?? {
      userId: user.id, sessionId, text, source, draftVersion: submittedVersion,
      key: crypto.getRandomValues(new Uint32Array(4)).join("-"),
    };
    setPending(undefined);
    setConfirmed(false);
    const control = createRunControl((error) => { if (mounted.current && activeControl.current === control) setRunError(error); });
    activeControl.current = control;
    const abort = control.controller;
    controller.current = abort;
    const scroller = scrolling.current;
    followBottom.current = text !== null || !scroller || scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
    clearCloseTimer();
    manualPanel.current = false;
    setSelectedProcess(null);
    setInspectorVisible(false);
    setLive(true);
    setLiveGoal(text || "继续分析设备问题");
    setRunStatus("running");
    setDurationMs(undefined);
    setPlan(undefined);
    setToolTurns([]);
    setRunning(true);
    onRunning(true);
    setRunError(undefined);
    setCanContinue(false);
    setLivePrompt(retry ? "" : text || "");
    setTurns({});
    setTools([]);
    setActiveRun(undefined);
    let terminal: string | undefined;
    let runId = retry ? pending?.runId : undefined;
    let failure: unknown;
    try {
      await streamRun(
        sessionId,
        text,
        (event) => {
          if (event.event === "run_start" && !event.data.replayed) control.start(event.data.run_id);
          if (event.event === "run_end") control.end();
          if (!mounted.current || activeControl.current !== control || terminal) return;
          if (abort.signal.aborted && event.event !== "run_end") return;
          const data = event.data;
          runId ??= data.run_id;
          switch (event.event) {
            case "run_start":
              runId = data.run_id;
              setActiveRun(runId);
              if (event.data.replayed) {
                control.end();
                // Replays omit tool frames. Do not overlay a second copy on persisted content.
                setLive(!session.messages.some(m => m.run_id === runId));
                setLivePrompt("");
              } else setLivePrompt(text || "");
              break;
            case "turn_start":
              break;
            case "plan_update": {
              const next = readPlan(event.data);
              if (next) { setPlan(next); autoOpen(); }
              break;
            }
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
              setToolTurns((value) => [...new Set([...value, d.turn])]);
              autoOpen();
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
              autoOpen();
              const d = event.data;
              setTools((t) =>
                t.map((call) =>
                  call.id === d.tool_call_id && call.turn === d.turn && call.runId === d.run_id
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
                  call.id === d.tool_call_id && call.turn === d.turn && call.runId === d.run_id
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
            case "run_end":
              terminal = event.data.status;
              setRunStatus(event.data.status === "completed" ? "completed" : "interrupted");
              setDurationMs(event.data.duration_ms);
              setCanContinue(event.data.can_continue);
              clearCloseTimer();
              closeTimer.current = setTimeout(() => {
                if (mounted.current && !manualPanel.current) setInspectorVisible(false);
              }, 1000);
              break;
            case "error":
              setRunError(
                new Error(`${event.data.message}（${event.data.code}）`),
              );
              break;
          }
        },
        abort.signal,
        request.key,
      );
    } catch (error) {
      failure = error;
    }
    try {
      if (!mounted.current || useAuth.getState().user?.id !== user.id) return;
      if (terminal) {
        clearSubmitted(request);
        await syncHistory("settled", sessionId, abort.signal);
        return;
      }
      setRunStatus("interrupted");
      if (abort.signal.aborted) {
        setRunError(new Error("已停止生成。请刷新会话结算状态后继续分析。"));
        return;
      }
      // EOF must not send abort, even if the confirmation read is cancelled.
      control.end();
      if (denyAccess(failure)) return;
      if (failure instanceof ApiError && failure.status < 500) {
        setLive(false);
        setLivePrompt("");
        if (failure.code === "SESSION_BUSY") {
          setRunError(new Error("会话正在运行，请稍后刷新会话结算状态。"));
          if (failure.runId) setPending({ runId: failure.runId, running: true });
        } else if (failure.code === "IDEMPOTENCY_CONFLICT") {
          setRunError(new Error("原请求与运行记录冲突，已停止重试。请刷新会话核对。"));
        } else setRunError(failure);
        return;
      }
      const check = { runId, request };
      setPending(check);
      await syncHistory("confirm", sessionId, abort.signal, check);
    } catch {
      if (!mounted.current) return;
      if (terminal) {
        const label = terminal === "completed" ? "已完成" : terminal === "cancelled" ? "已取消" : "失败";
        setRunError(new Error(`运行${label}，历史刷新失败，请刷新会话结算状态。`));
      } else {
        if (abort.signal.aborted) setPending(undefined);
        setRunError(new Error("连接已断开，运行结果尚未确认。读取失败，请稍后刷新。"));
      }
    } finally {
      activeControl.current = null;
      controller.current = null;
      if (mounted.current) {
        setRunning(false);
        onRunning(false);
      }
    }
  }
  const view = useMemo(() => conversationView(session.messages), [session.messages]);
  const liveProcess = runProcess(activeRun || "live", liveGoal, tools,
    toolTurns.map((turn) => turns[turn]).filter(Boolean), runStatus, plan, durationMs);
  const historical = selectedProcess ? view.processes.find((process) => process.runId === selectedProcess) : view.processes.at(-1);
  const persisted = !live && activeRun ? view.processes.find((item) => item.runId === activeRun) : undefined;
  const settledProcess = persisted ? { ...persisted, durationMs, tools: persisted.tools.map((tool) => ({
    ...tool, duration_ms: tools.find((item) => item.id === tool.id && item.turn === tool.turn)?.duration_ms,
  })) } : liveProcess;
  const process = selectedProcess && selectedProcess !== "live" && selectedProcess !== activeRun ? historical :
    live || activeRun ? settledProcess : historical;
  const rightVisible = inspectorVisible;
  const display = (text: string) => displayDeviceText(text, sources);
  const finalTurn = Object.keys(turns).map(Number).filter((turn) => !toolTurns.includes(turn)).sort((a, b) => b - a)[0];
  const liveAnswer = live ? visibleAnswer(turns[finalTurn] || "", !running || runStatus !== "running") : "";
  const onCitation = (document_number: string, edition: string, pdf_page: number, manual_id?: string) => {
    setCitation({ document_number, edition, pdf_page, manual_id });
  };
  if (accessError) return <div className="conversation-loading"><ErrorNotice error={accessError} /></div>;
  function submit(e: FormEvent) {
    e.preventDefault();
    if (prompt.trim()) void run(prompt.trim());
  }
  return (
    <div className={`conversation-area ${rightVisible ? "inspector-open" : ""}`}>
      <ResizablePane storageKey="tuagent-inspector-width" defaultRightWidth={420} minRightWidth={340} maxRightWidth={640}
        rightVisible={rightVisible} right={<ThinkingPlanPanel process={process} sources={sources}
          onClose={() => manualVisibility(false)} />} >
      <div className="chat-column">
        <div className="chat-header">
          <div className="chat-heading">
            <button className="sidebar-toggle" aria-label={sidebarOpen ? "折叠会话侧栏" : "展开会话侧栏"} onClick={() => {
              if (!sidebarOpen && inspectorVisible && window.innerWidth < 1360) manualVisibility(false);
              onToggleSidebar();
            }}>
              {sidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
            </button>
        {renaming ? (
          <form
            className="rename-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!title.trim()) return;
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
              autoFocus
              aria-label="会话标题"
              maxLength={160}
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); setRenaming(false); } }}
            />
            <button disabled={action.busy || !title.trim()} className="primary">
              保存
            </button>
            <button type="button" disabled={action.busy} onClick={() => setRenaming(false)}>取消</button>
          </form>
        ) : !session.id ? <div className="draft-title"><h2>新对话</h2><span className="lab-tag">MSPIC</span></div> : <h2><button className="session-title-button" disabled={running || action.busy} onClick={beginRename}>{display(session.title)}</button></h2>}
          </div>
          <div className="icon-actions">
            {session.id && <ActionMenu aria-label="更多操作" disabled={running || action.busy}
              items={sessionActions((operation) => onManage(session, operation))} />}
            <Tooltip content={rightVisible ? "折叠分析规划" : "展开分析规划"} side="bottom"><button className="inspector-toggle" aria-label={rightVisible ? "折叠分析规划" : "展开分析规划"}
              aria-expanded={rightVisible} onClick={() => manualVisibility(!rightVisible)}>
              {rightVisible ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
              {!rightVisible && (liveProcess.steps.length > 0 || view.processes.some((item) => item.steps.length > 0)) && <span className="inspector-dot" aria-hidden="true" />}
            </button></Tooltip>
          </div>
        </div>
        <ErrorNotice error={action.error} />
        <div className="chat-messages" ref={scrolling} onScroll={(event) => {
          const node = event.currentTarget;
          followBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
        }}><div className="chat-reading" ref={reading}>
          {session.older_cursor && (
            <button className="process-link" disabled={running || action.busy}
              onClick={() => void action.run(() => syncHistory("older"))}>加载更早的消息</button>
          )}
          {!session.messages.length && !livePrompt && (
            <div className="chat-empty">
              <div className="empty-brand">
                <span className="empty-brand-emblem"><img className="brand-logo-img" src={sztuLogo} alt="深圳技术大学" /></span>
                <span className="lab-pill">SZTU · MSPIC LAB</span>
              </div>
              <h2>{unassigned ? "暂未分配负责设备" : guest ? "查询设备数据与故障码" : "从设备现象开始诊断"}</h2>
              <p>{unassigned ? "请联系管理员绑定设备。您仍可查询 SINAMICS G120 手册故障码。" : guest ? "当前为游客只读账号，可查询设备统计与故障码。如需故障诊断或运行报告，请联系管理员。" : "MSPIC 实验室工业设备智能诊断平台 · 描述故障、指定时间窗，或从以下问题开始。"}</p>
              <DiagnosticSuggestions guest={guest} unassigned={unassigned} allowed={user?.allowed_sources ?? []} target={session.default_source} sources={sources} disabled={running || action.busy}
                onSend={(text) => { setPrompt(text); void run(text); }} />
            </div>
          )}
          {view.timeline.map(({ message, processId, interrupted }) => {
            if (interrupted) return <div className="interrupted-run" key={`interrupted:${interrupted.runId}`}>
              {pending?.running && pending.runId === interrupted.runId ? "分析仍在进行。" : "分析已中断，尚无最终回答。"}
              {!!interrupted.steps.length && <button className="process-link" onClick={() => openProcess(interrupted.runId)}>{processLabel(interrupted)}</button>}
            </div>;
            if (!message) return null;
            const historyProcess = view.processes.find((item) => item.runId === processId);
            return <article className={`message ${message.role}`} key={message.id}>
              {!!historyProcess?.steps.length && <button className="process-link" onClick={() => openProcess(processId!)}>{processLabel(historyProcess)}</button>}
              <Markdown onCitation={onCitation} sources={sources}>{message.content}</Markdown>
              {message.role === "assistant" && <AnswerActions content={message.content} sources={sources} />}
            </article>;
          })}
          {livePrompt && <article className="message user"><Markdown sources={sources}>{livePrompt}</Markdown></article>}
          {liveAnswer && <article className="message assistant">
            {!!liveProcess.steps.length && <button className="process-link" onClick={() => openProcess(activeRun || "live")}>{processLabel(liveProcess)}</button>}
            <Markdown onCitation={onCitation} isStreaming={running} sources={sources}>{liveAnswer}</Markdown>
            {!running && <AnswerActions content={liveAnswer} sources={sources} />}
          </article>}
          {running && !liveAnswer && <Loading text={display(plan?.steps.find((step) => step.status === "in_progress")?.title || "正在分析设备问题…")} />}
          {confirmed && <p role="status">已从会话历史确认本次回答。</p>}
          <ErrorNotice error={runError} />
          {!running && !!runError && (
            <button
              disabled={action.busy}
              onClick={() => void action.run(() => syncHistory("manual"))}
            >
              刷新会话结算状态
            </button>
          )}
          {!running && pending?.request && pending.request.source === session.default_source && (
            <div>
              <p>重试将重新提交{pending.request.text === null ? "上次续跑请求" : "原问题"}，保留新草稿。若原请求未被记录，可能首次执行并产生用量。</p>
              <button disabled={action.busy} onClick={() => {
                const original = pending.request;
                if (original) void run(original.text, session.default_source, original);
              }}>重试原请求</button>
            </div>
          )}
          {canContinue && !running && (
            <div>
            <button className="continue-button" disabled={action.busy} onClick={() => void run(null)}>
              继续生成
            </button>
            </div>
          )}
        </div></div>
        <div className="composer-region" data-voice-active={voice.view.state !== "OFF" && voice.view.state !== "STANDBY"}>
          <ErrorNotice error={sourcesError} />
          <SessionContext session={session} sources={sources} disabled={running || action.busy}
            onChange={(changes) => {
              if (!session.id) { setSession((value) => ({ ...value, ...changes })); return; }
              void action.run(async () => {
                setPending(undefined);
                const changed = await sessionsApi.update(session.id, changes);
                setSession((value) => ({ ...value, ...changed })); onChanged();
              });
            }} />
          <VoiceControl {...voice} />
          <VoiceOverlay {...voice} />
        <form className="composer" onSubmit={submit}>
          <textarea
            autoFocus={!initial.id}
            ref={composer}
            aria-label={guest || unassigned ? "查询问题" : "诊断问题"}
            placeholder="描述设备现象，或输入故障代码…"
            value={prompt}
            disabled={running || action.busy}
            onChange={(e) => { draftVersion.current++; setPrompt(e.target.value); }}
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
                key="stop"
                type="button"
                className="stop-button"
                onClick={(event) => { event.preventDefault(); activeControl.current?.cancel(); }}
              >
                <Square size={15} />
                停止生成
              </button>
            ) : (
              <button
                key="send"
                type="submit"
                className="primary"
                disabled={!prompt.trim() || action.busy}
              >
                <Send size={16} />
                {guest || unassigned ? "发送查询" : "开始诊断"}
              </button>
            )}
          </div>
        </form>
        </div>
      </div>

      </ResizablePane>
      {citation && <Modal title="手册原文溯源" wide onClose={() => setCitation(null)}><CitationPreview target={citation} /></Modal>}
    </div>
  );
}
