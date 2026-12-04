# EVA — Evolving Virtual Agent

Local-first autonomous personal AI companion. **V0.3 prototype** combines Qwen, persistent private memory, local RAG, bounded exploration, preference feedback, proactive messages, and optional encrypted GitHub memory sync. Model weights are not trained.

## Windows quick start

1. Install Python 3.11/3.12 and Git. Clone this repository. The public edition runs without private repository access. The owner can enable personal skills once with `SYNC_PRIVATE_SKILLS.bat` and authorize Git when prompted. Existing private installs or Grass setup are detected automatically.
2. Double-click `START_EVA.bat`. It creates the Python environment, detects Ollama, installs the official Ollama package through Windows Package Manager (winget) if missing, starts its local inference service, and downloads only missing configured models.
3. The defaults are `qwen3.5:9b-q4_K_M` and `qwen3-embedding:0.6b`. The first run needs internet access and several GB of free disk space. Existing models and saved model settings are preserved. If winget is unavailable, install Ollama from https://ollama.com/download/windows and retry.
4. Once setup is ready, EVA opens http://127.0.0.1:8765. On 8 GB VRAM, try 4096 context and conversational thinking off first; switch to a smaller installed model if needed.
5. In Settings, choose personality and interests. Save and run Explore now to try the agent. Enable autonomy only after testing.

EVA currently uses Ollama as its inference engine; no separate model training or paid API is required. The installer and model downloads are skipped on subsequent starts if already present. Setup errors appear in the console; local inference service logs are under the ignored data directory. Windows installation and GPU inference require real-machine verification.

## Web chat streaming

The browser uses actual Ollama token streaming via the local NDJSON endpoint. The response appears progressively while the model generates it. Only completed, nonempty model replies are saved as a conversation pair and queued for private GitHub sync. Internal thinking tokens are not displayed in the browser or chat. If the browser disconnects, the worker may still complete and save the conversation; check history before resending.

## Private static character

The web interface uses an animated presence orb and does not render character photos. The private character importer and stored avatar data remain supported for compatibility. A private character pack is a local JSON file with `version: 1`, `type: "eva-character"`, an `identity` string (up to 6000 characters), and `avatar` containing base64 JPEG (up to 2 MiB, 2048 × 2048 pixels). Never commit your private pack to a public repository.

After completing initial memory recovery, open the Private character section, select the JSON file and click Install private character. This replaces the local avatar and identity while retaining chat history and unrelated settings. A successful encrypted private sync includes the image in the memory snapshot. Fresh installations can restore it using the original PEM. Automatic recovery fills a missing character identity independently of the portrait. An optional private personality revision fills an empty identity or replaces an exact matching previous identity, preserving independently customized characters and their portraits. Startup reports whether private sync is enabled, whether the configured App PEM is present, and whether character recovery succeeds. If the identity is missing, it can attempt read-only recovery from the private character repository independently of memory sync, without enabling uploads. Chat uses the configured identity in the system prompt and preserves speaker roles in recent dialogue. Each conversation includes the computer's local date, timezone, time of day and available recent message timestamps. The configured virtual appearance is authoritative for character questions. Casual chat defaults to short natural replies; technical questions may receive detailed answers. A snapshot containing an avatar uses payload schema 2; update older clients before attempting to restore it. Version 1 snapshots without avatars remain readable. The avatar endpoint remains local for compatibility, but the web interface no longer requests or displays the photo. It is not published by the public source-link publisher.

Keep the initial character pack privately or delete the downloaded copy after verifying backup. It is not itself encrypted; local SQLite also remains unencrypted. Live2D animation and voice are not implemented.

## Browser Bridge 3.1 (optional)

EVA Browser Bridge is a reusable, public, read-only Chrome extension and local Python transport. It lets a trusted skill retrieve selected values from an authorized website using your existing browser session. The extension is independent of individual websites: each skill supplies its own declarative read rule and interprets the result locally.

### Install and connect (Windows)

