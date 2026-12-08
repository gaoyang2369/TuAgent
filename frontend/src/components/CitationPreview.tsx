import { useCallback, useState } from "react";
import { manualsApi, resolveManuals } from "../api/manuals";
import { Select } from "./primitives";
import type { ResolvedManual } from "../api/types";
import { Badge, Empty, ErrorNotice, Loading, useAsync } from "./ui";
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
  if (!target) return <Empty title="从证据定位原文">点击诊断证据中的文档页码，即可在此阅读对应 PDF。</Empty>;
  return <ResolvedCitation key={JSON.stringify([target.manual_id, target.document_number, target.edition])} target={target} />;
}
function ResolvedCitation({ target }: { target: CitationTarget }) {
  const [choice, setChoice] = useState("");
  const { manual_id, document_number, edition } = target;
  const result = useAsync(useCallback(async (): Promise<ResolvedManual[]> => {
    if (!manual_id) return resolveManuals(document_number, edition);
    const item = await manualsApi.get(manual_id);
    return [{ ...item, source: "manual", matched_by: "metadata",
      canonical_document_number: item.document_number, canonical_edition: item.edition,
      file_path: `/manuals/${item.id}/file` }];
  }, [manual_id, document_number, edition]));
  const selected = result.data?.find((item) => item.id === choice) ?? result.data?.[0];
  return (
    <div>
      <div className="source-caption">
        <strong>{target.document_number || selected?.document_number || "手册原文"}</strong>
        <span>
          版次 {target.edition || selected?.canonical_edition || selected?.edition || "待核验"} · 第 {target.pdf_page} 页
        </span>
      </div>
      {selected?.matched_by === "baseline" && <p className="citation-origin"><Badge>内置基线原件</Badge>引用已定位到系统内置手册。</p>}
      {selected?.matched_by === "sha256" && <p className="citation-origin"><Badge>文件指纹匹配</Badge>
        对应知识库原件：{selected.file_name}（登记编号 {selected.document_number} · {selected.edition}）</p>}
      {!result.loading && result.data && result.data.length > 1 && <Select aria-label="选择手册版次"
        value={selected?.id ?? ""} onChange={setChoice}
        options={result.data.map((item) => ({ value: item.id, label: `${item.canonical_edition || item.edition} · ${item.language} · ${item.file_name}` }))} />}
      <ErrorNotice error={result.error} />
      {result.loading ? (
        <Loading />
      ) : selected ? (
        <PdfViewerPanel
          key={`${selected.id}:${target.pdf_page}`}
          manualId={selected.id}
          filePath={selected.file_path}
          initialPage={target.pdf_page}
        />
      ) : (
        !result.error && (
          <Empty title="该引用尚无可预览的在线原件">
            当前账号可见的手册和系统基线中均未找到对应原件。请核对文档号与版次。
          </Empty>
        )
      )}
    </div>
  );
}
