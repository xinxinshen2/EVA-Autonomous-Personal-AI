"""Encrypted, single-writer GitHub memory snapshots.

Only whitelisted memory fields are exported; credentials/config are excluded.
A GitHub App PEM is also the encryption key: retain it offline even after rotation.
"""
import base64
import hashlib
import io
from PIL import Image
import json
import os
import re
import time
import zlib
from core import task_memory
from contextlib import closing
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

GH = "https://api.github.com"
MANIFEST = "memory/manifest.json"
CHUNK = 384 * 1024
MAX_RAW = 32 * 1024 * 1024
MAX_ENCRYPTED = 12 * 1024 * 1024
AAD = b"EVA-private-memory-v1"
TABLES = {
    "memories": ("id", "kind", "body", "topic", "source", "created"),
    "discoveries": ("id", "topic", "title", "summary", "url", "score", "message", "feedback", "published", "created"),
    "preferences": ("topic", "score"),
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def key_from_pem(path):
    key = serialization.load_pem_private_key(Path(path).expanduser().read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise ValueError("An RSA GitHub App PEM (2048+ bit) is required.")
    return key


def key_id(key):
    return digest(key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))


def oaep():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=AAD)


def seal(raw, key):
    if len(raw) > MAX_RAW:
        raise ValueError("Memory exceeds the current snapshot size limit; export locally.")
    secret, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    packed = AESGCM(secret).encrypt(nonce, zlib.compress(raw, 6), AAD)
    if len(packed) > MAX_ENCRYPTED:
        raise ValueError("Encrypted snapshot exceeds the current size limit.")
    manifest = {
        "version": 1, "key": key_id(key), "nonce": base64.b64encode(nonce).decode(),
        "wrapped": base64.b64encode(key.public_key().encrypt(secret, oaep())).decode(),
        "sha256": digest(packed), "size": len(packed),
        "chunks": [digest(packed[i:i+CHUNK]) for i in range(0, len(packed), CHUNK)],
    }
    return manifest, packed


def unseal(manifest, packed, key):
    if manifest.get("version") != 1 or manifest.get("key") != key_id(key):
        raise ValueError("Snapshot requires its original encryption PEM.")
    if len(packed) > MAX_ENCRYPTED or digest(packed) != manifest["sha256"] or len(packed) != manifest["size"]:
        raise ValueError("Snapshot integrity check failed.")
    secret = key.decrypt(base64.b64decode(manifest["wrapped"], validate=True), oaep())
    compressed = AESGCM(secret).decrypt(base64.b64decode(manifest["nonce"], validate=True), packed, AAD)
    d = zlib.decompressobj()
    raw = d.decompress(compressed, MAX_RAW + 1)
    if len(raw) > MAX_RAW or not d.eof or d.unused_data or d.unconsumed_tail:
        raise ValueError("Invalid or oversized compressed memory.")
    return raw


MAX_AVATAR = 2 * 1024 * 1024


