export function speechText(markdown: string): string {
  const lines: string[] = [];
  let fence = "", inTable = false;
  const sourceLines = markdown.split(/\r?\n/).map((line) => line.replace(/^(?:\s*>\s*)+/, "").trim());
  for (const [i, line] of sourceLines.entries()) {
    const marker = line.match(/^(\x60{3,}|~{3,})/);
    if (fence) {
      if (line.startsWith(fence) && [...line].every((c) => c === fence[0])) fence = "";
      continue;
    }
    if (marker) { fence = marker[1]; continue; }
    const next = sourceLines[i + 1] ?? "";
    if (line.includes("|") && (inTable || line.startsWith("|") || line.split("|").length > 2 ||
        (next.includes("|") && /^[:|\s-]+$/.test(next)))) {
      if (!inTable) lines.push("详细数据表已显示在屏幕上。");
      inTable = true;
      continue;
    }
    inTable = false;
    lines.push(line);
  }
  const text = lines.join("\n")
    .replace(/!\[[^\]]*\]\([^)]*\)|<[^>\n]+>/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/[^\s，。；）)]+/g, "")
    .replace(/^\s*(?:#{1,6}\s+|[-*+]\s+|[-*_]{3,}$)/gm, "")
    .replace(/[*_\x60~]/g, "").replace(/\s+/g, " ").trim();
  if (text.length <= 260) return text;
  const body = text.match(/(?:综合健康结论|核心结论)[：:\s]*(.+)/)?.[1] ?? text;
  const excerpt = (body.match(/[^。！？!?]+[。！？!?]?/g) ?? []).slice(0, 3).join("").slice(0, 180).replace(/[ ，；：]+$/, "");
  return excerpt + (/[。！？]$/.test(excerpt) ? "" : "。") + "详细分析与图表已展示在屏幕上。";
}
