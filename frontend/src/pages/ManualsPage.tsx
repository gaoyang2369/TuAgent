import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Upload,
  BookOpen,
  FileText,
  RefreshCw,
  History,
  Trash2,
  Search,
} from "lucide-react";
import { manualsApi } from "../api/manuals";
import type { Job, Manual } from "../api/types";
import { useAuth } from "../store/auth";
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
import PdfViewerPanel from "../components/PdfViewerPanel";
const statusNames = {
  pending: "等待构建",
  indexing: "构建中",
  ready: "已就绪",
  failed: "构建失败",
};
export function canManageManual(
  manual: Manual,
  user: { id: string; role: string },
) {
  return manual.scope === "global"
    ? user.role === "admin"
    : manual.owner_id === user.id;
}
export default function ManualsPage() {
  const user = useAuth((s) => s.user)!,
    [q, setQ] = useState(""),
    [scope, setScope] = useState(""),
    [status, setStatus] = useState(""),
    [series, setSeries] = useState(""),
    [page, setPage] = useState(1),
    [revision, setRevision] = useState(0),
    [upload, setUpload] = useState(false),
    [preview, setPreview] = useState<Manual>(),
    [jobs, setJobs] = useState<{ manual: Manual; items: Job[] }>();
  const list = useAsync(
      useCallback(() => {
        void revision;
        return manualsApi.list({
          q,
          scope,
          status,
          device_series: series,
          page,
        });
      }, [q, scope, status, series, page, revision]),
    ),
    action = useAction();
  const working = list.data?.items.some(
    (m) => m.status === "pending" || m.status === "indexing",
  );
  useEffect(() => {
    if (!working || list.loading || list.error) return;
    const timer = setTimeout(() => setRevision((v) => v + 1), 2000);
    return () => clearTimeout(timer);
  }, [working, list.loading, list.error, revision]);
  const refresh = () => setRevision((v) => v + 1);
  return (
    <>
      <header className="page-header">
        <div>
          <span className="eyebrow">MANUAL KNOWLEDGE BASE</span>
          <h1>PDF 知识库</h1>
          <p>管理设备手册，为每一份诊断提供原文依据。</p>
        </div>
        <button className="primary" onClick={() => setUpload(true)}>
          <Upload size={17} />
          上传 PDF 手册
        </button>
      </header>
      <div className="page-content">
        <div className="info-strip">
          <BookOpen size={21} />
          <div>
            <strong>知识与设备，保持同一版本</strong>
            <span>精确填写文档编号、版次与适用范围，减少跨版本引用歧义。</span>
          </div>
          <Badge>私有 + 全局</Badge>
        </div>
        <div className="filter-bar">
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="搜索手册"
              placeholder="文件名、文档编号或版次"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <select
            aria-label="手册作用域"
            value={scope}
            onChange={(e) => {
              setScope(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部作用域</option>
            <option value="global">全局手册</option>
            <option value="private">我的私有手册</option>
          </select>
          <select
            aria-label="构建状态"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部状态</option>
            {Object.entries(statusNames).map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
          </select>
          <input
            aria-label="设备系列筛选"
            placeholder="设备系列"
            value={series}
            onChange={(e) => {
              setSeries(e.target.value);
              setPage(1);
            }}
          />
          <button onClick={refresh} aria-label="刷新手册">
            <RefreshCw size={17} />
          </button>
        </div>
        <ErrorNotice error={list.error || action.error} />
        {list.loading && !list.data && <Loading />}
        <div className="table-card">
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>手册 / 文档版本</th>
                  <th>设备与范围</th>
                  <th>索引</th>
                  <th>构建状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {list.data?.items.map((manual) => (
                  <tr key={manual.id}>
                    <td>
                      <div className="file-title">
                        <FileText size={23} />
                        <div>
                          <strong>{manual.file_name}</strong>
                          <small>
                            {manual.document_number} · {manual.edition} ·{" "}
                            {(manual.file_size_bytes / 1048576).toFixed(1)} MB
                          </small>
                        </div>
                      </div>
                    </td>
                    <td>
                      {manual.device_series}
                      <small>
                        {manual.scope === "global" ? "全局共享" : "仅自己可见"}
                      </small>
                    </td>
                    <td>
                      {manual.indexed_entries_count.toLocaleString()} 条
                      <small>
                        {manual.has_vectors ? "向量检索已启用" : "规则检索"}
                      </small>
                    </td>
                    <td>
                      <Badge
                        tone={
                          manual.status === "ready"
                            ? "green"
                            : manual.status === "failed"
                              ? "red"
                              : "amber"
                        }
                      >
                        {statusNames[manual.status]}
                      </Badge>
                      {["pending", "indexing"].includes(manual.status) && (
                        <div className="job-progress">
                          <progress
                            max={100}
                            value={manual.latest_job?.progress_pct || 0}
                          />
                          <small>
                            {manual.latest_job?.progress_pct || 0}% ·{" "}
                            {manual.latest_job?.status}
                          </small>
                        </div>
                      )}
                      {manual.error_message && (
                        <small className="red-text">
                          {manual.error_message}
                        </small>
                      )}
                    </td>
                    <td>
                      <div className="row-actions">
                        <button
                          title="预览 PDF"
                          aria-label={`预览 ${manual.file_name}`}
                          onClick={() => setPreview(manual)}
                        >
                          <BookOpen size={16} />
                        </button>
                        <button
                          title="任务历史"
                          aria-label={`任务历史 ${manual.file_name}`}
                          disabled={action.busy}
                          onClick={() =>
                            void action.run(async () =>
                              setJobs({
                                manual,
                                items: (await manualsApi.jobs(manual.id)).items,
                              }),
                            )
                          }
                        >
                          <History size={16} />
                        </button>
                        {canManageManual(manual, user) && (
                          <>
                            <button
                              title="重建索引"
                              aria-label={`重建 ${manual.file_name}`}
                              disabled={
                                action.busy ||
                                ["pending", "indexing"].includes(manual.status)
                              }
                              onClick={() =>
                                void action.run(async () => {
                                  await manualsApi.rebuild(manual.id);
                                  refresh();
                                })
                              }
                            >
                              <RefreshCw size={16} />
                            </button>
                            <button
                              title="删除手册"
                              aria-label={`删除 ${manual.file_name}`}
                              disabled={
                                action.busy ||
                                ["pending", "indexing"].includes(manual.status)
                              }
                              onClick={() => {
                                if (
                                  confirm(`删除 ${manual.file_name} 及其索引？`)
                                )
                                  void action.run(async () => {
                                    await manualsApi.delete(manual.id);
                                    refresh();
                                  });
                              }}
                            >
                              <Trash2 size={16} />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!list.loading && !list.data?.items.length && (
            <Empty title="暂无匹配手册">
              上传 SINAMICS PDF 手册，或调整筛选条件。
            </Empty>
          )}
          {list.data && (
            <Pagination
              page={page}
              total={list.data.total}
              onChange={setPage}
            />
          )}
        </div>
        {working && (
          <p className="muted">正在自动更新构建进度，每 2 秒检查一次。</p>
        )}
      </div>
      {upload && (
        <UploadModal
          admin={user.role === "admin"}
          onClose={() => setUpload(false)}
          onSuccess={() => {
            setUpload(false);
            setPage(1);
            setQ("");
            setScope("");
            setStatus("");
            setSeries("");
            refresh();
          }}
        />
      )}{" "}
      {preview && (
        <Modal
          title={preview.file_name}
          wide
          onClose={() => setPreview(undefined)}
        >
          <PdfViewerPanel manualId={preview.id} />
        </Modal>
      )}
      {jobs && (
        <Modal
          title={`任务历史 · ${jobs.manual.document_number}`}
          onClose={() => setJobs(undefined)}
        >
          {jobs.items.length ? (
            jobs.items.map((job) => (
              <article className="job-history" key={job.id}>
                <div>
                  <Badge
                    tone={
                      job.status === "failed"
                        ? "red"
                        : job.status === "succeeded"
                          ? "green"
                          : "amber"
                    }
                  >
                    {job.status}
                  </Badge>
                  <span>{job.progress_pct}%</span>
                  <small>{dateTime(job.created_at)}</small>
                </div>
                <p>{job.log_summary}</p>
                {job.error_message && (
                  <p className="red-text">{job.error_message}</p>
                )}
              </article>
            ))
          ) : (
            <Empty title="暂无任务历史" />
          )}
        </Modal>
      )}
    </>
  );
}
function UploadModal({
  admin,
  onClose,
  onSuccess,
}: {
  admin: boolean;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [file, setFile] = useState<File>(),
    action = useAction();
  function choose(value?: File) {
    if (value && !value.name.toLowerCase().endsWith(".pdf")) {
      action.setError(new Error("请选择 .pdf 文件"));
      return;
    }
    setFile(value);
    action.setError(undefined);
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    void action.run(async () => {
      if (!file) throw new Error("请先选择 PDF 文件");
      const start = String(data.get("page_start") || ""),
        end = String(data.get("page_end") || "");
      if (!!start !== !!end || (start && Number(end) < Number(start)))
        throw new Error("起止页码须成对提供，结束页不小于开始页");
      if (!start) {
        data.delete("page_start");
        data.delete("page_end");
      }
      data.set("file", file);
      data.set("build_vectors", data.get("build_vectors") ? "true" : "false");
      await manualsApi.upload(data);
      onSuccess();
    });
  }
  return (
    <Modal
      title="上传 PDF 手册"
      onClose={() => {
        if (!action.busy) onClose();
      }}
    >
      <form onSubmit={submit} className="upload-form">
        <div
          className="upload-drop"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            if (!action.busy) choose(e.dataTransfer.files[0]);
          }}
        >
          <Upload size={28} />
          <strong>{file?.name || "拖放 PDF 文件到这里"}</strong>
          <span>或选择本地文件 · 默认上限 100 MB</span>
          <input
            aria-label="选择 PDF 文件"
            type="file"
            accept=".pdf,application/pdf"
            disabled={action.busy}
            onChange={(e) => choose(e.target.files?.[0])}
          />
        </div>
        <fieldset disabled={action.busy} className="form-grid">
          <label>
            作用域
            <select name="scope" defaultValue="private">
              <option value="private">私有 · 仅自己可见</option>
              {admin && <option value="global">全局 · 所有工程师可见</option>}
            </select>
          </label>
          <label>
            文档编号
            <input name="document_number" required placeholder="A5E03379753" />
          </label>
          <label>
            版次
            <input name="edition" required placeholder="04/2018" />
          </label>
          <label>
            语言
            <input name="language" required defaultValue="en" />
          </label>
          <label>
            设备系列
            <input name="device_series" required placeholder="G120_SIM" />
          </label>
          <label>
            控制单元
            <input
              name="control_units"
              required
              placeholder="CU240E-2，多项用逗号分隔"
            />
          </label>
          <label>
            固件版本
            <input
              name="firmware_versions"
              required
              placeholder="V4.7 SP10，多项用逗号分隔"
            />
          </label>
          <div />
          <label>
            起始页（可选）
            <input name="page_start" type="number" min={1} max={4294967295} />
          </label>
          <label>
            结束页（可选）
            <input name="page_end" type="number" min={1} max={4294967295} />
          </label>
          <label className="checkbox-field">
            <input name="build_vectors" type="checkbox" defaultChecked />
            构建向量索引
          </label>
        </fieldset>
        <p className="muted">
          不指定页码时，自动定位手册 4.2
          节。服务未配置向量模型时仍可使用规则检索。
        </p>
        <ErrorNotice error={action.error} />
        <button className="primary full" disabled={action.busy || !file}>
          {action.busy ? "正在上传…" : "上传并构建索引"}
        </button>
      </form>
    </Modal>
  );
}
