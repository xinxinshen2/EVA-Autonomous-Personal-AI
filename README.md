# EVA — Evolving Virtual Agent

Local-first autonomous personal AI companion. **V0.2 prototype** combines Qwen, persistent private memory, local RAG, bounded exploration, preference feedback, proactive messages, and optional encrypted GitHub memory sync. Model weights are not trained.

## Windows quick start

1. Install Python 3.11/3.12 and Git. Clone this repository.
2. Double-click `START_EVA.bat`. It creates the Python environment, detects Ollama, installs the official Ollama package through Windows Package Manager (winget) if missing, starts its local inference service, and downloads only missing configured models.
3. The defaults are `qwen3.5:9b-q4_K_M` and `qwen3-embedding:0.6b`. The first run needs internet access and several GB of free disk space. Existing models and saved model settings are preserved. If winget is unavailable, install Ollama from https://ollama.com/download/windows and retry.
4. Once setup is ready, EVA opens http://127.0.0.1:8765. On 8 GB VRAM, try 4096 context and thinking off first; switch to a smaller installed model if needed.
5. In Settings, choose personality and interests. Save and run Explore now to try the agent. Enable autonomy only after testing.

EVA currently uses Ollama as its inference engine; no separate model training or paid API is required. The installer and model downloads are skipped on subsequent starts if already present. Setup errors appear in the console; local inference service logs are under the ignored data directory. Windows installation and GPU inference require real-machine verification.

## Private static character

The public source contains only a generic portrait renderer and character importer. A private character pack is a local JSON file with `version: 1`, `type: "eva-character"`, an `identity` string (up to 6000 characters), and `avatar` containing base64 JPEG (up to 2 MiB, 2048 × 2048 pixels). Never commit your private pack to a public repository.

After completing initial memory recovery, open the Private character section, select the JSON file and click Install private character. This replaces the local avatar and identity while retaining chat history and unrelated settings. A successful encrypted private sync includes the image in the memory snapshot. Fresh installations can restore it using the original PEM. A snapshot containing an avatar uses payload schema 2; update older clients before attempting to restore it. Version 1 snapshots without avatars remain readable. The portrait is served only by the local EVA API and is not published by the public source-link publisher.

Keep the initial character pack privately or delete the downloaded copy after verifying backup. It is not itself encrypted; local SQLite also remains unencrypted. Live2D animation and voice are not implemented.

## Updating on Windows

For a Git clone, stop EVA and double-click `UPDATE_EVA.bat`. It uses a fast-forward-only update, refuses tracked local changes, and never uses reset or clean. Local ignored `data/`, `secrets/` and `.venv/` are preserved during normal updates. It also checks that the incoming tree does not track these paths or common key/database file extensions. Back up your PEM and data separately. ZIP downloads must be replaced manually or cloned first.

## GitHub setup (optional)

Create one GitHub App with Contents: read and write; install it on **only** these memory repositories:
- `owner/EVA-Lifelong-Memory` (Public): public source links.
- `owner/EVA-Private-Memory` (Private): encrypted memory snapshots.

Never authorize the source repository for EVA's memory App. Keep the PEM locally, preferably outside the source checkout. For convenience, EVA also supports the ignored local directory `secrets/`: place the file at `secrets/eva-private-key.pem` (the default relative path). The original owner's App ID (5979598) and repository names are prefilled. On a fresh installation, placing the owner's valid PEM at the default path opts into private sync and public source-link publication automatically. The scheduler attempts recovery at startup and syncs every 15 minutes. Saved explicit on/off choices take precedence; older installations that saved disabled switches must enable them once. Without the key, a fresh installation stays local-only. Other users should configure their own App and repositories if they want sync. Never share the owner's PEM. Merely cloning this project does not grant access to its memory repositories. Do not send the PEM to a chatbot, force-add it to Git, or upload it. `.gitignore` is a safeguard, not a security boundary. Sync now and the private access test remain available. Both sync and public publication can be disabled separately. Public publication may reveal interests through selected public source links.

