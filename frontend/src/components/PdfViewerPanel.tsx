import { useEffect, useRef, useState } from "react";
import { Select } from "./primitives";
import {
  getDocument,
  GlobalWorkerOptions,
  type PDFDocumentProxy,
  type RenderTask,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { API_BASE, request } from "../api/client";
import { useAuth } from "../store/auth";
import { ErrorNotice, Loading } from "./ui";
GlobalWorkerOptions.workerSrc = workerUrl;
export default function PdfViewerPanel({
  manualId,
  filePath = `/manuals/${manualId}/file`,
  initialPage = 1,
}: {
  manualId: string;
  filePath?: string;
  initialPage?: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null),
    [document, setDocument] = useState<PDFDocumentProxy>(),
    [page, setPage] = useState(initialPage),
    [scale, setScale] = useState(1),
    [error, setError] = useState<unknown>(),
    [loading, setLoading] = useState(true),
    [version, setVersion] = useState(0);
  const token = useAuth((state) => state.accessToken);
  useEffect(() => {
    setPage(initialPage);
  }, [initialPage, filePath]);
  useEffect(() => {
    let active = true,
      task: ReturnType<typeof getDocument> | undefined;
    const controller = new AbortController();
    setDocument(undefined);
    setError(undefined);
    setLoading(true);
    void (async () => {
      // A tiny authenticated range probe passes expiry through the shared refresh lock.
      const probe = await request(filePath, {
        headers: { Range: "bytes=0-0" },
        signal: controller.signal,
      });
      await probe.body?.cancel();
      if (!active) return;
      task = getDocument({
        url: `${API_BASE}${filePath}`,
        httpHeaders: {
          Authorization: `Bearer ${useAuth.getState().accessToken}`,
        },
        disableAutoFetch: true,
        disableStream: true,
        rangeChunkSize: 65536,
      });
      const pdf = await task.promise;
      if (active) {
        setDocument(pdf);
        setPage((p) => Math.max(1, Math.min(p, pdf.numPages)));
      }
    })()
      .catch((e: unknown) => {
        if (active) setError(e);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
      void task?.destroy();
    };
  }, [filePath, token, version]);
  useEffect(() => {
    if (!document) return;
    let active = true,
      render: RenderTask | undefined;
    void document
      .getPage(page)
      .then(async (pdfPage) => {
        if (!active || !canvas.current) return;
        const viewport = pdfPage.getViewport({ scale }),
          target = canvas.current;
        const ratio = window.devicePixelRatio || 1;
        target.width = viewport.width * ratio;
        target.height = viewport.height * ratio;
        target.style.width = `${viewport.width}px`;
        target.style.height = `${viewport.height}px`;
        render = pdfPage.render({
          canvas: target,
          viewport,
          transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined,
        });
        await render.promise;
      })
      .catch((e: unknown) => {
        if (active) setError(e);
      });
    return () => {
      active = false;
      render?.cancel();
    };
  }, [document, page, scale]);
  return (
    <div className="pdf-viewer">
      <div className="pdf-toolbar">
        <button
          disabled={!document || page <= 1}
          onClick={() => setPage(page - 1)}
        >
          上一页
        </button>
        <label>
          页码{" "}
          <input
            aria-label="PDF 页码"
            type="number"
            min={1}
            max={document?.numPages || 1}
            value={page}
            onChange={(e) =>
              setPage(
                Math.max(
                  1,
                  Math.min(
                    Number(e.target.value) || 1,
                    document?.numPages || 1,
                  ),
                ),
              )
            }
          />
        </label>
        <span>/ {document?.numPages || "—"}</span>
        <button
          disabled={!document || page >= document.numPages}
          onClick={() => setPage(page + 1)}
        >
          下一页
        </button>
        <Select size="sm" aria-label="PDF 缩放" value={String(scale)} onChange={(value) => setScale(Number(value))}
          options={[0.5, 0.75, 1, 1.25, 1.5, 2].map((value) => ({ value: String(value), label: `${value * 100}%` }))} />
      </div>
      <ErrorNotice error={error} />
      {error ? (
        <button onClick={() => setVersion((v) => v + 1)}>重新加载 PDF</button>
      ) : null}
      {loading && <Loading text="正在读取手册原文…" />}
      <div className="pdf-canvas">
        <canvas ref={canvas} aria-label={`PDF 第 ${page} 页`} />
      </div>
    </div>
  );
}