1. Clone or update EVA, run `START_EVA.bat` once to create its Python environment, then close EVA.
2. Run `skills/browser_bridge/SETUP_BRIDGE.bat`. It registers the Chrome Native Messaging host and prints a local pairing code. Keep the terminal open.
3. In Chrome, open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and choose `skills/browser_bridge/extension/`.
4. Open the **EVA Browser Bridge** extension popup. Paste the pairing code, click **Save & connect**, and confirm that it reports **Connected**. Press Enter in the setup terminal to complete the connection test.
5. In the popup's **Allowed website origin** field, enter each website origin needed by your skill (for example, `https://example.com`) and click **Allow site**. Approve Chrome's permission prompt. For local HTTP services, include the exact port, e.g. `http://127.0.0.1:8080`. Sign into the authorized website normally in Chrome.
6. Keep that Chrome profile running. Start EVA again, or invoke the bridge directly from Python using the example below.

Use **Remove site** to revoke an origin. If the extension disconnects, use **Connect** in its popup. The bridge does not require the owner's private GitHub repository, a paid API, Playwright or a separate Chromium installation.

### Upgrading from an older extension

Close EVA and Chrome, then run `UPDATE_EVA.bat`. If your previous unpacked extension was installed from a private skill directory, remove it in Chrome and repeat the public setup above. Load the new public extension directory, reuse the existing local pairing code printed by setup, and authorize your sites again if needed. Do not delete `secrets/` or create a new pairing key unnecessarily. For subsequent updates, reload the public extension in `chrome://extensions` and reconnect if necessary. Private skills are updated separately by the existing owner-only synchronization mechanism.

### Example: writing a browser-reading skill

Run Python from the EVA repository root, using its existing virtual environment. The following illustrative rule targets a demo page containing a visible element such as `<span id="status">Online</span>`. Replace the example URL and selector with your own authorized test page; example.com itself does not provide this element.

```python
from skills.browser_bridge import bridge

SPEC = {
    "url": "https://example.com/status",
    "origins": ["https://example.com"],
    "fields": {
        "state": {
            "mode": "match",
            "selector": "#status",
            "pattern": r"^(?:online|offline)$",
        },
    },
    "required": ["state"],
}

response = bridge.request(SPEC)
values = response.get("fields", {}).get("state", [])
state = values[0].lower() if (
    response.get("status") == "ok" and len(values) == 1
) else "unknown"
print(state)
```

For example, save this as a local script and run it with `.venv\Scripts\python.exe your_skill.py`. The expected bridge response for the illustrative Online element is:

```json
{"status": "ok", "fields": {"state": ["Online"]}}
```

The generic reader supports three field modes:

| Mode | Required field keys | Purpose |
| --- | --- | --- |
| `match` | `mode`, `selector`, `pattern` | Match bounded visible text from specified DOM elements. |
| `label` | `mode`, `selector`, `label`, `pattern` | Locate a label and read a matching nearby value. |
| `column` | `mode`, `headers`, `columns`, `fallback`, `pattern` | Read matching statuses or values from a recognized table column. Header groups contain alternative names; fallback is a zero-based column index. |

Every rule includes `url`, `origins`, `fields`, and `required`. The URL must have an explicit path and no embedded credentials, query string or fragment. Origins must be canonical HTTPS origins or local HTTP origins; authorization is exact, including ports. Use narrow regular expressions compatible with both Python and JavaScript. The protocol supports up to 12 fields and five origins. Required fields help the reader determine when a page is ready; a successful transport response may still be incomplete, so the skill must check the actual values before reporting a result.

Keep website-specific rules and business logic in your own skill module (for example, `browser_rules.py`). Adding a new website does not require modifying the extension, provided its data fits the supported read modes. To expose the new skill to EVA's natural-language dispatcher, explicitly register its validated adapter in the router; creating a Python file alone does not register a callable skill.

### Troubleshooting and privacy

| Result | Meaning / action |
| --- | --- |
| `permission_required` | Authorize the target origin in the extension popup. |
| `setup_required` | Run the bridge setup and pair the extension. |
| `extension_unavailable` | Open the paired Chrome profile and reconnect. |
| `protocol_mismatch` / `extension_no_reply` | Update EVA and reload the public 3.1.0 extension. The new ping verifies the actual browser reply. |
| `login_required` | Sign in normally on the website. |
| `dashboard_unrecognized` / `browser_timeout` | Check the page, selectors and loading state. Do not interpret a failed read as a confirmed offline state. |
| `invalid_rule` | Check the rule structure, allowed origin, selectors and regular expressions. |

