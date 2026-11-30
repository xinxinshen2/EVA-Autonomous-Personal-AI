"""GitHub-authoritative append-only memory archive and bounded SQLite cache.

A local pending journal survives offline use. Only an acknowledged remote index
allows eviction. Single writer, optional application encryption, compare-and-swap index commit.
"""
import json
import re
import heapq
import zlib
from contextlib import closing

from memory import private_memory as pm
from core import task_memory

INDEX = "memory/v3/index.json"
OBJECTS = "memory/v3/objects/"
PAGE = 32
CACHE_ROWS = 1000
RECENT_PAGES = 8
MAX_FETCH_PAGES = 3
MAX_TERMS = 256
MAX_PAGES = 50000
COLS = pm.TABLES["memories"]
TOKEN = re.compile(r"[a-z0-9_]{2,}|[\u3400-\u9fff]+", re.I)


def terms(text):
    result = set()
    for word in TOKEN.findall(text.lower()):
        if "\u3400" <= word[0] <= "\u9fff":
            result.update(word[i:i+2] for i in range(max(1, len(word)-1)))
        else:
            result.add(word[:64])
    return result - {"the", "and", "you", "your", "what", "how", "that", "this", "was", "are", "hi", "hello", "is", "to", "of", "in", "it", "我想", "这个", "那个", "什么", "可以", "你好"}


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS cloud_state (
        id INTEGER PRIMARY KEY CHECK(id=1), repo TEXT NOT NULL, head TEXT NOT NULL,
        high INTEGER NOT NULL, total INTEGER NOT NULL, meta_hash TEXT NOT NULL,
        meta_ref TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cloud_pages (
        first_id INTEGER PRIMARY KEY, last_id INTEGER NOT NULL, entry TEXT NOT NULL)""")


def status(c):
    st = c.execute("SELECT * FROM cloud_state WHERE id=1").fetchone()
    high = st["high"] if st else 0
    pending = c.execute("SELECT COUNT(*) FROM memories WHERE id>?", (high,)).fetchone()[0]
    return {"cloud_count": st["total"] if st else 0,
            "pending_count": pending,
            "cached_count": c.execute("SELECT COUNT(*) FROM memories").fetchone()[0]}


def metadata(c):
    row = c.execute("SELECT value FROM settings WHERE id=1").fetchone()
    s = json.loads(row[0]) if row else {}
    obj = {"version": 1, "profile": s.get("profile", ""), "identity": s.get("identity", ""),
           "memories": []}
    for table in ("discoveries", "preferences"):
        cols = pm.TABLES[table]
        obj[table] = [dict(r) for r in c.execute("SELECT " + ",".join(cols) +
                                               " FROM " + table + " ORDER BY " + cols[0])]
    tasks = task_memory.read_db(c)
    if tasks != task_memory.empty():
        obj["task_memory"] = tasks
    avatar = c.execute("SELECT image FROM character WHERE id=1").fetchone()
    if avatar:
        import base64
        obj.update(version=2, avatar=base64.b64encode(avatar[0]).decode("ascii"))
    raw = pm.canonical(obj)
    pm.validate(raw)
    return raw


def read_object(remote, key, ref):
    chunks = ref.get("chunks")
    if (not isinstance(chunks, list) or not 1 <= len(chunks) <= pm.MAX_ENCRYPTED // pm.CHUNK + 1
            or not all(isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) for h in chunks)):
        raise ValueError("Invalid encrypted object reference.")
    buf = bytearray()
    for h in chunks:
        raw, _ = remote.get(OBJECTS + h + ".bin")
        if raw is None or len(raw) > pm.CHUNK or pm.digest(raw) != h:
            raise ValueError("Missing or corrupt encrypted memory chunk.")
        buf.extend(raw)
        if len(buf) > pm.MAX_ENCRYPTED:
            raise ValueError("Oversized encrypted object.")
    packed = bytes(buf)
    if ref.get("version") == 2:
        if ref.get("codec") != "zlib" or ref.get("size") != len(packed) or ref.get("sha256") != pm.digest(packed):
            raise ValueError("Unencrypted memory object integrity check failed.")
        d = zlib.decompressobj()
        raw = d.decompress(packed, pm.MAX_RAW + 1)
        if len(raw) > pm.MAX_RAW or not d.eof or d.unused_data or d.unconsumed_tail:
            raise ValueError("Invalid or oversized compressed memory.")
        return raw
    return pm.unseal(ref, packed, key)


def write_object(remote, key, raw, *, encrypt=True):
    if encrypt:
        ref, cipher = pm.seal(raw, key)
    else:
        # Private repository access is still mandatory, even without client-side encryption.
        remote.check()
        if len(raw) > pm.MAX_RAW:
            raise ValueError("Memory exceeds the current snapshot size limit.")
        cipher = zlib.compress(raw, 6)
        if len(cipher) > pm.MAX_ENCRYPTED:
            raise ValueError("Compressed snapshot exceeds the current size limit.")
        ref = {"version": 2, "codec": "zlib", "sha256": pm.digest(cipher),
               "size": len(cipher), "chunks": [pm.digest(cipher[i:i+pm.CHUNK])
               for i in range(0, len(cipher), pm.CHUNK)]}
    for i, h in enumerate(ref["chunks"]):
        path = OBJECTS + h + ".bin"
        part = cipher[i*pm.CHUNK:(i+1)*pm.CHUNK]
        old, _ = remote.get(path)
        if old is None:
            remote.put(path, part)
        elif old != part:
            raise ValueError("Encrypted chunk collision.")
    return ref


def validate_index(obj):
    if not isinstance(obj, dict) or obj.get("version") != 3:
        raise ValueError("Unsupported cloud memory index.")
    pages = obj.get("pages")
    if not isinstance(pages, list) or len(pages) > MAX_PAGES:
        raise ValueError("Invalid or oversized cloud memory index.")
    high = total = 0
    for p in pages:
        if (not isinstance(p, dict) or type(p.get("first")) is not int
                or type(p.get("last")) is not int or type(p.get("count")) is not int
                or not high < p["first"] <= p["last"] or not 1 <= p["count"] <= PAGE
                or not isinstance(p.get("terms"), list) or len(p["terms"]) > MAX_TERMS
                or not all(isinstance(t, str) and len(t) <= 64 for t in p["terms"])
                or not isinstance(p.get("ref"), dict)):
            raise ValueError("Invalid cloud memory page.")
        high, total = p["last"], total + p["count"]
    if (obj.get("high") != high or obj.get("total") != total
            or not isinstance(obj.get("meta_ref"), dict)
            or not isinstance(obj.get("meta_hash"), str)):
        raise ValueError("Invalid cloud memory index counters.")
    return obj


def page_records(remote, key, p):
    obj = json.loads(read_object(remote, key, p["ref"]))
    if not isinstance(obj, list) or len(obj) != p["count"]:
        raise ValueError("Invalid cloud page size.")
    # Reuse strict legacy record validation, not arbitrary remote SQL or instructions.
    pm.validate(pm.canonical({"version": 1, "profile": "", "identity": "",
                              "memories": obj, "discoveries": [], "preferences": []}))
    ids = [r["id"] for r in obj]
    if ids != sorted(set(ids)) or ids[0] != p["first"] or ids[-1] != p["last"]:
        raise ValueError("Cloud page IDs do not match index.")
    return obj


def local_index(c, st):
    return {"version": 3, "high": st["high"], "total": st["total"],
            "meta_hash": st["meta_hash"], "meta_ref": json.loads(st["meta_ref"]),
            "pages": [json.loads(r[0]) for r in c.execute("SELECT entry FROM cloud_pages ORDER BY first_id")]}


def set_index(c, repo, head, idx):
    c.execute("DELETE FROM cloud_pages")
    c.executemany("INSERT INTO cloud_pages VALUES (?,?,?)",
                  ((p["first"], p["last"], json.dumps(p, ensure_ascii=False)) for p in idx["pages"]))
    c.execute("INSERT OR REPLACE INTO cloud_state VALUES (1,?,?,?,?,?,?)",
              (repo.lower(), head, idx["high"], idx["total"], idx["meta_hash"],
               json.dumps(idx["meta_ref"])))


def prune(c, high):
    # Never remove unacknowledged records. Keep newest 1000 acknowledged entries.
    c.execute("""DELETE FROM memories WHERE id<=? AND id NOT IN
        (SELECT id FROM memories WHERE id<=? ORDER BY id DESC LIMIT ?)""",
              (high, high, CACHE_ROWS))


def install_index(c, remote, key, idx, head):
    raw = read_object(remote, key, idx["meta_ref"])
    if pm.digest(raw) != idx["meta_hash"]:
        raise ValueError("Cloud metadata integrity check failed.")
    meta = pm.validate(raw)
    if meta["memories"]:
        raise ValueError("Metadata must not include journal records.")
    recent = []
    # A page may contain fewer than PAGE rows (e.g. one chat per sync).
    for p in reversed(idx["pages"][-RECENT_PAGES:]):
        recent.extend(page_records(remote, key, p))
        if len(recent) >= CACHE_ROWS:
            break
    recent = sorted(recent, key=lambda r: r["id"])[-CACHE_ROWS:]
    with c:
        c.execute("DELETE FROM memories")
        c.executemany("INSERT INTO memories(" + ",".join(COLS) + ") VALUES (" +
                      ",".join("?" for _ in COLS) + ")", ([r[k] for k in COLS] for r in recent))
        for table in ("discoveries", "preferences"):
            cols = pm.TABLES[table]
            c.execute("DELETE FROM " + table)
            c.executemany("INSERT INTO " + table + "(" + ",".join(cols) + ") VALUES (" +
                          ",".join("?" for _ in cols) + ")", ([r[k] for k in cols] for r in meta[table]))
        task_memory.write_db(c, meta.get("task_memory", task_memory.empty()))
        row = c.execute("SELECT value FROM settings WHERE id=1").fetchone()
        s = json.loads(row[0]) if row else {}
        s.update(profile=meta["profile"], identity=meta["identity"])
        c.execute("INSERT OR REPLACE INTO settings VALUES (1,?)", (json.dumps(s),))
        c.execute("DELETE FROM character")
        if meta.get("avatar"):
            c.execute("INSERT INTO character VALUES (1,?)", (pm.avatar_bytes(meta["avatar"]),))
        set_index(c, remote.repo, head, idx)


def sync(db, directory, remote, key, mode="auto", *, encrypt=True):
    remote.check()
    envelope, head = remote.get(INDEX)
    with closing(db()) as c:
        st = c.execute("SELECT * FROM cloud_state WHERE id=1").fetchone()
        if st and st["repo"] != remote.repo.lower():
            raise ValueError("Cloud cache belongs to another repository; refusing cross-repo sync.")
        if st and envelope is None:
            raise ValueError("Cloud index disappeared; refusing overwrite.")
        if envelope is not None and (st is None or head != st["head"] or mode == "restore"):
            idx = validate_index(json.loads(read_object(remote, key, json.loads(envelope))))
            if st:
                dirty = status(c)["pending_count"] or pm.digest(metadata(c)) != st["meta_hash"]
            else:
                dirty = not pm.empty(pm.snapshot(c))
            if dirty:
                raise ValueError("Remote index differs and local data is unsynced; preserve cache and reconcile before restore.")
            install_index(c, remote, key, idx, head)
            return "restored"
        if mode == "restore":
            if envelope is None:
                # Existing snapshot recovery remains available without creating a new index.
                return pm.sync(db, directory, remote, key, "restore")
        if st is None:
            legacy, _ = remote.read_snapshot(key)
            if legacy is not None:
                # The legacy protocol refuses divergent histories; no old snapshot is deleted.
                pm.sync(db, directory, remote, key, "auto")
            idx = {"version": 3, "high": 0, "total": 0, "pages": [],
                   "meta_hash": "", "meta_ref": {}}
        else:
            idx = local_index(c, st)
        raw_meta = metadata(c)
        meta_hash = pm.digest(raw_meta)
        has_pending = c.execute("SELECT 1 FROM memories WHERE id>? LIMIT 1", (idx["high"],)).fetchone()
        # An explicit setting change affects subsequent new writes only. If no data changed,
        # keep existing objects and index intact rather than rewriting the archive.
        if st and not has_pending and meta_hash == idx["meta_hash"]:
            return "unchanged"
        if meta_hash != idx["meta_hash"]:
            idx["meta_ref"] = write_object(remote, key, raw_meta, encrypt=encrypt)
            idx["meta_hash"] = meta_hash
        # Stream pending rows in bounded batches; do not upload previously committed records.
        while True:
            batch = [dict(r) for r in c.execute("SELECT " + ",".join(COLS) +
                      " FROM memories WHERE id>? ORDER BY id LIMIT ?", (idx["high"], PAGE))]
            if not batch:
                break
            # Stable bounded keyword synopsis, encrypted as part of the index.
            words = {}
            for r in batch:
                for term in terms(r["body"] + " " + r["topic"]):
                    words[term] = words.get(term, 0) + 1
            synopsis = sorted(words, key=lambda t: (-words[t], t))[:MAX_TERMS]
            p = {"first": batch[0]["id"], "last": batch[-1]["id"], "count": len(batch),
                 "terms": synopsis, "ref": write_object(remote, key, pm.canonical(batch), encrypt=encrypt)}
            idx["pages"].append(p)
            idx["high"], idx["total"] = p["last"], idx["total"] + len(batch)
        validate_index(idx)
        ref = write_object(remote, key, pm.canonical(idx), encrypt=encrypt)
        _, current = remote.get(INDEX)
        if current != head:
            raise ValueError("Cloud index changed during sync; local cache retained.")
        new_head = remote.put(INDEX, pm.canonical(ref), head)
        # If this commit fails locally, preserve cache. Never evict before remote acknowledgement.
        with c:
            set_index(c, remote.repo, new_head, idx)
            prune(c, idx["high"])
        return "uploaded"


def archive_candidates(db, query, remote_factory, key_factory):
    """Retrieve at most three relevant historical pages, without downloading all history."""
    q = terms(query)
    if not q:
        return []
    with closing(db()) as c:
        st = c.execute("SELECT * FROM cloud_state WHERE id=1").fetchone()
        if not st:
            return []
        oldest = c.execute("SELECT MIN(id) FROM memories").fetchone()[0]
        if oldest is None:
            oldest = st["high"] + 1
        matches = []
        for row in c.execute("SELECT entry FROM cloud_pages WHERE first_id<?", (oldest,)):
            p = json.loads(row[0])
            score = len(q.intersection(p["terms"]))
            if score:
                item = (score, p["last"], p)
                if len(matches) < MAX_FETCH_PAGES:
                    heapq.heappush(matches, item)
                elif item[:2] > matches[0][:2]:
                    heapq.heapreplace(matches, item)
    if not matches:
        return []
    key = key_factory()
    remote = remote_factory()
    try:
        remote.check()
        out = []
        for _, _, p in sorted(matches, reverse=True):
            out.extend(r for r in page_records(remote, key, p) if r["id"] < oldest)
        return out
    finally:
        remote.close()
