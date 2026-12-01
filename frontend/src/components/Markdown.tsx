import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[] };
function remarkFaultCodes() {
  return (tree: MarkdownNode) => {
    const walk = (node: MarkdownNode) => {
      if (!node.children || node.type === "strong") return;
      node.children = node.children.flatMap((child) => {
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
          code: ({ children, ...props }) => <code {...props}>{children}</code>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