The bridge uses authenticated local Chrome Native Messaging and a Windows named pipe, not a public TCP service. Rules are supplied by trusted local code, not generated by the model. The extension does not accept arbitrary JavaScript, shell commands, cookie reads, form values or browser storage reads. It restricts reads to approved origins and bounded matching values. Still, authorize only trusted sites and write narrow rules that avoid sensitive visible text. A read can activate or refresh a tab; use only pages safe to visit. Keep the pairing code and local credentials private. Live website compatibility requires testing in your own Chrome session.

See [Browser Bridge documentation](skills/browser_bridge/README.md) and [protocol implementation](skills/browser_bridge/protocol.py) for further details.

## Updating on Windows

For a Git clone, stop EVA and double-click `UPDATE_EVA.bat`. It uses a fast-forward-only update, refuses tracked local changes, and never uses reset or clean. Local ignored `data/`, `secrets/` and `.venv/` are preserved during normal updates. It also checks that the incoming tree does not track these paths or common key/database file extensions. For opted-in owner installations, the updater also installs the private skill package with your authorized Git client. Public installations never need private access. If access fails, run `SYNC_PRIVATE_SKILLS.bat` after authenticating. Back up your PEM and data separately. ZIP downloads must be replaced manually or cloned first.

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

Cloud memory encryption is disabled by default for new configurations; explicitly saved choices are preserved. The Settings switch **Encrypt new cloud memory objects (AES-256-GCM)** can enable or disable application-level encryption for subsequent V3 object writes. Both modes use zlib compression and content checksums; only an explicitly Private repository is allowed. A compressed-only index reveals keyword summaries of earlier records to repository readers, even if those earlier page objects remain encrypted. Existing objects, metadata that has not changed, and Git history are not rewritten. Turning encryption back on protects subsequent new writes only. Mixed encrypted and compressed-only objects remain readable by the updated client; older clients cannot read compressed-only objects. The App PEM is still required for authentication and the original encryption PEM for encrypted history. Compression rather than encryption provides most of the size savings; no GPU work is involved.

The v3 memory protocol stores append-only encrypted batches of up to 32 records. A changed metadata object is stored separately. An encrypted index is committed last, using GitHub blob SHA conflict checks. Existing acknowledged memory records are not uploaded again. Startup reads the index, metadata and at most eight recent batches; old batches are fetched on demand using a bounded keyword index. Local SQLite retains up to 1,000 acknowledged recent memory rows plus all unsynced rows; this is a row limit, not a hard disk or total process-memory cap.

After a successful chat reply, a background scheduler queues the cached records for upload (normally on its next polling cycle, with retries on failure). The 15-minute periodic check is a fallback. Offline records stay on SSD until acknowledged. GitHub App credentials and the original encryption PEM remain local. Local SQLite is not encrypted by this feature.

The private repository visibility and identity are checked before writes. Legacy snapshots remain intact for conservative migration. Divergent histories and unsynced local edits block automatic overwrite. The index is currently rewritten on each changed sync; changed metadata is rewritten as a unit. The 32 MiB uncompressed / 12 MiB encrypted per-object limits and GitHub repository/API limits still apply. This is a single-writer prototype, not unlimited storage or a multi-device merge system. Keep a separate backup; Git history accumulates encrypted objects and is not a reliable deletion mechanism.

## Raw and cognitive memory

- Raw memory keeps completed user/assistant turns. Existing proactive discovery messages remain recorded in private memory. Raw chat is not discarded when the model chooses not to extract a note.
- Cognitive memory consists of selected durable notes (explicit preferences, goals, projects, important user-stated events or confirmed decisions), reflections and public-source knowledge. The local model may return an empty note. Extracted notes are tentative, source-linked to the originating chat row IDs, and exact duplicates in the current cache are skipped.
- Retrieval ranks relevant cognitive records before raw dialogue, retaining raw evidence where available. The bounded archive search is keyword-based; old relevant records can still be missed. The model does not change its weights, and extraction can fail or be inaccurate.
- Both types use the existing encrypted private GitHub archive. Public publication remains restricted to validated public source references.

