# EVA Skills

The public router, Gemini and Weather run without private repository access. Gemini credentials and Weather configuration remain local.

Grass and future personal integrations such as ALAS live in the separate private repository. The router offers only installed supported skills; missing Grass does not prevent startup. Run `SYNC_PRIVATE_SKILLS.bat` once as an authorized owner. The resulting local opt-in marker (or existing private checkout/Grass setup) enables automatic private downloads on startup when missing and private updates with `UPDATE_EVA.bat`. Other public users are not prompted to access the private repository. Never commit personal credentials, browser data or memories.

The source package currently has explicit optional Grass integration; new personal tools require a registered adapter before the model can invoke them.

The shared Python Browser Bridge is public under `skills/browser_bridge/`. It handles authenticated local Native Messaging and fixed read-only requests. Personal Chrome extension readers and their configuration remain private. No pairing keys or credentials are included. The public transport does not require or automatically connect to a private browser extension.
