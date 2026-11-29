# EVA — Evolving Virtual Agent

Local-first autonomous personal AI companion. **V0.3 prototype** combines Qwen, persistent private memory, local RAG, bounded exploration, preference feedback, proactive messages, and optional encrypted GitHub memory sync. Model weights are not trained.

## Windows quick start

1. Install Python 3.11/3.12 and Git. Clone this repository.
2. Double-click `START_EVA.bat`. It creates the Python environment, detects Ollama, installs the official Ollama package through Windows Package Manager (winget) if missing, starts its local inference service, and downloads only missing configured models.
3. The defaults are `qwen3.5:9b-q4_K_M` and `qwen3-embedding:0.6b`. The first run needs internet access and several GB of free disk space. Existing models and saved model settings are preserved. If winget is unavailable, install Ollama from https://ollama.com/download/windows and retry.
4. Once setup is ready, EVA opens http://127.0.0.1:8765. On 8 GB VRAM, try 4096 context and thinking off first; switch to a smaller installed model if needed.
5. In Settings, choose personality and interests. Save and run Explore now to try the agent. Enable autonomy only after testing.

EVA currently uses Ollama as its inference engine; no separate model training or paid API is required. The installer and model downloads are skipped on subsequent starts if already present. Setup errors appear in the console; local inference service logs are under the ignored data directory. Windows installation and GPU inference require real-machine verification.

## Web chat streaming

The browser uses actual Ollama token streaming via the local NDJSON endpoint. The response appears progressively while the model generates it. Only completed, nonempty model replies are saved as a conversation pair and queued for private GitHub sync. Internal thinking tokens are not displayed. If the browser disconnects, the worker may still complete and save the conversation; check history before resending. Discord remains non-streaming and sends the completed reply without repeated message edits.

## Optional private Discord mode (CMD only)

Use the official Discord Bot API through `discord.py`. This mode uses the same local Ollama model, SQLite cache, GitHub archive and scheduler as the web mode; it does not start FastAPI or open a browser.

1. Create an application at https://discord.com/developers/applications and create/reset its **Bot Token** under Bot. Keep the token secret. Do not use a normal Discord account token or a webhook.
2. In Discord, enable Developer Mode, then copy your own Discord User ID from your profile. Make a private server, add the bot using the application's bot installation link (no Administrator permission required), and open a direct message with the bot. Allow DMs from the shared server if necessary. The bot only processes one-to-one DMs from the configured owner; privileged Message Content intent is not needed for bot DMs.
3. Copy `discord.example.json` to `secrets/discord.json` and fill in `bot_token` and `owner_user_id`. The secrets directory is ignored by Git. Do not commit the completed configuration or send the token in chat.
4. Stop any running EVA instance. Double-click `START_EVA.bat`. If the private Discord configuration exists, it installs the optional Discord dependency and runs in CMD only. A malformed config fails closed rather than opening the website. The original web mode remains available via `START_WEB.bat`; do not run both frontends simultaneously against the same cache.
5. On every new Discord process startup, EVA waits for initial memory recovery and generates one short wake-up greeting with the local model, using character preferences, local time and recent dialogue. It sends the generated greeting only to the configured owner. No fixed fallback is sent if generation fails. A successfully delivered greeting is recorded as raw assistant memory and queued for encrypted private sync; blocked DMs are not recorded as delivered greetings. Gateway reconnects do not repeat it. Incoming messages are accepted only from the configured owner in the verified one-to-one DM channel. A five-second history check recovers new messages missed by Gateway events, with in-process message-ID deduplication; messages sent before the process started are not replayed. Startup logs include the bridge mode and discord.py version, and report Gateway reception, history recovery, processing and delivery without printing message text or credentials. If Discord blocks the greeting, open a DM with the bot and check shared-server privacy settings. Send a DM from the configured owner account. Replies are generated locally, cached, and queued for encrypted GitHub sync as usual. Keep the computer awake, connected, and the CMD process running. The Discord transport itself sends messages through Discord's servers; it is not end-to-end encrypted by EVA. Do not send secrets.

The bridge supports text DMs, typing indicators, long reply splitting and owner allowlisting. Autonomous discoveries still run in the existing scheduler; forwarding proactive notifications to Discord, slash commands, attachments and voice are not implemented. The bridge does not log chat text or credentials to CMD.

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

Never authorize the source repository for EVA's memory App. Keep the PEM locally, preferably outside the source checkout. For convenience, EVA also supports the ignored local directory `secrets/`: place the file at `secrets/eva-private-key.pem` (the default relative path). The original owner's App ID (5979598) and repository names are prefilled. On a fresh installation, placing the owner's valid PEM at the default path opts into private sync and public source-link publication automatically. The scheduler attempts recovery at startup, queues incremental sync after memory changes, and checks periodically (15 minutes by default). Saved explicit on/off choices take precedence; older installations that saved disabled switches must enable them once. Without the key, a fresh installation stays local-only. Other users should configure their own App and repositories if they want sync. Never share the owner's PEM. Merely cloning this project does not grant access to its memory repositories. Do not send the PEM to a chatbot, force-add it to Git, or upload it. `.gitignore` is a safeguard, not a security boundary. Sync now and the private access test remain available. Both sync and public publication can be disabled separately. Public publication may reveal interests through selected public source links.

### Moving to another computer

