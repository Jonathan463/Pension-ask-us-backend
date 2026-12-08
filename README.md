# Pension Ask Us — API

AI-powered question-answering over NHS pension knowledge-base articles.
A modular, SOLID-aligned RAG (Retrieval-Augmented Generation) service built
with FastAPI, ChromaDB and Sentence-Transformers.

## What it does

1. **Ingest** — fetches NHSBSA FAQ articles, cleans the HTML, splits them into
   sentence-aware chunks and writes embeddings to a persistent vector store.
2. **Retrieve** — embeds incoming questions and pulls the top-K most similar
   chunks via cosine similarity.
3. **Generate** — composes an answer from those chunks. Uses a local Ollama model by default to explain the highest-ranked article.
   Returns one answer and one source. If local inference is unavailable, it
   returns explicitly labelled source text. OpenAI is an optional opt-in provider.
4. **Share** — emails an article excerpt to a recipient via SMTP.

## Architecture

Each layer is an interface with a concrete implementation, wired up through a
single composition root (`pension_ask_us/api/dependencies.py`). Swap any
implementation without touching callers.

```
pension_ask_us/
├── api/              FastAPI app + dependency injection
├── services/         Use-case orchestration (AskService, IngestService, ShareService)
├── ingestion/        ArticleSource, Fetcher, HtmlCleaner, TextChunker, Pipeline
├── embeddings/       Embedder ABC + SentenceTransformer implementation
├── vector_store/     VectorStore ABC + Chroma implementation
├── retrieval/        RetrievalService (embed + similarity search)
├── generation/       AnswerGenerator ABC + Extractive / OpenAI implementations
├── email/            EmailSender ABC + SmtpEmailSender implementation
├── exceptions.py     PensionAskUsError hierarchy (mapped to HTTP by handlers)
├── schemas.py        Pydantic DTOs shared across modules
└── config.py         PENSION_-prefixed pydantic-settings
```

## Quickstart

### Prerequisites
- Python 3.11+ (the Docker image uses 3.11)
- `pip` and a network connection on first run (the embedding model is ~91 MB)

### Install and run

```bash
pip install -r requirements.txt

# 1) Build the index (one-off, takes ~30s end-to-end)
python main.py ingest

# 2) Start the API
python main.py serve                            # binds 127.0.0.1:8000
python main.py serve --host 0.0.0.0 --port 8000

# 3) (Optional) Ask from the CLI without starting the server
python main.py ask "How much do I contribute to my NHS pension?"
```

Swagger UI is available at <http://localhost:8000/docs>.

## Configuration

All settings are environment variables with the `PENSION_` prefix
(also readable from a `.env` file at the repo root). See `.env.example`
for the full list. The most useful ones:

| Variable | Default | Purpose |
|---|---|---|
| `PENSION_CHROMA_PERSIST_DIR` | `pension_ask_us/data/chroma` | Where the vector index lives. Override to mount a volume. |
| `PENSION_TOP_K` | `4` | Default number of chunks returned per question. |
| `PENSION_GENERATION_PROVIDER` | `ollama` | Local Ollama, `extractive`, or explicitly opt-in `openai`. |
| `PENSION_OLLAMA_MODEL` | `qwen3:1.7b` | Local generation model; download before first use. |
| `PENSION_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Backend-to-Ollama URL. |
| `PENSION_OPENAI_API_KEY` | _(unset)_ | Only used when provider is explicitly `openai`. |
| `PENSION_OPENAI_MODEL` | `gpt-4o-mini` | Chat model used when `PENSION_OPENAI_API_KEY` is set. |
| `PENSION_EMAIL_FROM`, `PENSION_SMTP_*` | _(unset)_ | SMTP for `POST /share`. See `.env.example` for the Gmail pattern. |

## API

| Method | Path | Body | Notes |
|---|---|---|---|
| `GET` | `/health` | — | `{"status":"ok","indexed_chunks":N}` |
| `POST` | `/ask` | `{question, top_k?}` | Returns `{question, answer, sources[]}` |
| `POST` | `/ingest` | `{urls?}` | Rebuilds the index. Empty body uses the configured URLs. |
| `POST` | `/share` | `{recipient, question, article_title, article_url, note?}` | Emails the article excerpt via SMTP. |

Errors follow a consistent JSON contract:

```json
{ "error": "empty_knowledge_base", "message": "Knowledge base is empty…", "details": {} }
```

Common codes: `empty_knowledge_base` (409), `invalid_question` (422),
`ingestion_failed` (502), `email_send_failed` (502), `vector_store_error` (500).

## Docker

```bash
docker build -t pension-ask-us-api .

