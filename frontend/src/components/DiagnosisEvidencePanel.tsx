import { deviceDisplayName, displayDeviceText } from "../lib/devices";
import { useState } from "react";
import { Download, FileText, BookOpenCheck } from "lucide-react";
import type { DiagnosisDetail, Source } from "../api/types";
import { diagnosesApi } from "../api/diagnoses";
import { Badge, Empty, ErrorNotice, useAction } from "./ui";
import Markdown from "./Markdown";
export type CitationHandler = (
  document_number: string,
  edition: string,
  pdf_page: number,
  manual_id?: string,
) => void;
export const subjectLabels = {
  fault: "故障诊断",
  alarm: "告警分析",
  anomaly: "异常分析",
  normal: "运行正常",
  insufficient_evidence: "证据不足",
};
export default function DiagnosisEvidencePanel({
  diagnosis,
  onCitation,
  sources = [],
}: {
  diagnosis?: DiagnosisDetail;
  sources?: Source[];
  onCitation: CitationHandler;
}) {
  const [raw, setRaw] = useState(false),
    action = useAction();
  if (!diagnosis)
    return (
      <Empty title="等待诊断证据">
        完成诊断后，遥测结论与手册原文将在这里汇集。
      </Empty>
    );
  const record = diagnosis.record_json;
  return (
    <div className="evidence">
      <div className="panel-actions">
        <Badge
          tone={
            record.subject_type === "fault"
              ? "red"
              : record.subject_type === "normal"
                ? "green"
                : "amber"
          }
        >
          {subjectLabels[record.subject_type]}
        </Badge>
        <button onClick={() => setRaw(!raw)}>
          <FileText size={15} />
          {raw ? "结构化证据" : "Markdown"}
        </button>
        <button
          disabled={action.busy}
          onClick={() =>
            void action.run(() => diagnosesApi.export(diagnosis.id))
          }
        >
          <Download size={15} />
          导出
        </button>
      </div>
      <ErrorNotice error={action.error} />
      {raw ? (
        <Markdown onCitation={onCitation} sources={sources}>{diagnosis.markdown_report || "暂无 Markdown 报告"}</Markdown>
      ) : (
        <>
          <h2>{displayDeviceText(record.title, sources)}</h2>
          <div className="conclusion">
            <Markdown onCitation={onCitation} sources={sources}>{record.summary}</Markdown>
          </div>
          <dl className="metadata-grid">
            <dt>设备源</dt>
            <dd>{deviceDisplayName(record.table_name, sources)}</dd>
            <dt>时间窗口</dt>
            <dd>{record.requested_range_beijing}</dd>
            <dt>覆盖情况</dt>
            <dd>{displayDeviceText(record.coverage_summary, sources)}</dd>
          </dl>
          <section>
            <h3>
              观测事件 <span>{record.events.length}</span>
            </h3>
            {record.events.length ? (
              record.events.map((event, i) => (
                <div className="event-row" key={i}>
                  <Badge
                    tone={event.code_field === "fault_code" ? "red" : "amber"}
                  >
                    {event.code}
                  </Badge>
                  <div>
                    <strong>{event.trigger_beijing || "触发时间待核实"}</strong>
                    <p>{displayDeviceText(event.note, sources)}</p>
                    {event.new_trigger_count !== null && (
                      <small>确认新触发 {event.new_trigger_count} 次</small>
                    )}
                  </div>
                </div>
              ))
            ) : (
              <p className="muted">未归档观测事件</p>
            )}
          </section>
          <section>
            <h3>遥测证据</h3>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>信号 / 时刻</th>
                    <th>数值</th>
                    <th>结论</th>
                  </tr>
                </thead>
                <tbody>
                  {record.telemetry_claims.map((claim, i) => (
                    <tr key={i}>
                      <td>
                        <code>{claim.field}</code>
                        <small>{claim.time_beijing}</small>
                      </td>
                      <td className="numeric">
                        {claim.value} {claim.unit}
                        <small>{claim.metric}</small>
                      </td>
                      <td>{displayDeviceText(claim.note, sources)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!record.telemetry_claims.length && (
              <p className="muted">暂无已核验的遥测证据</p>
            )}
          </section>
          <section>
            <h3>
              <BookOpenCheck size={17} />
              手册原文依据
            </h3>
            {record.manual_causes.map((claim, i) => (
              <article className="citation" key={i}>
                <div className="citation-head">
                  <strong>{claim.code}</strong>
                  <Badge
                    tone={
                      claim.applicability_status === "matches_supplied_scope"
                        ? "green"
                        : "amber"
                    }
                  >
                    {
                      {
                        candidate_only: "候选依据",
                        matches_supplied_scope: "适用范围匹配",
                        document_scope_only: "仅限文档范围",
                      }[claim.applicability_status]
                    }
                  </Badge>
                </div>
                <blockquote lang="en">{displayDeviceText(claim.quote, sources)}</blockquote>
                <p>{displayDeviceText(claim.assessment, sources)}</p>
                <button
                  className="citation-link"
                  onClick={() =>
                    onCitation(
                      claim.document_number,
                      claim.edition,
                      claim.pdf_page,
                    )
                  }
                >
                  [{claim.document_number} · P{claim.pdf_page}]
                </button>
                <small>版次 {claim.edition}</small>
              </article>
            ))}
            {!record.manual_causes.length && (
              <p className="muted">暂无手册引用</p>
            )}
          </section>
          <section className="pending">
            <h3>待核实项</h3>
            {record.pending_checks.length ? (
              <ul>
                {record.pending_checks.map((check, i) => (
                  <li key={i}>{displayDeviceText(check, sources)}</li>
                ))}
              </ul>
            ) : (
              <p>无待核实项</p>
            )}
          </section>
          <section>
            <h3>结论局限性</h3>
            <ul>
              {record.limitations.map((item, i) => (
                <li key={i}>{displayDeviceText(item, sources)}</li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
