import { useSearch, useSearchFilter } from "../lib/useSearch";
import ConfirmModal, { type Confirmation } from "../components/ConfirmModal";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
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
import type { Job, Manual, User, DeviceAccess } from "../api/types";
import { hasPermission, useAuth } from "../store/auth";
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
import { Select, Tooltip } from "../components/primitives";
const statusNames = {
  pending: "等待构建",
  indexing: "构建中",
  ready: "已就绪",
  failed: "构建失败",
};
export function canManageManual(
  manual: Manual,
  user: User & Partial<DeviceAccess>,
) {
  return manual.scope === "global"
    ? hasPermission(user, "manual:manage_global")
    : manual.owner_id === user.id && hasPermission(user, "manual:manage_private");
}
export default function ManualsPage() {
  const { q, setQ, query, page, setPage, reset } = useSearch();
  const { value: series, setValue: setSeries, query: seriesQuery, reset: resetSeries } = useSearchFilter(setPage);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const user = useAuth((s) => s.user),
    [scope, setScope] = useState(""),
    [status, setStatus] = useState(""),
    [revision, setRevision] = useState(0),
    [upload, setUpload] = useState(false),
    [preview, setPreview] = useState<Manual>(),
    [jobs, setJobs] = useState<{ manual: Manual; items: Job[] }>();
  const canUpload = hasPermission(user, "manual:manage_private");
  const list = useAsync(
      useCallback(() => {
        void revision;
        return manualsApi.list({
          q: query,
          scope: canUpload ? scope : "global",
          status,
          device_series: seriesQuery,
          page,
        });
      }, [query, scope, status, seriesQuery, page, revision, canUpload]),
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
  if (!user) return null;
  const refresh = () => setRevision((v) => v + 1);
  return (
    <>
      <header className="page-header compact-header">
        <h1>PDF 知识库</h1>
        {canUpload && <button className="primary" onClick={() => setUpload(true)}>
          <Upload size={17} />
          上传 PDF 手册
        </button>}
      </header>
      <div className="page-content">
        <p className="manual-index-note"><BookOpen size={15} aria-hidden="true" />
          索引列显示上次发布的内容。向量服务不可用时，查询可回退到规则检索。
        </p>
        <div className="filter-bar">
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="搜索手册"
              placeholder="文件名、文档编号或版次"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
              }}
            />
          </div>
          {canUpload && <Select
            aria-label="手册作用域"
            value={scope}
            onChange={(value) => {
              setScope(value);
              setPage(1);
            }}
            options={[{ value: "", label: "全部作用域" }, { value: "global", label: "全局手册" },
              { value: "private", label: "我的私有手册" }]}
          />}
          <Select
            aria-label="构建状态"
            value={status}
            onChange={(value) => {
              setStatus(value);
              setPage(1);
            }}
            options={[{ value: "", label: "全部状态" },
              ...Object.entries(statusNames).map(([value, label]) => ({ value, label }))]}
          />
          <input
            aria-label="设备系列筛选"
            placeholder="设备系列"
            value={series}
            onChange={(e) => {
              setSeries(e.target.value);
            }}
          />
          <Tooltip content="刷新手册" side="top"><button onClick={refresh} aria-label="刷新手册">
            <RefreshCw size={17} />
          </button></Tooltip>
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
                  <th>最近构建</th>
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
                        {!manual.indexed_entries_count
                          ? "尚未建成索引"
                          : manual.has_vectors
                            ? "含向量索引"
                            : "仅规则索引"}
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
                        <Tooltip content="预览 PDF" side="top"><button
                          aria-label={`预览 ${manual.file_name}`}
                          onClick={() => setPreview(manual)}
                        >
                          <BookOpen size={16} />
                        </button></Tooltip>
                        <Tooltip content="任务历史" side="top"><button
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
                        </button></Tooltip>
                        {canManageManual(manual, user) && (
                          <>
                            <Tooltip content="重建索引" side="top"><button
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
                            </button></Tooltip>
                            <Tooltip content="删除手册" side="top"><button
                              aria-label={`删除 ${manual.file_name}`}
                              disabled={
                                action.busy ||
                                ["pending", "indexing"].includes(manual.status)
                              }
                              onClick={() => {
                                setConfirmation({ title: "删除手册", message: `删除 ${manual.file_name} 及其索引？`, action: async () => {
                                    await manualsApi.delete(manual.id);
                                    refresh();
                                  } });
                              }}
                            >
                              <Trash2 size={16} />
                            </button></Tooltip>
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
              {canUpload ? "上传 SINAMICS PDF 手册，或调整筛选条件。" : "可调整筛选条件查看全局手册。"}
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
      {confirmation && <ConfirmModal {...confirmation} onClose={() => setConfirmation(null)} />}
      {canUpload && upload && (
        <UploadModal
          admin={hasPermission(user, "manual:manage_global")}
          onClose={() => setUpload(false)}
          onSuccess={() => {
            setUpload(false);
            reset();
            setScope("");
            setStatus("");
            resetSeries();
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
const metadataDefaults = {
  document_number: "", edition: "", language: "en", device_series: "",
  control_units: "", firmware_versions: "",
};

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
    [scope, setScope] = useState("private"),
    action = useAction();
  const [edits, setEdits] = useState<Partial<typeof metadataDefaults>>({});
  const [suggestions, setSuggestions] = useState<Partial<typeof metadataDefaults>>({});
  const [notice, setNotice] = useState("");
  const inspection = useRef<AbortController | null>(null);
  useEffect(() => () => inspection.current?.abort(), []);

  function field(name: keyof typeof metadataDefaults) {
    return { name, value: edits[name] ?? suggestions[name] ?? metadataDefaults[name],
      onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
        setEdits((previous) => ({ ...previous, [name]: event.target.value })) };
  }
  async function choose(value?: File) {
    inspection.current?.abort();
    setSuggestions({});
    setNotice("");
    setFile(undefined);
    if (value && !value.name.toLowerCase().endsWith(".pdf")) {
      action.setError(new Error("请选择 .pdf 文件"));
      return;
    }
    setFile(value);
    action.setError(undefined);
    if (!value) return;
    const controller = new AbortController();
    inspection.current = controller;
    setNotice("正在识别 PDF 手册元数据…");
    try {
      const { detected, matches_baseline } = await manualsApi.inspect(value, controller.signal);
      if (controller.signal.aborted) return;
      const fields = Object.fromEntries(Object.entries(detected)
        .map(([key, entry]) => [key, Array.isArray(entry) ? entry.join(", ") : entry])
        .filter(([, entry]) => entry));
      setSuggestions(fields);
      setNotice(matches_baseline ? "该 PDF 与系统内置 G120 基线手册同源，已支持在线原文溯源，可继续上传并独立归档。"
        : Object.keys(fields).length ? "已自动识别手册信息，提交前可按需微调。" : "");
    } catch {
      if (!controller.signal.aborted) setNotice("");
    }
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
        {notice && <p role="status" className="inspect-notice">{notice}</p>}
        <fieldset disabled={action.busy} className="form-grid">
          <label>
            作用域
            <Select name="scope" aria-label="作用域" value={scope} onChange={setScope} disabled={action.busy}
              options={[{ value: "private", label: "私有 · 仅自己可见" },
                ...(admin ? [{ value: "global", label: "全局 · 所有账号可见" }] : [])]} />
          </label>
          <label>
            文档编号
            <input {...field("document_number")} required placeholder="A5E03379753" />
          </label>
          <label>
            版次
            <input {...field("edition")} required placeholder="04/2018" />
          </label>
          <label>
            语言
            <input {...field("language")} required />
          </label>
          <label>
            设备系列
            <input {...field("device_series")} required placeholder="SINAMICS G120" />
          </label>
          <label>
            控制单元
            <input
              {...field("control_units")}
              required
              placeholder="CU240E-2，多项用逗号分隔"
            />
          </label>
          <label>
            固件版本
            <input
              {...field("firmware_versions")}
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
