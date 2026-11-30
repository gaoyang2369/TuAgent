"""Verify the delivered Markdown against its tool receipts and original manual."""

import argparse
import hashlib
import json
from pathlib import Path

from tuagent.diagnosis import event_question
from tuagent.diagnosis.report import (
    event_scan,
    interpretation,
    manual_evidence,
    mechanical_facts,
    stop_report,
    text_sha256,
)
from tuagent.diagnosis.voltage import sample_key, voltage_read
from tuagent.telemetry.contracts import WindowArgs


def verify(record: dict, markdown: str, pdf: Path) -> dict:
    if record["status"] != "completed":
        raise ValueError("取证记录未完成")
    provenance = record["provenance"]
    if text_sha256(record["report"]) != provenance["report_sha256"]:
        raise ValueError("生成原文与归档的生成版本不一致")
    scope = WindowArgs.model_validate(record["window"])
    intent = event_question(record["question"])
    if not intent or intent.count_only or intent.voltage_only:
        raise ValueError("该验收场景需要最近一次停机的原因诊断")
    receipts = record["receipts"]
    scan = event_scan(
        receipts, scope, code_field=intent.field, target_code=intent.target
    )
    if not scan or not scan.latest or scan.latest["code"] != "F30002":
        raise ValueError("请求窗未确认最近一次触发为 F30002")
    t = scan.latest["trigger"]["timestamp_ms"]
    read = voltage_read(receipts, scope, t - 30000, t + 30001)
    if not read.complete:
        raise ValueError("缺少完整的 T±30 秒母线电压行或分页终点")
    if sample_key(scan.latest["trigger"]) not in read.points:
        raise ValueError("完整电压采样中找不到事件引用的触发行")
    if not mechanical_facts(receipts, scope, scan.latest)[1]:
        raise ValueError("该减速回馈验收场景缺少触发前的负轴功率采样")
    expected = stop_report(receipts, scope, scan, record["report"]) + "\n"
    if markdown != expected:
        raise ValueError("Markdown 正文与工具记录不一致")
    if text_sha256(markdown) != provenance["markdown_sha256"]:
        raise ValueError("Markdown 与本次归档的交付版本不一致")
    if "markdown" in record and record["markdown"] != markdown:
        raise ValueError("目标 Markdown 与 JSON 中保存的整理稿不一致")
    preferred, _ = interpretation(record["report"])
    manual = manual_evidence(receipts, "F30002", preferred)
    if not manual or "motor regenerates too much energy." not in manual.quote:
        raise ValueError("缺少同码的再生能量原因引文")
    heading, ref, cause = manual.heading, manual.reference, manual.quote
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != ref["sha256"]:
        raise ValueError("PDF 文件与检索引用的版本不一致")
    from pypdf import PdfReader

    pages = PdfReader(pdf).pages
    title_page = " ".join(
        pages[heading["reference"]["pdf_page"] - 1].extract_text().split()
    )
    cause_page = " ".join(pages[ref["pdf_page"] - 1].extract_text().split())
    if (
        f"F30002 {heading['meaning']}" not in title_page
        or cause not in cause_page.partition("F30003")[0]
    ):
        raise ValueError("未在引用的 PDF 页及 F30002 条目中找到标题和原因原文")
    peak = max(
        sorted(read.valid, key=sample_key), key=lambda p: p["values"]["dc_voltage"]
    )
    return {
        "event": scan.latest["ref"],
        "valid_points": len(read.valid),
        "peak_V": peak["values"]["dc_voltage"],
        "beijing": peak["time_beijing"],
        "id": peak["id"],
        "first_peak": peak["ref"],
        "negative_power": True,
        "cause": cause,
        "reference": ref,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record", type=Path, default=Path("docs/diagnosis/F30002.record.json")
    )
    parser.add_argument(
        "--markdown",
        "--report",
        type=Path,
        help="Defaults to the Markdown beside the record",
    )
    parser.add_argument(
        "--pdf", type=Path, default=Path(".manual/g120-cu240be-2-0223-en.pdf")
    )
    args = parser.parse_args()
    target = args.markdown or args.record.with_name(
        args.record.stem.removesuffix(".record") + ".md"
    )
    record = json.loads(args.record.read_text(encoding="utf-8-sig"))
    result = verify(record, target.read_text(encoding="utf8"), args.pdf)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
