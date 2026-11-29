# EVA — Evolving Virtual Agent

Local-first autonomous personal AI companion. **V0.1 prototype**: persistent memory, local chat, bounded proactive exploration, preference feedback and optional GitHub App publication. No model weights are trained; the agent improves its stored knowledge and preference estimates.

## Start on Windows

1. Install Python 3.11/3.12 and Ollama from https://ollama.com/.
2. Pull a model that fits your machine, e.g. `ollama pull qwen3.5:9b-q4_K_M` (new default; use `qwen3.5:4b` if GPU memory is insufficient, or select another installed model in EVA); pull `ollama pull qwen3-embedding:0.6b` for optional vector retrieval. Model tags are examples; check `ollama list` and the Ollama library if a tag is unavailable.
3. Download/clone this repository. Double-click START_EVA.bat. Open http://127.0.0.1:8765.
4. Write your interests in Settings, save, then run Explore once. Enable autonomous exploration when satisfied. The computer, Ollama and EVA must be running.
5. Optional: set App ID and absolute path to your PEM file (outside this repository), owner/repo, then Test GitHub. Only install the App on the memory repository, not this source repository. Enable publication separately. Test performs authentication and repository access checks, not a write.

## How it works

- A scheduler wakes at a configurable interval; one worker runs at a time. Fixed public research categories bound network access and prevent private profile text from becoming search queries. V0.1 uses arXiv metadata, so it is research-focused rather than a general web browser.
- EVA chooses a topic using the profile, feedback and recent topics, reads public paper metadata, and predicts whether it is worth sharing. The model cannot issue shell commands, call arbitrary URLs, or access the GitHub key.
- SQLite stores raw conversations, discoveries, feedback and state. Optional Ollama embeddings support cosine retrieval; keyword retrieval is a fallback. Context is rebuilt for each call with bounded excerpts. No complete history is stuffed into context.
- Feedback updates category-level preferences; chat-derived profile notes are explicitly marked as tentative. Periodic consolidation summarizes recent notes without deleting raw records.
- The local activity page shows proactive messages. No external messaging or notification service yet. The UI polls the backend.
- GitHub publication is **off by default**. The publisher is limited to the configured repository and deterministic public arXiv identifiers/links under discoveries/. It never exports chat, profile, generated reflections, embeddings or full paper text. Even selected public links may reveal interests. Enable only if you accept that disclosure. Disable anytime; public Git history cannot be reliably erased.
- GitHub App uses a short-lived installation token narrowed to the target repository. The key is read locally and is never sent to the LLM. App-authored writes use GitHub's default identity. GitHub App connection must be tested locally.
- Local server only; do not expose it to the internet. No paid LLM API required. arXiv/GitHub require internet access. The app is experimental and predictions can be wrong.

## Model defaults

Qwen3.5 9B Q4_K_M, 4096 context tokens (adjustable to 8192), thinking disabled by default; structured calls disable thinking. Model fit and speed depend on free VRAM, context and Ollama configuration. Existing installations keep their saved model until changed in Settings. These defaults have not been benchmarked on the target PC.

## Planned private memory repositories (not implemented yet)

- EVA-Private-Identity: user profile and preferences.
- EVA-Private-Conversations: private dialogue and episodic memory.
- EVA-Private-Knowledge: internal knowledge and reflections.

Use separate private repositories, explicit opt-in, visibility checks before each write, repository-scoped tokens and local cache. Private repository visibility is access control, not end-to-end encryption. Do not upload raw private data until the sync/privacy design is implemented and verified. The public publisher remains separate and only exports public source links.

## Configuration and data

Data lives in data/eva.sqlite3, ignored by Git. Back it up privately. Do not commit PEMs or database files. Delete the database only while EVA is stopped if you want to reset all memory. Settings are local. Do not share the data directory.

## Tests

`python -m unittest discover -s tests -v`

Tests cover pure logic and persistence; real model, network, GPU and GitHub App integration require local testing. No performance or model-improvement benchmark is claimed yet.

## Roadmap

More search providers, stronger source verification, memory deduplication and provenance, explicit memory edit/delete UI, reliable delivery and publication retry queues, richer visual states, evaluation against held-out preference judgments, optional LoRA experiments.
