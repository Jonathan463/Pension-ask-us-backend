"""Extract article structure, link destinations and dated HTML tables."""
from __future__ import annotations
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit
from bs4 import BeautifulSoup
from ..schemas import Article, DocumentLink, DocumentSection, DocumentTable


def canonical_url(url: str) -> str:
    if len(url) > 2048:
        raise ValueError("Source URL exceeds the supported length")
    p = urlsplit(url)
    if p.scheme.lower() != "https" or not p.hostname or p.username or p.password:
        raise ValueError("Only public HTTPS source URLs are accepted")
    if p.port not in (None, 443):
        raise ValueError("Nonstandard source port")
    return urlunsplit(("https", p.hostname.lower(), p.path.rstrip("/") or "/", p.query, ""))


def date_in(text: str) -> str | None:
    matches = re.findall(r"\b(\d{1,2} [A-Za-z]+ 20\d{2})\b", " ".join(text.split()))
    for match in matches:
        try:
            return datetime.strptime(match, "%d %B %Y").date().isoformat()
        except ValueError:
            continue
    return None


class HtmlCleaner:
    def clean(self, url: str, html: str) -> Article | None:
        if not html:
            return None
        url = canonical_url(url)
        soup = BeautifulSoup(html, "lxml")
        title_node = soup.find("h1") or soup.find("title")
        title = title_node.get_text(" ", strip=True) if title_node else url
        for tag in soup.select("script,style,noscript,iframe,svg,form,nav,footer,header,.breadcrumb,.menu"):
            tag.decompose()
        body = None
        for selector in ("div.knowledge-article-content", ".field--name-body", "div.knowledge-article", "article", "main"):
            node = soup.select_one(selector)
            if node and len(node.get_text(strip=True)) > 40:
                body = node
                break
        if body is None:
            body = soup.body or soup
        links = []
        seen = set()
        for anchor in body.select("a[href]"):
            label = anchor.get_text(" ", strip=True)
            raw = anchor.get("href", "")
            if not label or raw.startswith("#"):
                continue
            try:
                target = canonical_url(urljoin(url, raw))
            except ValueError:
                continue
            heading = anchor.find_previous(["h1", "h2", "h3", "h4"])
            section = heading.get_text(" ", strip=True) if heading else title
            if target != url and target not in seen:
                seen.add(target)
                links.append(DocumentLink(url=target, label=label, section=section))
        tables = []
        for table in list(body.find_all("table")):
            rows = [[" ".join(cell.get_text(" ", strip=True).split()) for cell in row.find_all(["th", "td"], recursive=False)]
                    for row in table.find_all("tr")]
            rows = [row for row in rows if row]
            if len(rows) < 2:
                continue
            heading = table.find_previous(["h2", "h3", "h4"])
            caption = table.find("caption")
            table_title = caption.get_text(" ", strip=True) if caption else (heading.get_text(" ", strip=True) if heading else title)
            headers = rows[0]
            effective = date_in(" ".join(headers)) or date_in(table_title)
            tables.append(DocumentTable(title=table_title, headers=headers, rows=rows[1:],
                effective_from=effective, source_url=url))
            table.decompose()  # Separate table chunks retain cells/headers as a unit.
        sections = []
        heading = title
        lines = []
        for node in body.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
            if node.name.startswith("h"):
                if lines:
                    sections.append(DocumentSection(heading=heading, text="\n".join(lines)))
                heading, lines = node.get_text(" ", strip=True), []
            elif not node.find_parent(["p", "li"]):
                text = " ".join(node.get_text(" ", strip=True).split())
                if text:
                    lines.append(text)
        if lines:
            sections.append(DocumentSection(heading=heading, text="\n".join(lines)))
        if not sections:
            sections = [DocumentSection(heading=title, text=body.get_text(" ", strip=True))]
        content = "\n\n".join(s.heading + "\n" + s.text for s in sections)
        if len(content) < 40 and not tables:
            return None
        return Article(url=url, title=title, content=content, links=links, tables=tables,
            sections=sections, fetched_at=datetime.now(timezone.utc).isoformat(),
            content_hash=hashlib.sha256(html.encode()).hexdigest())