docker run --rm -p 8000:8000 \
  -v pension_chroma:/data/chroma \
  -e PENSION_CHROMA_PERSIST_DIR=/data/chroma \
  pension-ask-us-api
```

The image installs the **CPU-only PyTorch wheel** (no CUDA bloat) and
pre-downloads the embedding model at build time, so the first `/ask` is fast.

## Frontend

The React SPA lives in a separate repository:
**[`pension-ask-us-web`](https://github.com/Jonathan463/Pension-ask-us)** — deploys independently and
points at this API via `VITE_API_BASE_URL`.

## License

See [`LICENSE`](./LICENSE).

## Production hardening

See [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) for configuration, protected admin endpoints, monitoring, evals, and remaining launch requirements. Public email sharing now uses the user's email client; server SMTP and ingestion require an administrative key.

## One article, one explained answer

The highest-scoring retrieved chunk selects the winning article. The generator receives
that article's indexed passages in document order, and the API returns exactly one
source (or no source when evidence is absent). It does not present second/third results.
The model explains the evidence in paragraphs and must distinguish member and employer
contributions and flag missing figures/dates. Model output still requires quality evals.

Start Ollama and download the default local model:

```sh
ollama serve
# In another terminal:
ollama pull qwen3:1.7b
```

If using an installed Ollama app, it may already run the server. The service sends chat
requests to the local `/api/chat` endpoint with thinking disabled. No Ollama Python SDK
or OpenAI key is required. Model text is only used when a complete reply is returned;
missing model, connection errors, truncation and timeouts trigger labelled source text.
A single local generation slot limits CPU overload; concurrent requests may fall back.
The browser waits up to 120 seconds; Ollama's default read timeout is 90 seconds.

`AskResponse.generation_mode` is `model`, `extractive`, `fallback`, or `no_evidence`.
The UI displays the mode honestly. Email sharing opens the user's email client with the
question, full answer and single source included; it does not automatically send mail.

For Docker, `127.0.0.1` is the API container. Set `PENSION_OLLAMA_BASE_URL` to the reachable
Ollama service address; on Docker Desktop a host Ollama may be addressed through
`http://host.docker.internal:11434` if its listener/network permits. Do not publish an
unauthenticated Ollama endpoint to the internet. Production inference uses your own
compute; no paid model API is required.

To use OpenAI later, install `requirements-openai.txt`, explicitly set
`PENSION_GENERATION_PROVIDER=openai`, and supply its key. There is no automatic fallback
from Ollama to a paid provider.

## Linked documents and dated rate tables (latest behavior)

See [LINKED_DOCUMENTS.md](LINKED_DOCUMENTS.md). Answers now use up to two supporting
documents while displaying one explanation. Ingestion follows approved body links
with bounded depth/pages and preserves dated HTML tables. The API returns
`evidence_tables` and an optional deterministic `selected_rate`; the UI renders these
and includes them plus every supporting source in the email body. This supersedes
the earlier one-article-only description above. The admin-only `/coverage` endpoint
reports discovered/indexed/skipped/failed URLs and publication status.

## Generation fallback diagnostics

See [FALLBACK_DIAGNOSTICS.md](FALLBACK_DIAGNOSTICS.md). The API returns `fallback_reason`, logs record a content-free reason with the request ID, and Prometheus exposes fallback counts by provider/reason. Equivalent numeric formats are normalised while numeric types and rates remain checked.
