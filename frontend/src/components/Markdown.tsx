import { displayDeviceText } from "../lib/devices";
import type { CitationHandler } from "./DiagnosisEvidencePanel";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { EvidenceReference, isEvidenceReference, ProseTable } from "./primitives";
type MarkdownNode = { type: string; value?: string; url?: string; children?: MarkdownNode[]; data?: { hProperties: Record<string, boolean> } };
function remarkFaultCodes() {
  return (tree: MarkdownNode) => {
    const walk = (node: MarkdownNode) => {
      if (node.type === "inlineCode" && node.value && isEvidenceReference(node.value)) node.data = { hProperties: { "data-evidence-reference": true } };
      if (!node.children) return;
      node.children = node.children.flatMap((child) => {

        if (child.type !== "text" || !child.value) {
          walk(child);
          return [child];
        }
        child.value = displayDeviceText(child.value);
        if (node.type === "link") return [child];
        const chunks: MarkdownNode[] = [];
        let offset = 0;
        for (const match of child.value.matchAll(/\[[A-Za-z0-9_.-]+\s*·\s*P[1-9]\d*\]|\b[FA]\d{5}\b/g)) {
          const index = match.index!;
          if (index > offset)
            chunks.push({
              type: "text",
              value: child.value.slice(offset, index),
            });
          const citation = match[0].match(/^\[([A-Za-z0-9_.-]+)\s*·\s*P([1-9]\d*)\]$/);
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
export default function Markdown({ children, onCitation }: { children: string; onCitation?: CitationHandler }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkFaultCodes]}
        components={{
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
            ? <EvidenceReference value={children} /> : <code {...props}>{typeof children === "string" ? displayDeviceText(children) : children}</code>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