## How it works

- One worker at a time; autonomy, sync and indexing run on a bounded scheduler. Settings and feedback edits may briefly be rejected while the worker is busy.
- EVA selects from allowed public topics based on profile, notes, feedback and curiosity. Search providers: arXiv metadata and Hacker News discussion metadata via Algolia. It does not read linked articles, browse arbitrary sites or verify all claims; recommendations are predictions.
- Only fixed public category queries are sent to these search providers. Raw profile and chat content are not part of those queries. Topics themselves may reveal interests.
- Local SQLite is a persistent working cache and offline pending journal. GitHub is the acknowledged archive. Optional Ollama embeddings support local cosine retrieval; archived batches are searched by encrypted keyword metadata and fetched only as needed. Missing vectors are reindexed one record per idle cycle. Memory consolidation preserves original notes.
- Exploration discoveries appear in the local web conversation and activity page. The PC, Ollama and EVA must be running.
- **Autonomous life engine:** in both the local web and owner-only Discord frontends, a unified model-driven scheduler replaces the separate periodic exploration and follow-up loops. It supplies actual local time, elapsed time since user and assistant messages, recent discoveries, feedback and private memory. The model proposes an intention and a wake delay (5 seconds to 24 hours); at wake-up it chooses rest, chat, public-source exploration, grounded reflection or sharing an actual unshared discovery. Rest remains a valid choice and continues periodic reconsideration. User messages invalidate pending decisions and interrupt autonomous inference. A public network request already in progress may finish without holding the model lock; stale results are discarded. At most two unanswered proactive messages are allowed, explorations have a one-minute cooldown (60 seconds from the start of the last attempt or latest saved public discovery), and reflections require new evidence and a one-hour cooldown. Discoveries and reflections are saved as private memory; only successfully delivered proactive messages are recorded as assistant dialogue. Public source publication remains separately controlled. The default-on life engine and its individual action switches can be configured from Settings. Intentions and timers are session-local, not resumed after restart. The web-only mode uses the same unified scheduler and disables the legacy periodic exploration loop. Use the web Wake now, Explore now, Pause autonomy and Resume autonomy controls. The web page displays the current life status and scheduled wake time. Foreground web chat invalidates autonomous work before acquiring the shared model lock; web replies retain the existing streaming path. Run one frontend process at a time (START_WEB.bat or the Discord launch); both use the same memory database, not two separate agents.
- Public publication exports only deterministic arXiv or Hacker News source links under discoveries/. No generated summaries, profile or conversation text are exported. Public selections can still reveal interests; enable only if acceptable.
- The GitHub App receives short-lived repository-scoped tokens. The model cannot read PEM files, execute shell commands or choose arbitrary URLs.
- The server binds to localhost only. Do not expose it to the internet.

## Testing

`python -m unittest discover -s tests -v`

Offline test cases cover encryption, wrong keys, corrupt ciphertext, persistence, restoring a new device, incremental uploads, lazy archive retrieval, failed-upload retention, conflict handling, visibility guards and public/private separation. Public GitHub Actions runs compile checks and the public test suite; private integration and personal skill tests run in the private skill repository. Real Ollama, GPU, live search and GitHub App connectivity require integration testing on your machine. No benchmark or capability-improvement result is claimed.

## Roadmap

Sharded cloud indexes and metadata, disk-byte quota and explicit memory deletion/export controls, broader safe search sources, deduplication and provenance, notification delivery, stronger local resource management, and evaluation of preference learning. Optional parameter training is a separate future experiment.

### Skills

Gemini, Weather and the router are public. Personal integrations are optional and loaded only if installed. See [skills/README.md](skills/README.md).

### Task-specific thinking

For supported Qwen models, skill selection uses non-thinking structured output with a 256-token generation budget. Autonomous activity selection uses non-thinking structured output with a 768-token generation budget and at least 8192 context tokens. Public-source evaluation can still request thinking with a 2048-token budget. These are generation limits, not separate guaranteed thinking budgets. Invalid selector output triggers one structured retry; malformed autonomous/research JSON triggers a bounded non-thinking retry. Everyday replies keep the existing conversational Thinking setting (off by default), and durable memory extraction stays non-thinking. Internal thinking tokens are not shown in conversation or saved to memory; when the model returns them they appear in the local console. Local model compatibility and latency require real-machine verification.


