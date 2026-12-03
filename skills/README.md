# EVA Skills

The public router, Gemini and Weather run without private repository access. Gemini credentials and Weather configuration remain local.

Grass and future personal integrations such as ALAS live in the separate private repository. The router offers only installed supported skills; missing Grass does not prevent startup. Run `SYNC_PRIVATE_SKILLS.bat` once as an authorized owner. The resulting local opt-in marker (or existing private checkout/Grass setup) enables automatic private downloads on startup when missing and private updates with `UPDATE_EVA.bat`. Other public users are not prompted to access the private repository. Never commit personal credentials, browser data or memories.

New personal tools require a registered adapter before the model can invoke them.

The shared Python transport and generic Chrome extension are public under `skills/browser_bridge/`. Personal website rules and interpretation remain private. See [Browser Bridge setup](browser_bridge/README.md). No pairing keys or credentials are included.
