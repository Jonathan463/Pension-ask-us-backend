"""Model-free retrieval evaluation: --live queries the local index; --predictions scores offline."""
import argparse
import json
from pathlib import Path

def score_case(expected, ranked):
    ranked = list(dict.fromkeys(ranked))
    relevant = set(expected)
    if not relevant:
        return {"recall": None, "reciprocal_rank": None, "abstained": not ranked}
    rank = next((i for i, url in enumerate(ranked, 1) if url in relevant), None)
    return {"recall": len(relevant.intersection(ranked)) / len(relevant),
        "reciprocal_rank": 1 / rank if rank else 0, "abstained": not ranked}

def evaluate(cases, predictions, k=4):
    if not cases or k < 1: raise ValueError("Nonempty dataset and positive k required")
    ids = [c["id"] for c in cases]
    if len(set(ids)) != len(ids) or set(ids) != set(predictions):
        raise ValueError("Unique dataset IDs and exactly matching predictions required")
    rows = [dict(id=c["id"], **score_case(c["relevant_urls"], predictions[c["id"]][:k])) for c in cases]
    positive = [r for r in rows if r["recall"] is not None]
    negative = [r for r in rows if r["recall"] is None]
    return {"cases": len(rows), "k": k,
        "recall_at_k": sum(r["recall"] for r in positive) / len(positive) if positive else None,
        "mrr_at_k": sum(r["reciprocal_rank"] for r in positive) / len(positive) if positive else None,
        "abstention_accuracy": sum(r["abstained"] for r in negative) / len(negative) if negative else None,
        "results": rows}

def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("seed.jsonl"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--predictions", type=Path)
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--min-recall", type=float, default=0.8)
    parser.add_argument("--min-abstention", type=float, default=0.9)
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()]
    if args.live:
        from pension_ask_us.api.dependencies import get_retrieval_service
        retrieval = get_retrieval_service()
        predictions = {c["id"]: [r.chunk.url for r in retrieval.retrieve(c["question"], args.k)] for c in cases}
    else:
        predictions = json.loads(args.predictions.read_text())
    report = evaluate(cases, predictions, args.k)
    print(json.dumps(report, indent=2))
    failed = (report["recall_at_k"] is not None and report["recall_at_k"] < args.min_recall) or (report["abstention_accuracy"] is not None and report["abstention_accuracy"] < args.min_abstention)
    raise SystemExit(1 if failed else 0)

if __name__ == "__main__": main()
