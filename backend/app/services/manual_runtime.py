import asyncio
import json
from dataclasses import replace
from functools import partial
from itertools import zip_longest
from time import perf_counter

from tuagent import ToolCall, ToolExecutor, ToolRegistry
from tuagent.manual import register_manual_tools
from tuagent.manual.contracts import LookupArgs, SearchArgs
from tuagent.manual.retrieval import SearchPlan, search_codes
from tuagent.manual.tools import _output as manual_output
from tuagent.manual.vectors import OllamaEmbedder

from .manual_service import visible_references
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


def _route(result, source=None, elapsed_ms=None, code=None):
    page = result.details or {}
    return {
        "source": source,
        "code": code,
        "status": page.get("status") or result.error_code,
        "is_error": result.is_error,
        "requested_mode": page.get("requested_mode"),
        "actual_mode": page.get("actual_mode"),
        "fallback_reason": page.get("fallback_reason"),
        "elapsed_ms": elapsed_ms,
        "hit_count": len(page.get("hits", [])),
    }


def _summary(routes, key):
    values = {r[key] for r in routes if r.get(key)}
    return "mixed" if len(values) > 1 else next(iter(values), None)


def _references(result):
    page = result.details
    if page["status"] not in {"ok", "ambiguous_version"}:
        return []
    source = page["routes"][0]["source"]
    items = page.get("hits") or page.get("candidates") or [page]
    return [((source, item["reference"]["sha256"]), item) for item in items]


def _checked(result, allowed, required_codes):
    refs = _references(result)
    kept = [item for key, item in refs if key in allowed]
    if len(kept) == len(refs):
        return result

    page = result.details
    routes = page["routes"]
    route = routes[0]
    # Keep the SDK's ambiguity and total candidate count even if only one
    # candidate remains visible. Comparisons still need every requested code.
    if kept and (
        not required_codes or required_codes.issubset(hit["code"] for hit in kept)
    ):
        field = "hits" if "hits" in page else "candidates"
        page = {**page, field: kept}
        page.pop("matching_passages", None)
        route.update(status="partial", hit_count=len(page.get("hits", [])))
        return replace(result, content="", details=page)

    route.update(status="access_revoked", is_error=True, hit_count=0)
    return replace(
        result,
        content="",
        details={"status": "access_revoked", "routes": routes},
        is_error=True,
        error_code="access_revoked",
    )


def combined(args, results, *, require_all=False):
    routes = [
        route
        for result in results
        for route in (result.details.get("routes") or [_route(result)])
    ]
    pages = [
        r.details
        for r in results
        if not r.is_error and r.details["status"] in {"ok", "ambiguous_version"}
    ]
    error = next((r for r in results if r.is_error), None)
    if not pages or (require_all and len(pages) != len(results)):
        missing = [r for r in results if r.details["status"] != "ok"]
        best = error or next(
            (r for r in missing if r.details["status"] != "empty_index"), missing[0]
        )
        payload = best.details
    elif len(pages) == 1:
        payload = pages[0]
    elif isinstance(args, SearchArgs):
        hits = {}
        for group in zip_longest(*(page["hits"] for page in pages)):
            for hit in group:
                if hit:
                    hits.setdefault(identity(hit), hit)
        payload = {"status": "ok", "hits": list(hits.values())[: args.limit]}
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
    # Keep routing and SDK diagnostics out of model-visible evidence.
    payload = {
        k: v
        for k, v in payload.items()
        if k not in {"routes", "ranking_diagnostics", "fallback_message"}
    }
    failed = bool(error and (not pages or require_all))
    if not failed and any(
        r["is_error"] or r.get("status") == "partial" for r in routes
    ):
        payload["partial"] = True
    if isinstance(args, SearchArgs):
        actual = _summary(routes, "actual_mode")
        payload.update(
            requested_mode=_summary(routes, "requested_mode"),
            actual_mode=actual,
            retrieval_mode=actual,
            fallback_reason=_summary(routes, "fallback_reason"),
        )
    output = manual_output(payload, is_error=failed)
    return replace(
        output,
        details={**payload, "routes": routes},
        error_code=error.error_code if failed else None,
    )


def configure_manual_tools(agent, dirs, settings, *, sessions=None, user_id=None):
    embedder = (
        OllamaEmbedder(settings.ollama_base_url, settings.embedding_model)
        if settings.ollama_base_url and settings.embedding_model
        else None
    )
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
        if path == settings.default_manual_index_dir:
            source = "baseline"
        elif path == scope_dir(settings.storage_dir, "global", None) / "index":
            source = "global"
        else:
            source = "private"
        executors.append((source, ToolExecutor(registry)))

    def wrapper(name, original):
        async def query(args, context):
            call = ToolCall(
                context.tool_call_id, name, args.model_dump_json(exclude_none=True)
            )

            async def timed(source, executor):
                start = perf_counter()
                result = await executor.execute(call)
                route = _route(
                    result, source, round((perf_counter() - start) * 1000, 3), args.code
                )
                details = result.details or {"status": result.error_code}
                return replace(result, details={**details, "routes": [route]})

            return await asyncio.gather(*(timed(*entry) for entry in executors))

        async def execute(args, context):
            route = (
                search_codes(args.query, args.code, args.limit)
                if isinstance(args, SearchArgs)
                else None
            )
            codes, terms = route or ((), "")
            if len(executors) > 1 and len(codes) > 1:
                # SDK comparison requires every code in one index. Compare their
                # separately scoped hits when the manuals live in different indexes.
                intent = SearchPlan(
                    terms, True, code_filter=True, comparison=True
                ).intent

                async def search_code(code):
                    scoped = args.model_copy(
                        update={"code": code, "query": terms or code}
                    )
                    results = await query(scoped, context)
                    statuses = {r.details["status"] for r in results}
                    if "no_results" in statuses and statuses <= {
                        "no_results",
                        "empty_index",
                    }:
                        # Keep the empty routes alongside the intent-only retry.
                        phrase = code if intent == "title" else intent
                        retry = scoped.model_copy(update={"query": phrase})
                        results.extend(await query(retry, context))
                    return results

                groups = await asyncio.gather(*(search_code(code) for code in codes))
            else:
                groups = [await query(args, context)]

            # Wait for every scope, code and retry before checking access. Keep
            # sources separate until after filtering, even for identical PDFs.
            if sessions is not None:
                references = {
                    key for group in groups for r in group for key, _ in _references(r)
                }
                allowed = await visible_references(sessions, user_id, references)
                required = set(codes) if len(groups) == 1 else set()
                groups = [
                    [_checked(r, allowed, required) for r in group] for group in groups
                ]

            pages = [combined(args, group) for group in groups]
            return (
                combined(args, pages, require_all=True) if len(pages) > 1 else pages[0]
            )

        return execute

    for name, model in (
        ("lookup_drive_code", LookupArgs),
        ("search_manual", SearchArgs),
    ):
        agent.tools.wrap_handler(name, model, partial(wrapper, name))
