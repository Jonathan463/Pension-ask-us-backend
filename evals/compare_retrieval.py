"""Offline baseline comparison; results are diagnostic, not a reviewed quality gate."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from pension_ask_us.api.dependencies import get_retrieval_service, get_vector_store
from pension_ask_us.retrieval.evidence import terms
from pension_ask_us.vector_store.store import chunk_from_record
from evals.run import evaluate


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--dataset', type=Path, default=Path(__file__).with_name('seed.jsonl'))
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()]
    store = get_vector_store()
    # This diagnostic is specific to the local Chroma implementation.
    rows = store._collection.get(include=['documents', 'metadatas'])
    chunks = [chunk_from_record(i,t,m) for i,t,m in zip(rows['ids'],rows['documents'],rows['metadatas'])]
    documents = [terms(c.title + ' ' + c.section + ' ' + c.text) for c in chunks]
    df = Counter(term for document in documents for term in document)
    predictions = {'semantic': {}, 'keyword': {}, 'rrf': {}}
    retrieval = get_retrieval_service()
    for case in cases:
        query = terms(case['question'])
        keyword = sorted(range(len(chunks)), key=lambda i: sum(math.log(1+(len(chunks)-df[t]+0.5)/(df[t]+0.5)) for t in query.intersection(documents[i])), reverse=True)
        keyword = [chunks[i].url for i in keyword if query.intersection(documents[i])][:20]
        semantic = [r.chunk.url for r in retrieval.retrieve(case['question'], top_k=20)]
        semantic = list(dict.fromkeys(semantic))
        keyword = list(dict.fromkeys(keyword))
        fused = {}
        for ranking in (semantic,keyword):
            for rank,url in enumerate(ranking,1): fused[url] = fused.get(url,0) + 1/(60+rank)
        predictions['semantic'][case['id']] = semantic[:4]
        predictions['keyword'][case['id']] = keyword[:4]
        predictions['rrf'][case['id']] = sorted(fused,key=fused.get,reverse=True)[:4]
    reports = {name:evaluate(cases,pred,4) for name,pred in predictions.items()}
    print(json.dumps({'warning':'Unreviewed seed labels; keyword uses IDF-weighted token overlap, not BM25. RRF operates on deduplicated URLs; results exclude linked evidence assembly.', 'reports':reports},indent=2))

if __name__=='__main__': main()
