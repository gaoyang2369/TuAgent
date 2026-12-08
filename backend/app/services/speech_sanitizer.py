"""Deterministic spoken summary of a workspace Markdown answer."""

import re

GUIDE = "详细分析与图表已展示在屏幕上。"


def sanitize_for_speech(markdown: str) -> str:
    lines = []
    fence = ""
    in_table = False
    for source in markdown.splitlines():
        line = re.sub(r"^(?:\s*>\s*)+", "", source).strip()
        marker = re.match(r"^(\x60{3,}|~{3,})", line)
        if fence:
            if line.startswith(fence) and not line.strip(fence[0]).strip():
                fence = ""
            continue
        if marker:
            fence = marker[1]
            continue
        if "|" in line and (line.startswith("|") or line.count("|") >= 2):
            if not in_table:
                lines.append("详细数据表已显示在屏幕上。")
            in_table = True
            continue
        in_table = False
        lines.append(line)

    text = "\n".join(lines)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<[^>\n]+>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://[^\s，。；）)]+", "", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}\s+|[-*+]\s+|[-*_]{3,}$)", "", text)
    text = re.sub(r"[*_\x60~]", "", text)
    text = " ".join(text.split())
    if len(text) <= 260:
        return text
    conclusion = re.search(r"(?:综合健康结论|核心结论)[：:\s]*(.+)", text)
    body = conclusion[1] if conclusion else text
    sentences = re.findall(r"[^。！？!?]+[。！？!?]?", body)
    excerpt = "".join(sentences[:3])[:180].rstrip(" ，；：")
    return excerpt + ("" if excerpt.endswith(("。", "！", "？")) else "。") + GUIDE
