# EVA Browser Bridge 3.1

Public Chrome extension and authenticated local Python transport. Optional private skills provide a declarative rule: exact URL/origins, bounded selectors, regular-expression matches, label/value rules or table-column rules. The extension returns matched values; interpretation stays with the skill.

## Windows setup

1. Start EVA once to create its Python environment, then close it.
2. Run `SETUP_BRIDGE.bat`. Remove the old unpacked extension if migrating.
3. Open chrome://extensions, enable Developer mode, Load unpacked from this directory's `extension/` folder.
4. Paste the local pairing code printed by setup and click Save & connect.
5. Enter each required exact website origin in the popup and click Allow site. Sign in normally in Chrome. Complete setup in the terminal.

The extension ID, host identifier and pairing file name are retained. Moving the unpacked extension directory may require re-entering the existing pairing code and re-authorizing websites. The setup updates native host registration to the public launcher.

## Safety and limitations

No model-generated rules, arbitrary JavaScript, shell commands, form values, cookies or browser storage reads. Trusted local skill source code defines the rules; only explicitly approved origins are accessible, and the reader checks the exact origin and page path. Chrome host permission patterns cover all ports of a host, so the extension also enforces exact origin/port in its local allowlist. Author narrow regexes and selectors that exclude private text. Navigation may activate/reload a tab, so use only pages safe to visit. The native pipe is authenticated locally and not exposed over TCP. Do not share the pairing key. Real browser integration depends on the website and requires local testing.

## Connection diagnostics

Version 3.1.0 checks the native host and extension protocol before each read. From the EVA root, run:

```cmd
.venv\Scripts\python.exe -c "from skills.browser_bridge import bridge as b; print(b.bridge_check(b.pairing_key(), wait=5, action='ping'))"
```

A ready result includes protocol 4 and extension_version 3.1.0. Unlike older local-only ping, this checks an actual reply from the extension. If protocol_mismatch or extension_no_reply appears, update EVA, completely close Chrome, reload the public extension, and reconnect. Reuse the existing pairing key.
