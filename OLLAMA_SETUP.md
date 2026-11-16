# Local Ollama setup for Pension Ask Us

The backend now defaults to local Ollama with `qwen3:1.7b`. OpenAI is disabled unless explicitly selected. No model API key is required.

Runtime installed in this chat workspace:

- Binary: `/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/ollama/ollama`
- Models: `/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/ollama/models`
- Ollama log: `/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/logs/ollama.log`
- Backend log: `/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/logs/backend.log`

Services launched in this session are not reboot-managed. To start Ollama independently after stopping the existing instance, open Terminal and run:

```sh
cd /Users/uhadmin/Documents/Codex/2026-11-16/i-x20
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/work/ollama/models" OLLAMA_NO_CLOUD=1 LLAMA_ARG_DEVICE=none LLAMA_ARG_FIT=off work/ollama/ollama serve
```

In another tab, if the model needs downloading:

```sh
cd /Users/uhadmin/Documents/Codex/2026-11-16/i-x20
OLLAMA_HOST=127.0.0.1:11434 work/ollama/ollama pull qwen3:1.7b
```

Start the API using its project virtual environment:

```sh
cd /Users/uhadmin/PycharmProjects/pension-ask-us
.venv/bin/python -u main.py serve --host 127.0.0.1 --port 8000
```

This local virtual environment inherits the existing Anaconda packages and adds optional provider dependencies. For a clean deployment, create an isolated environment and install `requirements.txt`. Ollama uses native HTTP via the existing httpx dependency; no Ollama/OpenAI SDK is required.

Frontend:

```sh
cd /Users/uhadmin/PycharmProjects/pension-ask-us-web
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open http://127.0.0.1:5173 and ask your question again. Existing answers in the page will not be regenerated until you ask again.

The generator selects the highest-ranked article, uses its passages to build context, and returns one explanation with one source. It does not list second or third results. Email sharing opens your email client with the full answer, question and source prefilled; you choose the recipient and send it.

`generation_mode=model` confirms a completed model reply. `fallback` means local inference was unavailable, busy, timed out, or incomplete; the UI identifies this and shows the selected article text. A similarity score does not prove correctness, and local models still need groundedness/answer-quality review.

To change the model later, download it and set `PENSION_OLLAMA_MODEL` in the backend environment; restart the API. This defaults to the smaller 1.7b model because this run detected CPU inference and limited available RAM. Larger models may perform better but need more resources.

Official references: [Ollama chat API](https://docs.ollama.com/api/chat), [model details](https://ollama.com/library/qwen3:1.7b).

This session uses `LLAMA_ARG_DEVICE=none LLAMA_ARG_FIT=off` to avoid Metal initialization errors in the sandbox. On a normal host, test GPU acceleration separately. Member-contribution questions exclude the employer-only rate section from model context; a conservative numeric-support check rejects numbers absent from the selected evidence. These guards reduce specific errors but do not establish complete groundedness.

Validation: 29 backend tests, 22 frontend tests, and the TypeScript/Vite production build passed. Live Ollama generation was verified with the contribution question, returning one source and a model-generated explanation. Email body inclusion was tested without sending any message. These are functional checks, not a domain-quality certification.