### Moving to another computer

1. Install Python and clone EVA. Its launcher installs Ollama and missing models. Keep the new profile/personality and chat history empty.
2. For the original owner, place the PEM in secrets/eva-private-key.pem before starting EVA. Other users configure their own App ID, PEM path and private repository. If authentication key was rotated, set the optional Original encryption PEM path to the old PEM.
3. The owner's fresh installation attempts automatic recovery on startup. For other configurations, test private access, enable sync and save. Use Sync now if needed. An empty local memory is automatically restored from an existing snapshot; if recovery fails, review the status before starting new conversations.
4. The agent starts rebuilding missing embeddings in the background. Keyword search works while the vector index is rebuilding.
5. If both computers have edited their memory independently, EVA refuses automatic overwrite. Keep a separate backup; choose Restore remote memory only if you want remote history to replace the local one. EVA writes a local pre-restore JSON copy before replacing nonempty memory. This is not a multi-device merge system.

### Encryption and limits

Private snapshots include profile, personality, conversations, discoveries, reflections and feedback. They omit credentials, file paths, model settings, sync switches and derived embeddings. Compressed JSON is encrypted using AES-256-GCM with a fresh random key, which is wrapped using RSA-OAEP. By default the GitHub App PEM is also the decryption key. An optional separate RSA PEM path allows continued decryption after authentication key rotation. Keep an offline backup of the original encryption PEM: **losing it means losing access to encrypted history**. Revoking the GitHub App key does not make old encrypted data unreadable to someone who still has that key.

Each changed snapshot writes encrypted chunks and publishes its manifest last, using GitHub blob SHA conflict checks. Unchanged memory is not uploaded again. The private repository visibility and identity are checked before writes. This is a single-writer, full-snapshot prototype, not unlimited storage: a snapshot is limited to 32 MiB uncompressed and 12 MiB encrypted, and Git history accumulates older chunks. Use a local backup and do not rely on GitHub as the only permanent store. Private memory can contain sensitive conversation text; avoid entering passwords, private keys and tokens. The local SQLite database and pre-restore JSON backups are not encrypted by this feature. Git history is not a reliable deletion mechanism.

## How it works

- One worker at a time; autonomy, sync and indexing run on a bounded scheduler. Settings and feedback edits may briefly be rejected while the worker is busy.
- EVA selects from allowed public topics based on profile, notes, feedback and curiosity. Search providers: arXiv metadata and Hacker News discussion metadata via Algolia. It does not read linked articles, browse arbitrary sites or verify all claims; recommendations are predictions.
- Only fixed public category queries are sent to these search providers. Raw profile and chat content are not part of those queries. Topics themselves may reveal interests.
- Local SQLite stores raw memories. Optional Ollama embeddings support cosine retrieval, with lexical fallback; bounded context is rebuilt for each response. Missing vectors are reindexed one record per idle cycle. Memory consolidation preserves original notes.
- Proactive messages appear in the local web conversation and activity page; no external push service yet. The PC, Ollama and EVA must be running.
- Public publication exports only deterministic arXiv or Hacker News source links under discoveries/. No generated summaries, profile or conversation text are exported. Public selections can still reveal interests; enable only if acceptable.
- The GitHub App receives short-lived repository-scoped tokens. The model cannot read PEM files, execute shell commands or choose arbitrary URLs.
- The server binds to localhost only. Do not expose it to the internet.

## Testing

`python -m unittest discover -s tests -v`

Offline tests cover encryption, wrong keys, corrupt ciphertext, persistence, restoring a new device, conflict handling, visibility guards and public/private separation. GitHub Actions runs Python compile checks and unit tests on pushes. Real Ollama, GPU, live search and GitHub App connectivity require integration testing on your machine. No benchmark or capability-improvement result is claimed.

## Roadmap

Incremental sync and retention policy, explicit memory deletion/export controls, broader safe search sources, deduplication and provenance, notification delivery, stronger local resource management, and evaluation of preference learning. Optional parameter training is a separate future experiment.
