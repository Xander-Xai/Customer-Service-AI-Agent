#!/usr/bin/env python3
"""Small-set BM25 vs hybrid retrieval comparison (diagnostic, not formal).

This runner deliberately differs from the 649-query formal entry: the 26-row
candidate set has **no human relevance judgment**, so no Recall / NDCG / MRR is
computed. It answers three narrower questions with one gold file, one corpus
and one Top-K for every arm:

1. retrieval hit — did the candidate document appear in top-K?
2. answer support — did any top-K document carry a **verbatim answer body**
   (a question-only FAQ is not an answer, whatever its lexical score)?
3. refusal — when no answer-bearing document was retrieved, did the evidence
   gate leave the answerer nothing to ground an answer on (i.e. it must refuse)?

The retrieval trace must show the required channels actually executed; a
requested-but-skipped channel is recorded as a failure, not a silent pass.

Usage::

    python3 scripts/compare_rag_small_set.py \
        --gold tests/eval/gold_labels/auto_scored_candidates_20261202.jsonl \
        --experiments bm25_only,hybrid_no_rerank \
        --top-k 8 --run-id small-set-bm25-vs-hybrid
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval_contract import required_channels  # noqa: E402
from evaluate_rag import EVAL_COLLECTIONS, Override, apply_override  # noqa: E402
from evaluate_rag_reviewed_gold import _verify_required_stages  # noqa: E402
from gold_label_contract import corpus_sha256  # noqa: E402

DEFAULT_GOLD = (
    REPO_ROOT / "tests" / "eval" / "gold_labels" / "auto_scored_candidates_20261202.jsonl"
)
DEFAULT_CORPUS = REPO_ROOT / "data" / "knowledge_base" / "knowledge_base_5000.jsonl"
DEFAULT_OUTPUT = REPO_ROOT / "artifacts" / "evaluation" / "rag-small-set"
EXPERIMENTS = ("bm25_only", "hybrid_no_rerank", "hybrid_rerank")
SPECS: dict[str, tuple[Override, bool]] = {
    "bm25_only": (Override(disable_embedding=True), False),
    "hybrid_no_rerank": (Override(), False),
    "hybrid_rerank": (Override(), True),
}
RECALL_REASON = "JUDGMENT_SET_NOT_CLOSED"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def has_answer_body(doc: dict[str, Any]) -> bool:
    """Whether a document contains a substantive answer, not just a question.

    A FAQ entry whose body equals its title, or is a single short question,
    supplies no answer text and cannot ground an answer.
    """
    content = str(doc.get("content") or "").strip()
    title = str(doc.get("title") or "").strip()
    if not content or content == title:
        return False
    if content.endswith("？") and "。" not in content:
        return False
    return len(content) >= 12


def answer_supported(
    retrieved_ids: list[str], by_id: dict[str, dict[str, Any]], evidence_span: str
) -> bool:
    """Whether a retrieved, answer-bearing document contains the verbatim span."""
    span = str(evidence_span or "").strip()
    if not span:
        return False
    return any(
        (doc := by_id.get(doc_id)) is not None
        and has_answer_body(doc)
        and span in str(doc.get("content") or "")
        for doc_id in retrieved_ids
    )


async def run_arm(
    kb: Any,
    name: str,
    rows: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    top_k: int,
    timeout: float,
) -> dict[str, Any]:
    from rag.retrieval_contract import RetrievalRequest

    override, rerank = SPECS[name]
    required = required_channels(name)
    restore = apply_override(kb, override)
    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    channels_ok = 0
    try:
        for row in rows:
            query_id = str(row.get("query_id") or "")
            try:
                request = RetrievalRequest(
                    query=str(row.get("query") or ""),
                    collections=list(EVAL_COLLECTIONS),
                    top_k=top_k,
                    rewrite=True,
                    rerank=rerank,
                    retrieval_timeout=timeout,
                )
                result = await kb.retrieve(request)
                trace = getattr(result, "trace", None)
                stages = trace.to_dict()["stages"] if trace is not None else []
                _verify_required_stages(stages, required)
                channels_ok += 1
                retrieved = [str(doc.get("id") or "") for doc in result]
                candidate_id = str(row.get("doc_id") or "")
                span = str(row.get("evidence_span") or "")
                supported = answer_supported(retrieved, by_id, span)
                results.append(
                    {
                        "query_id": query_id,
                        "scenario": str((row.get("review_context") or {}).get("scenario") or ""),
                        "candidate_doc_id": candidate_id,
                        "retrieved_ids": retrieved,
                        "retrieval_hit": candidate_id in retrieved,
                        "answer_supported_by_verbatim_body": supported,
                        "would_refuse_without_answer_body": not supported,
                        "stages_executed": [
                            stage["name"] for stage in stages if stage.get("status") == "executed"
                        ],
                    }
                )
            except Exception as exc:  # noqa: BLE001 - retain failure as evidence
                failures.append({"query_id": query_id, "error": f"{type(exc).__name__}: {exc}"})
    finally:
        restore()

    complete = not failures and len(results) == len(rows) and channels_ok == len(rows)
    return {
        "status": "MEASURED" if complete else "INCOMPLETE",
        "required_channels": list(required),
        "channel_verified_queries": channels_ok,
        "retrieval_hits": sum(int(r["retrieval_hit"]) for r in results),
        "answer_supported": sum(int(r["answer_supported_by_verbatim_body"]) for r in results),
        "would_refuse": sum(int(r["would_refuse_without_answer_body"]) for r in results),
        "hits_by_scenario": dict(
            sorted(Counter(r["scenario"] for r in results if r["retrieval_hit"]).items())
        ),
        "supported_by_scenario": dict(
            sorted(
                Counter(
                    r["scenario"] for r in results if r["answer_supported_by_verbatim_body"]
                ).items()
            )
        ),
        "refusals_by_scenario": dict(
            sorted(
                Counter(
                    r["scenario"] for r in results if r["would_refuse_without_answer_body"]
                ).items()
            )
        ),
        "failure_count": len(failures),
        "failures": failures,
        "rows": results,
    }


def _git_sha() -> str | None:
    import subprocess

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return None


def _git_dirty() -> bool:
    import subprocess

    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return bool(result.stdout.strip())
    except Exception:  # noqa: BLE001
        return True


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return path.name


async def _main(args: argparse.Namespace) -> int:
    from rag.qdrant_knowledge_base import QdrantKnowledgeBase

    gold_path = Path(args.gold)
    corpus_path = Path(args.corpus)
    rows = _load_jsonl(gold_path)
    corpus = _load_jsonl(corpus_path)
    by_id = {str(doc.get("id") or ""): doc for doc in corpus}
    experiments = [name.strip() for name in args.experiments.split(",") if name.strip()]
    if any(name not in EXPERIMENTS for name in experiments) or len(set(experiments)) != len(
        experiments
    ):
        print(f"[FATAL] experiments must be unique and one of {EXPERIMENTS}", file=sys.stderr)
        return 2

    kb = QdrantKnowledgeBase(host=args.host, port=args.port)
    if not kb.available:
        print(f"[FATAL] Qdrant unreachable at {args.host}:{args.port}", file=sys.stderr)
        return 2
    bm25_rebuilt = False
    if kb.bm25_readiness().name != "READY":
        meta = await asyncio.to_thread(kb.rebuild_bm25_from_qdrant, list(EVAL_COLLECTIONS))
        bm25_rebuilt = True
        print(f"BM25 rebuilt from Qdrant: docs={getattr(meta, 'document_count', None)}")
    if kb.bm25_readiness().name != "READY":
        print(f"[FATAL] BM25 index not READY: {kb.bm25_readiness()}", file=sys.stderr)
        return 2

    arms: dict[str, Any] = {}
    for name in experiments:
        arms[name] = await run_arm(kb, name, rows, by_id, args.top_k, args.timeout)

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.output) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": "rag-small-set-compare/v1",
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "MEASURED"
        if all(arm["status"] == "MEASURED" for arm in arms.values())
        else "INCOMPLETE",
        "scope": "diagnostic small-set retrieval comparison — NOT a formal retrieval metric",
        "bm25_rebuilt_from_qdrant_in_this_process": bm25_rebuilt,
        "same_inputs": {
            "gold_labels": _relative(gold_path),
            "gold_sha256": _sha256(gold_path),
            "gold_rows": len(rows),
            "gold_label_status": dict(Counter(str(r.get("label_status")) for r in rows)),
            "corpus": _relative(corpus_path),
            "corpus_sha256": corpus_sha256(corpus_path),
            "corpus_docs": len(corpus),
            "top_k": args.top_k,
            "git_sha": _git_sha(),
            "git_dirty": _git_dirty(),
            "qdrant": f"{args.host}:{args.port}",
        },
        "recall_ndcg": {
            "value": None,
            "reason": RECALL_REASON,
            "detail": (
                "no human JUDGED relevance set; question-only FAQ documents carry "
                "no answer body and the relevant set is not closed"
            ),
        },
        "definitions": {
            "retrieval_hit": "candidate doc_id appears in top-K (lexical hit only)",
            "answer_supported_by_verbatim_body": (
                "a top-K document with an answer body contains the candidate's verbatim span"
            ),
            "would_refuse_without_answer_body": (
                "no answer-bearing document in top-K, so a grounded answerer must refuse"
            ),
        },
        "arms": arms,
    }
    out = out_dir / "report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"status: {report['status']} -> {out}")
    for name, arm in arms.items():
        print(
            f"  {name}: hits={arm['retrieval_hits']}/{len(rows)} "
            f"supported={arm['answer_supported']} refuse={arm['would_refuse']} "
            f"channels_verified={arm['channel_verified_queries']}"
        )
    return 0 if report["status"] == "MEASURED" else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", default=str(DEFAULT_GOLD))
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--experiments", default="bm25_only,hybrid_no_rerank")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6333)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args(argv)
    return asyncio.run(_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