### Temporal context and recall

Chat history and current inputs retain their original recorded message times, with elapsed seconds calculated by Python at inference preparation. Retrieved memory excerpts include their original recording timestamps, including archived records when available. Memory extraction distinguishes reported event time from message and memory recording time, and autonomous planning receives timestamped recent dialogue and notes. Current input records are excluded from historical retrieval. This is time-aware evidence for model reasoning, not a guarantee of exact event recall or model compliance. Existing memory records are not rewritten and no new memory schema is required.

### Project layout

- `core/`: application, conversation pipeline, autonomous life engine, and legacy follow-up module.
- `memory/`: private and incremental cloud memory.
- `integrations/`: external conversation adapters.
- `skills/`: public router, Gemini, Weather and Browser Bridge (including the generic Chrome extension); authorized installations overlay personal integrations locally.
- `web/`: local web interface.
- `setup/`: runtime setup and dependency lists.
- `tests/`: development regression tests (not run during ordinary startup).

Use the root `START_EVA.bat`, `START_WEB.bat` and `UPDATE_EVA.bat` as before. Existing local `data/`, `secrets/` and `.venv/` remain at the repository root; no migration of local private data is needed. The Browser Bridge 3.1 extension is now public at `skills/browser_bridge/extension/`. Existing unpacked installations must migrate to that directory once using `skills/browser_bridge/SETUP_BRIDGE.bat`; the original pairing key can be reused. Website access must be explicitly authorized in the extension popup.

### Local console diagnostics

When thinking is enabled, EVA prints the actual `message.thinking` text returned by Ollama, in bright pale lavender `[THINKING]` lines. Streaming responses are shown in bounded lines; non-streaming research shows thinking after the response arrives. Cyan `[DECISION]` identifies parsed decisions, yellow `[SKILL]` skill calls, green `[RESULT]` skill results, blue `[LIFE]` lifecycle events, and orange `[RETRY]` / `[WARNING]` recoverable conditions. Red `[ERROR]` identifies final failures in the structured inference paths. Color is enabled for supported interactive consoles, with plain-text labels as fallback; set `NO_COLOR` to disable ANSI color. No extra inference is performed and thinking is not included in chat or memory. Console output can contain private context, especially if redirected or copied; keep it private. A model may return no thinking text even when thinking is requested.

On a fresh application session, the unified life engine receives a one-time startup event and immediately chooses its first allowed activity. Greeting the owner is optional; it may rest, explore, reflect, share, or check a configured skill instead. Startup does not imply the computer itself has just booted. Incoming user messages take priority, and disabled autonomy remains disabled.

In the supported owner-only Discord DM frontend, `!wake` interrupts an autonomous wait and requests a fresh immediate decision. The optional argument selects one action for this wake only: `!wake explore`, `!wake chat`, `!wake rest`, `!wake reflect`, `!wake share`, `!wake grass` (alias `grass_check`), or `!wake weather` (alias `weather_check`). The action is validated by the program; it does not get replaced by another action if unavailable. Gemini exploration, rest and direct skill checks skip action-selection inference and use a 60-second next-wake delay on success; actions requiring model-generated content constrain the decision schema to the selected action. The independent Gemini topic selector still chooses the topic. Explicit action commands bypass only the selected action's cooldown (explore, reflect, grass or weather); plain `!wake` and automatic wakes retain all normal cooldowns. Enabled switches, provider quotas, tool configuration, reflection evidence requirements and pending user conversation still apply. A manual action updates the usual activity timestamps and does not change the configured cooldown. Invalid arguments show command help in the console. Identical pending requests are coalesced; a different pending selection replaces the previous one. Commands are not saved as dialogue and do not force a chat acknowledgement. Already-running external I/O may finish before the next decision. Subsequent wakes resume ordinary autonomous decisions.

