import { useCallback } from "react";
import { resolveManual } from "../api/manuals";
import { Empty, ErrorNotice, Loading, useAsync } from "./ui";
import PdfViewerPanel from "./PdfViewerPanel";
export interface CitationTarget {
  document_number: string;
  edition: string;
  pdf_page: number;
}
export default function CitationPreview({
  target,
}: {
  target: CitationTarget | null;
}) {
  const result = useAsync(
    useCallback(
      () =>
        target
          ? resolveManual(target.document_number, target.edition)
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
  return (
    <div>
      <div className="source-caption">
        <strong>{target.document_number}</strong>
        <span>
          版次 {target.edition} · 第 {target.pdf_page} 页
        </span>
      </div>
      <ErrorNotice error={result.error} />
      {result.loading ? (
        <Loading />
      ) : result.data ? (
        <PdfViewerPanel
          manualId={result.data.id}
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
