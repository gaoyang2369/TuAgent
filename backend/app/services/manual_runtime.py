import asyncio
import json
from functools import partial
from itertools import zip_longest

from tuagent import ToolCall, ToolExecutor, ToolOutput, ToolRegistry
from tuagent.manual import register_manual_tools
from tuagent.manual.contracts import LookupArgs, SearchArgs
from tuagent.manual.retrieval import SearchPlan, search_codes
from tuagent.manual.vectors import OllamaEmbedder

from .manual_storage import INDEX_NAME, scope_dir


def index_dirs(settings, user_id, scope):
    private = scope_dir(settings.storage_dir, "private", user_id) / "index"
    if scope == "private":
        return (private,)
    shared = scope_dir(settings.storage_dir, "global", user_id) / "index"
    if (
        not (shared / INDEX_NAME).is_file()
        and (settings.default_manual_index_dir / INDEX_NAME).is_file()
    ):
        shared = settings.default_manual_index_dir
    return (shared, private) if scope == "all" else (shared,)


def identity(item):
    ref = item["reference"]
    return (
        ref["sha256"],
        ref["document_number"],
        ref["edition"],
        ref["language"],
        ref["pdf_page"],
        item.get("code"),
        item.get("kind"),
        item.get("excerpt"),
        item.get("meaning"),
        json.dumps(item["applicability"], sort_keys=True),
    )


def combined(args, results):
    for result in results:
        if result.is_error:
            return ToolOutput(result.content, result.details, True)
    pages = [
        result.details
        for result in results
        if result.details["status"] in {"ok", "ambiguous_version"}
    ]
    if not pages:
        best = next(
            (r for r in results if r.details["status"] != "empty_index"), results[0]
        )
        return ToolOutput(best.content, best.details)
    if len(pages) == 1:
        payload = pages[0]
    elif isinstance(args, SearchArgs):
        hits = {}
        for group in zip_longest(*(page["hits"] for page in pages)):
            for hit in group:
                if hit:
                    hits.setdefault(identity(hit), hit)
        payload = {**pages[0], "hits": list(hits.values())[: args.limit]}
    else:
        candidates = {}
        omitted = 0
        for page in pages:
            if page["status"] == "ok":
                items = [
                    {
                        key: page[key]
                        for key in ("reference", "meaning", "applicability")
                    }
                ]
            else:
                items = page["candidates"]
                omitted += page["candidate_count"] - len(items)
            for item in items:
                candidates.setdefault(identity(item), item)
        if len(candidates) == 1 and not omitted:
            payload = pages[0]
        else:
            payload = {
                k: v
                for k, v in pages[0].items()
                if k in {"code", "code_type", "simulation"}
            }
            payload.update(
                status="ambiguous_version",
                candidate_count=len(candidates) + omitted,
                candidates=list(candidates.values())[:4],
                message="多个版次包含该代码，请指定文档编号及版次。",
            )
    return ToolOutput(json.dumps(payload, ensure_ascii=False), details=payload)


def configure_manual_tools(agent, dirs, settings):
    embedder = (
        OllamaEmbedder(settings.ollama_base_url, settings.embedding_model)
        if settings.ollama_base_url and settings.embedding_model
        else None
    )
    if len(dirs) == 1 and embedder is None:
        return
    executors = []
    for path in dirs:
        registry = ToolRegistry()
        register_manual_tools(
            registry,
            index_dir=path,
            embedder=embedder,
            mode="rrf" if embedder else None,
            fallback_to_rules=True,
        )
        executors.append(ToolExecutor(registry))

    def wrapper(name, original):
        async def query(args, context):
            call = ToolCall(
                context.tool_call_id, name, args.model_dump_json(exclude_none=True)
            )
            results = await asyncio.gather(
                *(executor.execute(call) for executor in executors)
            )
            return combined(args, results)

        async def execute(args, context):
            if isinstance(args, SearchArgs) and len(executors) > 1:
                route = search_codes(args.query, args.code, args.limit)
                if route and len(route[0]) > 1:
                    codes, terms = route
                    # SDK comparison requires every code in one index. Compare their
                    # separately scoped hits when the manuals live in different indexes.
                    intent = SearchPlan(
                        terms, True, code_filter=True, comparison=True
                    ).intent

                    async def search_code(code):
                        scoped = args.model_copy(
                            update={"code": code, "query": terms or code}
                        )
                        page = await query(scoped, context)
                        if not page.is_error and page.details["status"] == "no_results":
                            # Preserve the SDK's intent-only comparison fallback.
                            phrase = code if intent == "title" else intent
                            return await query(
                                scoped.model_copy(update={"query": phrase}), context
                            )
                        return page

                    pages = await asyncio.gather(*(search_code(code) for code in codes))
                    for page in pages:
                        if page.is_error or page.details["status"] != "ok":
                            return page
                    return combined(args, pages)
            return await query(args, context)

        return execute

    for name, model in (
        ("lookup_drive_code", LookupArgs),
        ("search_manual", SearchArgs),
    ):
        agent.tools.wrap_handler(name, model, partial(wrapper, name))