1. Install Python and clone EVA. Its launcher installs Ollama and missing models. Keep the new profile/personality and chat history empty.
2. For the original owner, place the PEM in secrets/eva-private-key.pem before starting EVA. Other users configure their own App ID, PEM path and private repository. If authentication key was rotated, set the optional Original encryption PEM path to the old PEM.
3. The owner's fresh installation attempts automatic recovery on startup. For other configurations, test private access, enable sync and save. Use Sync now if needed. An empty local cache is automatically restored from the cloud index and recent batches; if recovery fails, review the status before starting new conversations.
4. The agent starts rebuilding missing embeddings in the background. Keyword search works while the vector index is rebuilding.
5. If both computers have edited their memory independently, EVA refuses automatic overwrite. Keep a separate backup. The v3 restore operation refuses to discard unsynced edits. Legacy snapshot restore retains its earlier recovery-copy behavior. This is not a multi-device merge system.

### Encryption and limits

Private snapshots include profile, personality, conversations, discoveries, reflections and feedback. They omit credentials, file paths, model settings, sync switches and derived embeddings. Compressed JSON is encrypted using AES-256-GCM with a fresh random key, which is wrapped using RSA-OAEP. By default the GitHub App PEM is also the decryption key. An optional separate RSA PEM path allows continued decryption after authentication key rotation. Keep an offline backup of the original encryption PEM: **losing it means losing access to encrypted history**. Revoking the GitHub App key does not make old encrypted data unreadable to someone who still has that key.

The v3 memory protocol stores append-only encrypted batches of up to 32 records. A changed metadata object is stored separately. An encrypted index is committed last, using GitHub blob SHA conflict checks. Existing acknowledged memory records are not uploaded again. Startup reads the index, metadata and at most eight recent batches; old batches are fetched on demand using a bounded keyword index. Local SQLite retains up to 1,000 acknowledged recent memory rows plus all unsynced rows; this is a row limit, not a hard disk or total process-memory cap.

After a successful chat reply, a background scheduler queues the cached records for upload (normally on its next polling cycle, with retries on failure). The 15-minute periodic check is a fallback. Offline records stay on SSD until acknowledged. GitHub App credentials and the original encryption PEM remain local. Local SQLite is not encrypted by this feature.

The private repository visibility and identity are checked before writes. Legacy snapshots remain intact for conservative migration. Divergent histories and unsynced local edits block automatic overwrite. The index is currently rewritten on each changed sync; changed metadata is rewritten as a unit. The 32 MiB uncompressed / 12 MiB encrypted per-object limits and GitHub repository/API limits still apply. This is a single-writer prototype, not unlimited storage or a multi-device merge system. Keep a separate backup; Git history accumulates encrypted objects and is not a reliable deletion mechanism.

## Raw and cognitive memory

- Raw memory keeps completed user/assistant turns and delivered Discord startup greetings. Existing proactive discovery messages remain recorded in private memory. Raw chat is not discarded when the model chooses not to extract a note.
- Cognitive memory consists of selected durable notes (explicit preferences, goals, projects, important user-stated events or confirmed decisions), reflections and public-source knowledge. The local model may return an empty note. Extracted notes are tentative, source-linked to the originating chat row IDs, and exact duplicates in the current cache are skipped. Routine startup greetings are archived without a second model extraction.
- Retrieval ranks relevant cognitive records before raw dialogue, retaining raw evidence where available. The bounded archive search is keyword-based; old relevant records can still be missed. The model does not change its weights, and extraction can fail or be inaccurate.
- Both types use the existing encrypted private GitHub archive. Public publication remains restricted to validated public source references. Ordinary Discord replies are recorded on completion of generation, before Discord delivery, so a transport failure may leave a generated reply in memory.

## How it works

- One worker at a time; autonomy, sync and indexing run on a bounded scheduler. Settings and feedback edits may briefly be rejected while the worker is busy.
- EVA selects from allowed public topics based on profile, notes, feedback and curiosity. Search providers: arXiv metadata and Hacker News discussion metadata via Algolia. It does not read linked articles, browse arbitrary sites or verify all claims; recommendations are predictions.
- Only fixed public category queries are sent to these search providers. Raw profile and chat content are not part of those queries. Topics themselves may reveal interests.
- Local SQLite is a persistent working cache and offline pending journal. GitHub is the acknowledged archive. Optional Ollama embeddings support local cosine retrieval; archived batches are searched by encrypted keyword metadata and fetched only as needed. Missing vectors are reindexed one record per idle cycle. Memory consolidation preserves original notes.
- Proactive messages appear in the local web conversation and activity page; no external push service yet. The PC, Ollama and EVA must be running.
- Public publication exports only deterministic arXiv or Hacker News source links under discoveries/. No generated summaries, profile or conversation text are exported. Public selections can still reveal interests; enable only if acceptable.
- The GitHub App receives short-lived repository-scoped tokens. The model cannot read PEM files, execute shell commands or choose arbitrary URLs.
- The server binds to localhost only. Do not expose it to the internet.

## Testing

`python -m unittest discover -s tests -v`

Offline test cases cover encryption, wrong keys, corrupt ciphertext, persistence, restoring a new device, incremental uploads, lazy archive retrieval, failed-upload retention, conflict handling, visibility guards and public/private separation. GitHub Actions runs Python compile checks and unit tests on pushes. Real Ollama, GPU, live search and GitHub App connectivity require integration testing on your machine. No benchmark or capability-improvement result is claimed.

## Roadmap

Sharded cloud indexes and metadata, disk-byte quota and explicit memory deletion/export controls, broader safe search sources, deduplication and provenance, notification delivery, stronger local resource management, and evaluation of preference learning. Optional parameter training is a separate future experiment.