def avatar_bytes(value):
    if not isinstance(value, str) or len(value) > 4 * ((MAX_AVATAR + 2) // 3):
        raise ValueError("Avatar is too large or invalid.")
    raw = base64.b64decode(value, validate=True)
    if not raw or len(raw) > MAX_AVATAR:
        raise ValueError("Avatar is too large or empty.")
    with Image.open(io.BytesIO(raw)) as img:
        if img.format != "JPEG" or not (1 <= img.width <= 2048 and 1 <= img.height <= 2048):
            raise ValueError("Avatar must be a JPEG of at most 2048 by 2048 pixels.")
        img.verify()
    return raw


def snapshot(c):
    row = c.execute("SELECT value FROM settings WHERE id=1").fetchone()
    local = json.loads(row[0]) if row else {}
    value = {"version": 1, "profile": local.get("profile", ""), "identity": local.get("identity", "")}
    for table, cols in TABLES.items():
        value[table] = [dict(r) for r in c.execute(
            "SELECT " + ",".join(cols) + " FROM " + table + " ORDER BY " + cols[0])]
    tasks = task_memory.read_db(c)
    if tasks != task_memory.empty():
        value["task_memory"] = tasks
    avatar = c.execute("SELECT image FROM character WHERE id=1").fetchone()
    if avatar:
        value["version"] = 2
        value["avatar"] = base64.b64encode(avatar[0]).decode("ascii")
    return canonical(value)


def validate(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("version") not in (1, 2):
        raise ValueError("Unsupported snapshot schema.")
    if obj["version"] == 2:
        avatar_bytes(obj.get("avatar"))
    elif "avatar" in obj:
        raise ValueError("Avatar requires snapshot schema 2.")
    for name in ("profile", "identity"):
        if not isinstance(obj.get(name), str) or len(obj[name]) > 6000:
            raise ValueError("Invalid profile or identity.")
    for table, cols in TABLES.items():
        if not isinstance(obj.get(table), list):
            raise ValueError("Invalid memory table.")
        seen = set()
        for r in obj[table]:
            if not isinstance(r, dict) or set(r) != set(cols):
                raise ValueError("Invalid memory record.")
            for col in cols:
                v = r[col]
                if col == "created":
                    if type(v) not in (int, float) or not 0 <= v < 1e12:
                        raise ValueError("Invalid timestamp.")
                elif col in ("score", "feedback", "published") or (col == "id" and table == "memories"):
                    if type(v) is not int:
                        raise ValueError("Invalid integer.")
                elif not isinstance(v, str) or len(v) > 12000:
                    raise ValueError("Invalid text.")
            if r[cols[0]] in seen:
                raise ValueError("Duplicate memory key.")
            seen.add(r[cols[0]])
    if "task_memory" in obj:
        task_memory.validate(obj["task_memory"])
    return obj


def empty(raw):
    v = validate(raw)
    return not v.get("avatar") and not v.get("task_memory", {}).get("tasks") and not any(v[k] for k in ("profile", "identity", *TABLES))


def apply(c, raw, expected, directory):
    obj = validate(raw)
    c.execute("BEGIN IMMEDIATE")
    try:
        before = snapshot(c)
        if digest(before) != digest(expected):
            raise ValueError("Local memory changed during sync; retry.")
        if not empty(before) and before != raw:
            backup = Path(directory) / ("pre-restore-" + str(time.time_ns()) + ".json")
            backup.write_bytes(before)
        for table, cols in TABLES.items():
            c.execute("DELETE FROM " + table)
            c.executemany("INSERT INTO " + table + "(" + ",".join(cols) + ") VALUES (" +
                          ",".join("?" for _ in cols) + ")", [[r[k] for k in cols] for r in obj[table]])
        task_memory.write_db(c, obj.get("task_memory", task_memory.empty()))
        row = c.execute("SELECT value FROM settings WHERE id=1").fetchone()
        s = json.loads(row[0]) if row else {}
        c.execute("DELETE FROM character")
        if obj.get("avatar"):
            c.execute("INSERT INTO character VALUES (1,?)", (avatar_bytes(obj["avatar"]),))
        # Never restore credentials, publication switches or model configuration.
        s.update(profile=obj["profile"], identity=obj["identity"])
        c.execute("INSERT OR REPLACE INTO settings VALUES (1,?)", (json.dumps(s),))
        c.commit()
    except Exception:
        c.rollback()
        raise


class Remote:
    def __init__(self, repo, headers, client=None):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/EVA-Private-Memory", repo, re.I):
            raise ValueError("Private target must be owner/EVA-Private-Memory.")
        self.repo = repo
        self.client = client or httpx.Client(headers=headers, timeout=30, trust_env=False)
        self.root = GH + "/repos/" + repo

    def close(self):
        self.client.close()

    def check(self):
        r = self.client.get(self.root)
        if not r.is_success:
            raise ValueError("Private repository access check: HTTP " + str(r.status_code) +
                             ". Verify the repository name and App installation access.")
        data = r.json()
        if data.get("private") is not True or data.get("visibility") != "private":
            raise ValueError("Refusing sync: target is not a Private repository.")
        if data.get("full_name", "").lower() != self.repo.lower():
            raise ValueError("Repository identity mismatch.")

    def get(self, path):
        r = self.client.get(self.root + "/contents/" + path)
        if r.status_code == 404:
            return None, None
        if not r.is_success:
            raise ValueError("Private repository file read: HTTP " + str(r.status_code) + ". Check Contents permission.")
        obj = r.json()
        if obj.get("type") != "file" or obj.get("encoding") != "base64":
            raise ValueError("Unexpected remote file.")
        return base64.b64decode(obj["content"]), obj["sha"]

    def put(self, path, raw, sha=None):
        self.check()
        payload = {"message": "EVA: private memory sync", "content": base64.b64encode(raw).decode()}
        if sha:
            payload["sha"] = sha
        r = self.client.put(self.root + "/contents/" + path, json=payload)
        if not r.is_success:
            raise ValueError("Private repository file write: HTTP " + str(r.status_code) + ". Check Contents write permission and repository rules.")
        return r.json()["content"]["sha"]

    def read_snapshot(self, key):
        self.check()
        raw, sha = self.get(MANIFEST)
        if raw is None:
            return None, None
        m = json.loads(raw)
        if m.get("version") != 1 or m.get("key") != key_id(key):
            raise ValueError("Remote snapshot requires its original encryption PEM.")
        chunks = m.get("chunks")
        if (not isinstance(chunks, list) or not 1 <= len(chunks) <= MAX_ENCRYPTED // CHUNK + 1
                or not all(isinstance(x, str) and re.fullmatch(r"[a-f0-9]{64}", x) for x in chunks)):
            raise ValueError("Invalid remote manifest.")
        packed = bytearray()
        for part in chunks:
            blob, _ = self.get("memory/chunks/" + part + ".bin")
            if blob is None or len(blob) > CHUNK or digest(blob) != part:
                raise ValueError("Missing or corrupt memory chunk.")
            packed.extend(blob)
            if len(packed) > MAX_ENCRYPTED:
                raise ValueError("Oversized encrypted snapshot.")
        return unseal(m, bytes(packed), key), sha

    def write_snapshot(self, raw, key, expected):
        self.check()
        manifest, packed = seal(raw, key)
        for i, part in enumerate(manifest["chunks"]):
            path = "memory/chunks/" + part + ".bin"
            chunk = packed[i*CHUNK:(i+1)*CHUNK]
            old, _ = self.get(path)
            if old is None:
                self.put(path, chunk)
            elif old != chunk:
                raise ValueError("Remote chunk integrity mismatch.")
        # Manifest is the commit point. Never overwrite a competing writer.
        _, current = self.get(MANIFEST)
        if current != expected:
            raise ValueError("Remote changed during sync; retry.")
        return self.put(MANIFEST, canonical(manifest), expected)


def sync(db, directory, remote, key, mode="auto"):
    """auto: pull if unchanged/pristine, push if remote unchanged; restore: explicit remote wins."""
    with closing(db()) as c:
        c.execute("CREATE TABLE IF NOT EXISTS sync_state (repo TEXT PRIMARY KEY, remote_sha TEXT, local_hash TEXT)")
        c.commit()
        c.execute("BEGIN")
        local = snapshot(c)
        meta = c.execute("SELECT remote_sha,local_hash FROM sync_state WHERE repo=?", (remote.repo.lower(),)).fetchone()
        c.commit()
        other, sha = remote.read_snapshot(key)
        h = digest(local)
        if other is not None:
            validate(other)
        if mode == "restore":
            if other is None:
                raise ValueError("No remote snapshot exists.")
            apply(c, other, local, directory)
            h, action = digest(other), "restored"
        elif other is not None and digest(other) == h:
            action = "unchanged"
        elif other is None:
            if meta and meta["remote_sha"]:
                raise ValueError("Remote manifest disappeared; refusing to overwrite.")
            if empty(local):
                return "No memories to sync."
            sha, action = remote.write_snapshot(local, key, None), "uploaded"
        elif empty(local) and meta is None:
            apply(c, other, local, directory)
            h, action = digest(other), "restored"
        elif meta and sha == meta["remote_sha"]:
            sha, action = remote.write_snapshot(local, key, sha), "uploaded"
        elif meta and h == meta["local_hash"]:
            apply(c, other, local, directory)
            h, action = digest(other), "restored"
        else:
            raise ValueError("Local and remote memories differ; automatic overwrite refused. Back up locally or use explicit restore.")
        with c:
            c.execute("INSERT OR REPLACE INTO sync_state VALUES (?,?,?)", (remote.repo.lower(), sha, h))
        return action