All generative Ollama calls receive the computer's actual date, time, timezone and calendar year in a trusted runtime clock header. The header is refreshed before sending, including retries and skill phases. Completion diagnostics show the reported `done_reason`, `eval_count` (generated tokens) and configured `num_predict`; unavailable values are logged as unknown. `length` indicates a reported generation limit, not proof of the exact cause of an invalid JSON response. Retry remains bounded to one non-thinking attempt where applicable.

Autonomous decisions use a per-request JSON schema whose action enum matches the current eligible actions. Eligibility and cooldown remaining are computed by the program, not the model. Configured tools are not automatically useful; the agent may rest instead of choosing an unrelated activity. Invalid or unavailable choices are rejected, with one bounded retry when thinking was enabled, and eligibility is rechecked before execution. No particular owner task or skill choice is hardcoded.

### Autonomous memory and independent exploration

The life engine keeps separate bounded views of recent dialogue, owner profile notes (up to eight), relevant older owner evidence (up to three excerpts), and learned knowledge (up to four notes). Knowledge records cannot consume the owner-note allocation. Older owner evidence is ranked lexically from cached user messages and profile notes against recent user dialogue; when a real wake decision needs more evidence, the existing GitHub archive retrieval may fetch up to three relevant historical pages. This is bounded, query-dependent retrieval rather than full-history recall. Offline or unavailable archive access falls back to the local cache.

The autonomous action model decides whether to explore, but a separate non-thinking local request chooses the Gemini topic and opening. It receives public topic hints only when the decision indicates an explicit user-requested theme, recent opening attempts, learned-topic note counts, and the existing curiosity setting. It does not receive raw owner dialogue or private profile notes. It is free to choose any public domain and may continue a previous topic for a genuinely distinct question. Recent knowledge is evidence of what has been explored, not a prescribed interest list.

An exploration opening is recorded as an `exploration` memory with source `gemini:opening_attempt` in the existing private journal before the external request. It records an attempt, not successful retrieval or verified knowledge. Ordinary conversation retrieval excludes these records. The eight most recent cached opening attempts are used to reject exact or high lexical-overlap duplicates; one new topic selection is allowed, otherwise the exploration is skipped. The guard is lexical and cannot guarantee detection of every paraphrase or prevent all thematic repetition. Existing knowledge supplies topic counts before the first opening attempt has been recorded. No old memory is rewritten, no extra Gemini request is made by topic selection, and the normal private sync and cancellation behavior remain in place.

### Owner research tasks

Explicit owner requests for public information are identified locally from recent new user messages and their dialogue context. The task queue is separate from autonomous interests; it stores a public question, status, retry timestamp, attempt count and any undelivered result. A cursor prevents rescanning the same owner message after it has been classified. The queue is included in the existing private GitHub metadata (with the existing optional encryption setting); it is restored even when the original dialogue is outside the recent SQLite cache. Old metadata without task state remains compatible.

On startup, after a reply or on manual wake, the life engine checks for new owner tasks. A due owner task takes priority over independent topic selection. `!wake explore` retries an outstanding task immediately, bypassing its retry delay and normal exploration cooldown. Without a task it uses the independent free-exploration flow. Explicit cancellation in user dialogue removes the relevant task when recognized by the local classifier. Ordinary conversation and assistant promises alone do not create or complete tasks.

Owner tasks use their public question directly with Gemini Google Search, without forwarding raw private dialogue. A complete and relevant Gemini answer is sufficient, even without search metadata. EVA trusts Gemini as a knowledge partner by default, without independent fact checking; Gemini may still be wrong. No citation list is appended to owner task reports. Local relevance evaluation rejects missing or unrelated answers. Successful results are saved as ready, sent to the verified owner DM, and only after acknowledged delivery are atomically recorded in ordinary memory and removed from the queue. Failed searches are retried after five minutes, up to three automatic attempts; a failed task remains available for manual retry or cancellation. Pending tasks limit ordinary rest/recheck intervals to five minutes. Provider quotas, disabled features, and interruption by new user messages still apply. No fictitious scanning or completion claims are accepted as program evidence.

The queue is bounded to eight outstanding tasks. The initial task classifier examines the latest 16 dialogue records and emits one operation per scan, so old or multiple requests can be missed; an explicit renewed request can recover an unrecognized task. Live model classification, grounding quality and web/Discord delivery require local verification.

