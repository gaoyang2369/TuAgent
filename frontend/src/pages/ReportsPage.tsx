import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { FileCheck2, Search, Download, Trash2 } from "lucide-react";
import { diagnosesApi } from "../api/diagnoses";
import { telemetryApi } from "../api/telemetry";
import type { Subject } from "../api/types";
import DiagnosisEvidencePanel, {
  subjectLabels,
} from "../components/DiagnosisEvidencePanel";
import CitationPreview, {
  type CitationTarget,
} from "../components/CitationPreview";
import {
  Badge,
  Empty,
  ErrorNotice,
  Loading,
  Modal,
  Pagination,
  dateTime,
  useAction,
  useAsync,
} from "../components/ui";
export default function ReportsPage() {
  const [q, setQ] = useState(""),
    [table, setTable] = useState(""),
    [code, setCode] = useState(""),
    [subject, setSubject] = useState<Subject | "">(""),
    [page, setPage] = useState(1),
    [revision, setRevision] = useState(0),
    [id, setId] = useState(""),
    [citation, setCitation] = useState<CitationTarget | null>(null);
  const list = useAsync(
      useCallback(() => {
        void revision;
        return diagnosesApi.list({
          q,
          table_name: table,
          primary_code: code,
          subject_type: subject,
          page,
        });
      }, [q, table, code, subject, page, revision]),
    ),
    sources = useAsync(useCallback(() => telemetryApi.sources(), [])),
    action = useAction();
  const detail = useAsync(
    useCallback(
      () => (id ? diagnosesApi.get(id) : Promise.resolve(undefined)),
      [id],
    ),
  );
  return (
    <>
      <header className="page-header">
        <div>
          <span className="eyebrow">DIAGNOSIS ARCHIVE</span>
          <h1>诊断报告库</h1>
          <p>保留每次判断的上下文，随时回溯证据与结论。</p>
        </div>
        <Badge>{list.data?.total ?? "—"} 份归档</Badge>
      </header>
      <div className="page-content">
        <div className="filter-bar">
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="搜索报告"
              placeholder="搜索标题或摘要"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <select
            aria-label="报告设备源"
            value={table}
            onChange={(e) => {
              setTable(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部设备源</option>
            {sources.data?.items.map((s) => (
              <option key={s.table_name} value={s.table_name}>
                {s.description}
              </option>
            ))}
          </select>
          <input
            aria-label="主故障码"
            placeholder="主故障码，如 F30002"
            value={code}
            onChange={(e) => {
              setCode(e.target.value);
              setPage(1);
            }}
          />
          <select
            aria-label="诊断类型"
            value={subject}
            onChange={(e) => {
              setSubject(e.target.value as Subject | "");
              setPage(1);
            }}
          >
            <option value="">全部诊断类型</option>
            {Object.entries(subjectLabels).map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
          </select>
        </div>
        <ErrorNotice error={list.error || sources.error || action.error} />
        {list.loading && <Loading />}
        <div className="report-list">
          {list.data?.items.map((report) => (
            <article className="report-card" key={report.id}>
              <div className="report-icon">
                <FileCheck2 />
              </div>
              <button
                className="report-main"
                onClick={() => {
                  setCitation(null);
                  setId(report.id);
                }}
              >
                <div>
                  <Badge
                    tone={
                      report.subject_type === "fault"
                        ? "red"
                        : report.subject_type === "normal"
                          ? "green"
                          : "amber"
                    }
                  >
                    {subjectLabels[report.subject_type]}
                  </Badge>
                  <small>{dateTime(report.created_at)}</small>
                </div>
                <h2>{report.title}</h2>
                <p>{report.summary}</p>
                <small>
                  {report.table_name} · {report.primary_code || "无主故障码"}
                </small>
              </button>
              <div className="row-actions">
                <button
                  aria-label={`导出 ${report.title}`}
                  title="导出 Markdown"
                  disabled={action.busy}
                  onClick={() =>
                    void action.run(() => diagnosesApi.export(report.id))
                  }
                >
                  <Download size={17} />
                </button>
                <button
                  aria-label={`删除 ${report.title}`}
                  title="删除报告"
                  disabled={action.busy}
                  onClick={() => {
                    if (confirm("删除此诊断归档？此操作不可撤销。"))
                      void action.run(async () => {
                        await diagnosesApi.delete(report.id);
                        setRevision((v) => v + 1);
                      });
                  }}
                >
                  <Trash2 size={17} />
                </button>
              </div>
            </article>
          ))}
        </div>
        {!list.loading && !list.data?.items.length && (
          <Empty title="暂无诊断报告">
            完成一次诊断后，核验通过的证据报告会自动归档。
          </Empty>
        )}
        {list.data && (
          <Pagination page={page} total={list.data.total} onChange={setPage} />
        )}
      </div>
      {id && (
        <Modal
          title={citation ? "手册原文溯源" : "诊断报告详情"}
          wide
          onClose={() => setId("")}
        >
          <ErrorNotice error={detail.error} />
          {detail.loading ? (
            <Loading />
          ) : (
            detail.data?.id === id && (
              <>
                {citation ? (
                  <>
                    <button onClick={() => setCitation(null)}>返回报告</button>
                    <CitationPreview target={citation} />
                  </>
                ) : (
                  <>
                    <Link
                      className="button"
                      to={`/workspace?session=${detail.data.session_id}`}
                    >
                      打开关联会话
                    </Link>
                    <DiagnosisEvidencePanel
                      diagnosis={detail.data}
                      onCitation={(document_number, edition, pdf_page) =>
                        setCitation({ document_number, edition, pdf_page })
                      }
                    />
                  </>
                )}
              </>
            )
          )}
        </Modal>
      )}
    </>
  );
}
