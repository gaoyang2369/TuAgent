import { useCallback, useState } from "react";
import { manualsApi, resolveManuals } from "../api/manuals";
import { Select } from "./primitives";
import { Empty, ErrorNotice, Loading, useAsync } from "./ui";
import PdfViewerPanel from "./PdfViewerPanel";
export interface CitationTarget {
  document_number: string;
  edition: string;
  pdf_page: number;
  manual_id?: string;
}
export default function CitationPreview({
  target,
}: {
  target: CitationTarget | null;
}) {
  const [choice, setChoice] = useState<{ target: CitationTarget; id: string }>();
  const result = useAsync(
    useCallback(
      () =>
        target
          ? target.manual_id ? manualsApi.get(target.manual_id).then((item) => [item]) : resolveManuals(target.document_number, target.edition)
          : Promise.resolve(null),
      [target],
    ),
  );
  if (!target)
    return (
      <Empty title="从证据定位原文">
        点击诊断证据中的文档页码，即可在此阅读对应 PDF。
      </Empty>
    );
  const selected = result.data?.find((item) => choice?.target === target && item.id === choice.id) ?? result.data?.[0];
  return (
    <div>
      <div className="source-caption">
        <strong>{target.document_number || selected?.document_number || "手册原文"}</strong>
        <span>
          版次 {target.edition || selected?.edition || "待核验"} · 第 {target.pdf_page} 页
        </span>
      </div>
      {!result.loading && result.data && result.data.length > 1 && <Select aria-label="选择手册版次"
        value={selected?.id ?? ""} onChange={(id) => setChoice({ target, id })}
        options={result.data.map((item) => ({ value: item.id, label: `${item.edition} · ${item.language} · ${item.file_name}` }))} />}
      <ErrorNotice error={result.error} />
      {result.loading ? (
        <Loading />
      ) : selected ? (
        <PdfViewerPanel
          key={`${selected.id}:${target.pdf_page}`}
          manualId={selected.id}
          initialPage={target.pdf_page}
        />
      ) : (
        !result.error && (
          <Empty title="该引用尚无可预览的在线原件">
            此文档可能来自本地基线索引，或不在当前账号可见的手册中。请在知识库上传相同文档号与版次的
            PDF 后查看。原引用信息仍保留。
          </Empty>
        )
      )}
    </div>
  );
}
