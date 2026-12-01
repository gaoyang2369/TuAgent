import { displayDeviceText } from "../lib/devices";
import { createContext, useContext, type ComponentProps } from "react";
import type { Source } from "../api/types";
import type { CitationHandler } from "./DiagnosisEvidencePanel";
import ReactMarkdown, { type ExtraProps } from "react-markdown";
import remarkGfm from "remark-gfm";
import ReportChart from "./ReportChart";
import { EvidenceReference, isEvidenceReference, ProseTable } from "./primitives";
const emptySources: Source[] = [];
const MarkdownStream = createContext({ source: "", isStreaming: false, sources: emptySources });
// Stable renderer identity preserves mounted charts as later Markdown tokens arrive.
function MarkdownPre({ children, node }: ComponentProps<"pre"> & ExtraProps) {
  const { source, isStreaming, sources } = useContext(MarkdownStream);
  const code = node?.children[0];
  if (code?.type === "element" && code.tagName === "code" &&
    Array.isArray(code.properties.className) && code.properties.className.includes("language-chart")) {
    const raw = code.children.map((child) => child.type === "text" ? child.value : "").join("");
    const block = source.slice(node?.position?.start.offset, node?.position?.end.offset);
    const lines = block.trimEnd().split("\n");
    const opening = lines[0].match(/^[\s>]*(`{3,}|~{3,})\s*chart(?:\s+.*)?\s*$/)?.[1];
    const closing = lines.at(-1)?.replace(/^[\s>]*/, "").trimEnd() ?? "";
    const fenceClosed = !!opening && lines.length > 1 && new RegExp(`^${opening[0]}{${opening.length},}$`).test(closing);
    return <ReportChart raw={raw} streaming={isStreaming} fenceClosed={fenceClosed} sources={sources} />;
  }
  return <pre>{children}</pre>;
}
type MarkdownNode = { type: string; value?: string; url?: string; children?: MarkdownNode[]; data?: { hProperties: Record<string, boolean> } };
function remarkFaultCodes({ sources }: { sources: Source[] }) {
  return (tree: MarkdownNode) => {
    const walk = (node: MarkdownNode) => {
      if (node.type === "inlineCode" && node.value && isEvidenceReference(node.value)) node.data = { hProperties: { "data-evidence-reference": true } };
      if (!node.children) return;
      node.children = node.children.flatMap((child) => {

        if (child.type !== "text" || !child.value) {
          walk(child);
          return [child];
        }
        child.value = displayDeviceText(child.value, sources);
        if (node.type === "link") return [child];
        const chunks: MarkdownNode[] = [];
        let offset = 0;
        for (const match of child.value.matchAll(/\[[A-Za-z0-9_.-]+\s*(?:[·,，:：;；|/]\s*|\s+)[pP]\.?\s*[1-9]\d*\]|\b[FA]\d{5}\b/g)) {
          const index = match.index!;
          if (index > offset)
            chunks.push({
              type: "text",
              value: child.value.slice(offset, index),
            });
          const citation = match[0].match(/^\[([A-Za-z0-9_.-]+)\s*(?:[·,，:：;；|/]\s*|\s+)[pP]\.?\s*([1-9]\d*)\]$/);
          chunks.push(citation ? {
            type: "link", url: `#manual-citation?document=${encodeURIComponent(citation[1])}&page=${citation[2]}`,
            children: [{ type: "text", value: match[0] }],
          } : node.type === "strong" ? { type: "text", value: match[0] } : { type: "strong", children: [{ type: "text", value: match[0] }] });
          offset = index + match[0].length;
        }
        if (!offset) return [child];
        if (offset < child.value.length)
          chunks.push({ type: "text", value: child.value.slice(offset) });
        return chunks;
      });
    };
    walk(tree);
  };
}
export default function Markdown({ children, onCitation, isStreaming = false, sources = emptySources }: { children: string; onCitation?: CitationHandler; isStreaming?: boolean; sources?: Source[] }) {
  return (
    <MarkdownStream.Provider value={{ source: children, isStreaming, sources }}>
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, [remarkFaultCodes, { sources }]]}
        components={{
          pre: MarkdownPre,
          a: ({ children, href, ...props }) => {
            const pdfLink = href?.match(/^\/api\/v1\/manuals\/([A-Za-z0-9-]+)\/file(?:#page=([1-9]\d*))?$/);
            if (pdfLink && onCitation) return <button className="citation-link" onClick={() =>
              onCitation("", "", Number(pdfLink[2] || 1), pdfLink[1])}>{children}</button>;
            if (href?.startsWith("#manual-citation?")) {
              const params = new URLSearchParams(href.split("?")[1]);
              return onCitation ? <button className="citation-link" onClick={() =>
                onCitation(params.get("document") || "", "", Number(params.get("page")))}>{children}</button> : <span>{children}</span>;
            }
            return <a {...props} href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
          },
          table: ({ children }) => <ProseTable>{children}</ProseTable>,
          code: ({ children, node, ...props }) => node?.properties["data-evidence-reference"] && typeof children === "string"
            ? <EvidenceReference value={children} sources={sources} /> : <code {...props}>{typeof children === "string" ? displayDeviceText(children, sources) : children}</code>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
    </MarkdownStream.Provider>
  );
}
