import { useSearch, useSearchFilter } from "../lib/useSearch";
import ConfirmModal, { type Confirmation } from "../components/ConfirmModal";
import { deviceDisplayName, displayDeviceText } from "../lib/devices";
import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { Search, Download, Trash2 } from "lucide-react";
import { Select, Tooltip } from "../components/primitives";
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
  const { q, setQ, query, page, setPage } = useSearch();
  const { value: code, setValue: setCode, query: codeQuery } = useSearchFilter(setPage);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [table, setTable] = useState(""),
    [subject, setSubject] = useState<Subject | "">(""),
    [revision, setRevision] = useState(0),
    [id, setId] = useState(""),
    [citation, setCitation] = useState<CitationTarget | null>(null);
  const list = useAsync(
      useCallback(() => {
        void revision;
        return diagnosesApi.list({
          q: query,
          table_name: table,
          primary_code: codeQuery,
          subject_type: subject,
          page,
        });
      }, [query, table, codeQuery, subject, page, revision]),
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
      <header className="page-header compact-header">
        <h1>诊断报告库</h1>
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
              }}
            />
          </div>
          <Select
            aria-label="报告设备源"
            value={table}
            onChange={(value) => {
              setTable(value);
              setPage(1);
            }}
            options={[{ value: "", label: "全部设备源" },
              ...(sources.data?.items.map((s) => ({ value: s.table_name, label: deviceDisplayName(s.table_name, sources.data?.items) })) ?? [])]}
          />
          <input
            aria-label="主故障码"
            placeholder="主故障码，如 F30002"
            value={code}
            onChange={(e) => {
              setCode(e.target.value);
            }}
          />
          <Select
            aria-label="诊断类型"
            value={subject}
            onChange={(value) => {
              setSubject(value as Subject | "");
              setPage(1);
            }}
            options={[{ value: "", label: "全部诊断类型" },
              ...Object.entries(subjectLabels).map(([value, label]) => ({ value, label }))]}
          />
        </div>
        <ErrorNotice error={list.error || sources.error || action.error} />
        {list.loading && <Loading />}
        <div className="report-list">
          {list.data?.items.map((report) => (
            <article className={`report-card report-${report.subject_type}`} key={report.id}>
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
                <h2>{displayDeviceText(report.title, sources.data?.items)}</h2>
                <p>{displayDeviceText(report.summary, sources.data?.items)}</p>
                <small className="report-source">
                  {deviceDisplayName(report.table_name, sources.data?.items)}
                  {report.primary_code && <code className="code-badge">{report.primary_code}</code>}
                </small>
              </button>
              <div className="row-actions">
                <Tooltip content="导出 Markdown" side="top"><button
                  aria-label={`导出 ${displayDeviceText(report.title, sources.data?.items)}`}
                  disabled={action.busy}
                  onClick={() =>
                    void action.run(() => diagnosesApi.export(report.id))
                  }
                >
                  <Download size={17} />
                </button></Tooltip>
                <Tooltip content="删除报告" side="top"><button
                  aria-label={`删除 ${displayDeviceText(report.title, sources.data?.items)}`}
                  disabled={action.busy}
                  onClick={() => {
                    setConfirmation({ title: "删除报告", message: "删除此诊断归档？此操作不可撤销。", action: async () => {
                        await diagnosesApi.delete(report.id);
                        setRevision((v) => v + 1);
                      } });
                  }}
                >
                  <Trash2 size={17} />
                </button></Tooltip>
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
      {confirmation && <ConfirmModal {...confirmation} onClose={() => setConfirmation(null)} />}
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
                      sources={sources.data?.items}
                      onCitation={(document_number, edition, pdf_page, manual_id) =>
                        setCitation({ document_number, edition, pdf_page, manual_id })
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
