import { Check, LoaderCircle, Minus, X } from "lucide-react";
import type { Source } from "../api/types";
import type { RunProcess } from "../lib/conversationView";
import { toolErrorText } from "../lib/conversationView";
import { displayDeviceText } from "../lib/devices";
import { toolDisplayName } from "../lib/liveEvidence";

const labels = { pending: "待执行", in_progress: "进行中", done: "已完成", failed: "失败", skipped: "已跳过" };
export default function ThinkingPlanPanel({ process, sources = [], onClose }: {
  process?: RunProcess; sources?: Source[]; onClose: () => void;
}) {
  const display = (text: string) => displayDeviceText(text, sources).replace(/\b(?:invalid_arguments|tool_reported_error|tool_timeout|timeout)\b/gi, (code) => toolErrorText(code));
  const completed = process?.steps.filter((step) => step.status === "done" || step.status === "skipped").length ?? 0;
  const failedCount = process?.status === "completed" ? process.steps.filter((step) => step.status === "failed").length : 0;
  const active = process?.tools.filter((tool) => tool.state === "running") ?? [];
  return <aside className="thinking-panel" aria-label="分析规划">
    <header className="thinking-header">
      <h2>分析规划</h2>
      <span className={failedCount ? "badge amber" : "badge"}>{failedCount ? `含 ${failedCount} 项异常` :
        process?.status === "running" ? `进行中 ${completed}/${process.steps.length}` :
        process?.status === "completed" ? "已完成" : process ? "已中断" : "暂无任务"}</span>
      <button aria-label="关闭分析规划" onClick={onClose}><X size={17} /></button>
    </header>
    <div className="thinking-body">
      <p className="thinking-goal">{display(process?.goal || "开始提问后，在这里查看分析规划与进度。")}</p>
      {process && <>
        <ol className="plan-steps" aria-label="规划步骤">
          {process.steps.map((step, index) => <li key={step.id} className={`plan-step ${step.status}`}>
            <span className="plan-marker" aria-hidden="true">{step.status === "done" ? <Check size={14} /> :
              step.status === "failed" ? <X size={14} /> : step.status === "skipped" ? <Minus size={14} /> :
              step.status === "in_progress" && process.status === "running" ? <LoaderCircle size={14} className="spin" /> : index + 1}</span>
            <div><strong>{display(step.title)}</strong><small>{labels[step.status]}</small>
              {step.detail && <p>{display(step.detail)}</p>}</div>
          </li>)}
        </ol>
        {process.status === "running" && <p className="plan-current" role="status">
          <LoaderCircle size={14} className="spin" />{active.length ? active.map((tool) => toolDisplayName(tool.name)).join(" · ") : "正在整理分析思路…"}
        </p>}
        {process.status === "interrupted" && <p className="muted">本次分析未产生最终回答，步骤状态保留为最后回执。</p>}
        {process.durationMs !== undefined && <p className="plan-duration">总耗时 {(process.durationMs / 1000).toFixed(1)} 秒</p>}
        {!!(process.tools.length || process.notes.length) && <details className="plan-records">
          <summary>工具记录 · {process.tools.length} 次调用</summary>
          <ul>{process.tools.map((tool, index) => <li key={`${tool.turn}:${tool.id}:${index}`}>
            <span>{toolDisplayName(tool.name)}</span><small>{{ pending: "待执行", running: "进行中", success: "已完成", error: "失败" }[tool.state]}
              {tool.duration_ms !== undefined && ` · ${(tool.duration_ms / 1000).toFixed(1)} 秒`}</small>
            {tool.state === "error" && <p>{toolErrorText(tool.error_code, tool.summary, tool.details)}</p>}
          </li>)}</ul>
          {process.notes.map((note, index) => <p className="process-note" key={index}>{display(note)}</p>)}
        </details>}
      </>}
    </div>
  </aside>;
}
