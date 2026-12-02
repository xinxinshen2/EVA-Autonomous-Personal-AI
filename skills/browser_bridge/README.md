# Browser Bridge

Shared local Python transport for EVA's optional browser-based skills. Uses Chrome Native Messaging and an authenticated Windows named pipe, not a TCP/HTTP listener. Only fixed read-only actions are accepted; arbitrary URLs, shell commands and scripts are not supported. Website adapters remain separate and can be installed privately. The existing host identifier and pairing file name are retained for compatibility. The actual pairing key is generated locally in ignored `secrets/`; it is never part of this source.

Public EVA runs normally without any browser adapter. The owner's existing extension and native host registration keep their current paths and identity.
