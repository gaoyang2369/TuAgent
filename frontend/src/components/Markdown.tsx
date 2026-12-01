import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { EvidenceReference, isEvidenceReference, ProseTable } from "./primitives";
type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[]; data?: { hProperties: Record<string, boolean> } };
function remarkFaultCodes() {
  return (tree: MarkdownNode) => {
    const walk = (node: MarkdownNode) => {
      if (node.type === "inlineCode" && node.value && isEvidenceReference(node.value)) node.data = { hProperties: { "data-evidence-reference": true } };
      if (!node.children) return;
      node.children = node.children.flatMap((child) => {
        if (node.type === "strong" && child.type === "text") return [child];
        if (child.type !== "text" || !child.value) {
          walk(child);
          return [child];
        }
        const chunks: MarkdownNode[] = [];
        let offset = 0;
        for (const match of child.value.matchAll(/\b[FA]\d{5}\b/g)) {
          const index = match.index!;
          if (index > offset)
            chunks.push({
              type: "text",
              value: child.value.slice(offset, index),
            });
          chunks.push({
            type: "strong",
            children: [{ type: "text", value: match[0] }],
          });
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
export default function Markdown({ children }: { children: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkFaultCodes]}
        components={{
          a: ({ children, ...props }) => (
            <a {...props} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
          table: ({ children }) => <ProseTable>{children}</ProseTable>,
          code: ({ children, node, ...props }) => node?.properties["data-evidence-reference"] && typeof children === "string"
            ? <EvidenceReference value={children} /> : <code {...props}>{children}</code>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
