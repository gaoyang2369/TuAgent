"""Ask the configured generation model to diagnose a read-only simulator window."""

import argparse
import asyncio
from pathlib import Path

from openai import AsyncOpenAI

from live_chat_completions import _read_key
from tuagent.diagnosis import run_diagnosis
from tuagent.diagnosis_report import save_diagnosis
from tuagent.providers import ChatCompletionsProvider
from tuagent.telemetry.contracts import WindowArgs
from tuagent.telemetry.mysql import TABLES


async def run(args, window):
    key = _read_key(args.env_file)
    async with AsyncOpenAI(
        api_key=key, base_url=args.base_url, timeout=90, max_retries=1
    ) as client:
        provider = ChatCompletionsProvider(
            args.model,
            client=client,
            extra_body={"thinking": {"type": "disabled"}}
            if args.model == "deepseek-flash"
            else None,
        )
        record = await run_diagnosis(
            provider,
            window,
            args.index_dir,
            args.question,
            model_name=args.model,
            env_file=args.env_file,
            manual_pilot=args.manual_pilot,
        )
    report, evidence = save_diagnosis(record, args.out)
    print(
        record["status"], record["error_code"] or "", report or "", evidence, flush=True
    )
    return report is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=TABLES, required=True)
    parser.add_argument("--start-ms", type=int)
    parser.add_argument("--end-ms", type=int)
    parser.add_argument("--last-seconds", type=int)
    parser.add_argument("--question", default="这段时间最近一次跳闸是怎么回事")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--base-url", default="https://api.deepseek.com")
    parser.add_argument("--env-file", type=Path, default=Path(".env.local"))
    parser.add_argument("--index-dir", type=Path, default=Path(".manual/index"))
    parser.add_argument("--manual-pilot", action="store_true")
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Markdown path; JSON receipts saved alongside",
    )
    args = parser.parse_args()
    if args.out.suffix.lower() != ".md":
        parser.error("--out must be a Markdown (.md) path")
    window = WindowArgs(
        table_name=args.source,
        start_ms=args.start_ms,
        end_ms=args.end_ms,
        last_seconds=args.last_seconds,
    )
    window.require_window()
    return asyncio.run(run(args, window))


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
