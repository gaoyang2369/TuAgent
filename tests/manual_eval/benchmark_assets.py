"""Read-only checks for the frozen corpus and optional vector route."""

import hashlib
import sqlite3
from collections import defaultdict
from pathlib import Path

from tuagent.manual.index import ManualIndexError, read_index, read_manuals
from tuagent.manual.vectors import (
    DOCUMENT_TEMPLATE,
    QUERY_TEMPLATE,
    VECTOR_FILENAME,
    OllamaEmbedder,
    VectorError,
    _load,
    corpus,
)

if __package__:
    from .evaluate import evidence_sources, normalize
else:
    from evaluate import evidence_sources, normalize


def file_sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def label_ids(documents, dataset):
    by_location = defaultdict(list)
    for sid, (manual, row) in zip(documents.ids, documents.passages, strict=True):
        if manual.sha256 == dataset["pdf_sha256"]:
            by_location[row["code"], row["kind"], row["page"]].append(
                (sid, normalize(row["text"]))
            )
    labels = {}
    for case in dataset["questions"]:
        groups = []
        for group in case.get("evidence", []):
            ids = set()
            for code, kind, page, phrase in group:
                matches = {
                    sid
                    for sid, text in by_location[code, kind, page]
                    if normalize(phrase) and normalize(phrase) in text
                }
                if not matches:
                    raise ValueError("unverified alternative")
                ids.update(matches)
            if not ids:
                raise ValueError("empty evidence group")
            groups.append(sorted(ids))
        labels[case["id"]] = groups
    return labels


def shared_assets(pdf, index, dataset, protocol, actual):
    errors = []
    for path, key in ((pdf, "pdf"), (index / "manuals.sqlite3", "index")):
        try:
            actual[key + "_sha256"] = file_sha(path)
        except FileNotFoundError:
            errors.append(key + "_missing")
        except OSError:
            errors.append(key + "_unreadable")
    if "pdf_sha256" in actual and actual["pdf_sha256"] != protocol["pdf_sha256"]:
        errors.append("pdf_mismatch")
    if errors:
        return errors, None
    try:
        with read_index(index) as db:
            if db is None:
                return ["index_empty"], None
            documents = corpus(db, read_manuals(db))
        actual["corpus_sha256"] = documents.sha256
        if documents.sha256 != protocol["corpus_sha256"]:
            return ["corpus_mismatch"], None
        sources = evidence_sources(index, dataset)
        labels = label_ids(documents, dataset)
    except (ManualIndexError, sqlite3.Error, OSError):
        return ["index_invalid"], None
    except ValueError:
        return ["evidence_mismatch"], None
    return [], (documents, labels, sources)


def vector_assets(index, documents, protocol, url, model, settings, actual):
    """Never construct a client before all local checks pass. The SDK checks live
    digest on warmup and on every embedding via digest_ttl_seconds=0.
    """
    if not url:
        return "embedding_not_configured", None
    if model != protocol["embedding_model"]:
        return "embedding_model_mismatch", None
    try:
        cache = _load(index / VECTOR_FILENAME)
    except VectorError as exc:
        return exc.reason, None
    manifest = cache.manifest
    actual.update(
        {
            key: manifest.get(key)
            for key in ("matrix_sha256", "model_digest", "dimension", "corpus_sha256")
        }
    )
    if (
        manifest.get("corpus_sha256") != documents.sha256
        or cache.ids != documents.ids
        or manifest.get("document_template") != DOCUMENT_TEMPLATE
        or manifest.get("query_template") != QUERY_TEMPLATE
    ):
        return "vector_corpus_mismatch", None
    if manifest["matrix_sha256"] != protocol["matrix_sha256"]:
        return "matrix_mismatch", None
    if (
        manifest.get("model") != model
        or manifest.get("model_digest") != protocol["embedding_digest"]
    ):
        return "embedding_model_mismatch", None
    try:
        client = OllamaEmbedder(
            url, model, settings["timeout_seconds"], threads=settings["threads"]
        )
    except ValueError:
        return "embedding_config_invalid", None
    return None, client
