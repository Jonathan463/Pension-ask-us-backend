"""Bounded evidence assembly from ranked and explicitly linked documents."""
import re
from datetime import date
from ..schemas import RetrievedChunk
from ..ingestion.cleaner import date_in

STOP = {"the", "a", "an", "to", "my", "i", "of", "in", "is", "do", "does", "how", "much", "what", "are", "nhs", "pension", "scheme", "for", "and", "on", "from", "can"}

def terms(text):
    return {("contribution" if word.startswith("contribut") else word.rstrip("s"))
            for word in re.findall(r"[a-z]+", text.lower()) if word not in STOP and len(word) > 2}

def question_date(question, today=None):
    today = today or date.today()
    match = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", question)
    if match:
        try: return date.fromisoformat(match.group())
        except ValueError: return today
    year = re.search(r"\b(20\d{2})\b", question)
    return date(int(year.group()), 4, 1) if year else today


def choose_tables(chunks, question, today=None):
    if "employer" in question.lower():
        return []
    tables = {}
    for item in chunks:
        table = item.chunk.table
        if table is None or not table.effective_from:
            continue
        # This structured selector only interprets explicit member contribution tables.
        headers = " ".join(table.headers).lower()
        if "pensionable pay" not in headers or "contribution" not in headers:
            continue
        key = (table.source_url, table.effective_from, tuple(table.headers))
        if key not in tables:
            tables[key] = table.model_copy(update={"rows": []})
        for row in table.rows:
            if row not in tables[key].rows:
                tables[key].rows.append(row)
    as_of = question_date(question, today)
    eligible = [t for t in tables.values() if date.fromisoformat(t.effective_from) <= as_of]
    if not eligible: return []
    latest = max(t.effective_from for t in eligible)
    return [t for t in eligible if t.effective_from == latest][:1]


def assemble(question, retrieved, store, max_sources=2):
    if not retrieved: return []
    ranked = sorted(retrieved, key=lambda r: r.score, reverse=True)
    winner = ranked[0]
    query = terms(question)
    urls = [winner.chunk.url]
    scores = {winner.chunk.url: winner.score}
    all_by_url = {}
    def load(url):
        if url not in all_by_url:
            expanded = store.article_chunks(url)
            all_by_url[url] = expanded or [r.chunk for r in ranked if r.chunk.url == url]
        return all_by_url[url]
    root = load(winner.chunk.url)
    links = {link.url: link for c in root for link in c.links}
    relevant_links = sorted(links.values(), key=lambda link: len(query & terms(link.label + " " + link.section)), reverse=True)
    for link in relevant_links:
        if len(urls) >= max_sources: break
        if not query.intersection(terms(link.label)) or link.url in urls: continue
        if load(link.url):
            urls.append(link.url)
            scores[link.url] = winner.score * 0.98
    # A directly retrieved supporting document can be useful even without an outgoing link.
    for r in ranked[1:]:
        if len(urls) >= max_sources: break
        if r.chunk.url in urls or r.score < winner.score - 0.15: continue
        if query.intersection(terms(r.chunk.title + " " + r.chunk.section)):
            urls.append(r.chunk.url)
            scores[r.chunk.url] = r.score
    selected = []
    for url in urls:
        selected.extend(RetrievedChunk(chunk=c, score=scores[url]) for c in load(url))
    # Exclude tables from other effective periods; never mix current/historical bands.
    tables = choose_tables(selected, question)
    allowed = {(t.source_url, t.effective_from) for t in tables}
    as_of = question_date(question)
    filtered = [r for r in selected if not r.chunk.table or (r.chunk.url, r.chunk.table.effective_from) in allowed]
    filtered = [r for r in filtered if r.chunk.table or not date_in(r.chunk.section + " " + r.chunk.text)
                or date.fromisoformat(date_in(r.chunk.section + " " + r.chunk.text)) <= as_of]
    # Exclude employer sections structurally when the question asks member contributions.
    member = "contribution" in query and "employer" not in query
    if member:
        filtered = [r for r in filtered if "employer contribution" not in r.chunk.section.lower()]
    # Keep a bounded context, prioritizing dated tables and relevant sections.
    filtered.sort(key=lambda r: (r.chunk.kind != "table", -len(query & terms(r.chunk.section + " " + r.chunk.text)), -r.score))
    result, used, narrative_counts = [], 0, {}
    for r in filtered:
        size = len(r.chunk.text)
        if r.chunk.kind != "table" and narrative_counts.get(r.chunk.url, 0) >= 2:
            continue
        if used + size <= 7000:
            result.append(r)
            used += size
            if r.chunk.kind != "table":
                narrative_counts[r.chunk.url] = narrative_counts.get(r.chunk.url, 0) + 1
    return result


def select_member_rate(question, tables):
    amounts = re.findall(r"£\s*(\d[\d,]*(?:\.\d+)?)", question)
    if len(amounts) != 1 or "pensionable" not in question.lower() or not re.search(r"\b(annual|year|yearly)\b", question, re.I):
        return None
    match = re.search(r"£\s*(\d[\d,]*(?:\.\d+)?)", question)
    if not match or len(tables) != 1 or re.search(r"\b(month|monthly|week|weekly)\b", question, re.I):
        return None
    amount = float(match.group(1).replace(",", ""))
    for row in tables[0].rows:
        if len(row) != 2: continue
        band, rate = row
        values = [float(v.replace(",", "")) for v in re.findall(r"£\s*(\d[\d,]*(?:\.\d+)?)", band)]
        if not values: continue
        if "up to" in band.lower() and amount <= values[0]: return rate
        if "above" in band.lower() and amount >= values[0]: return rate
        if len(values) == 2 and values[0] <= amount <= values[1]: return rate
    return None
