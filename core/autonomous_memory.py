"""Bounded, separate memory views for the autonomous life engine.

All records remain in the existing GitHub-backed memory journal. This module
builds local context; it does not create a second memory store or send private
records to external models.
"""
import json
import re
from memory import cloud_memory

OWNER_RECENT = 8
KNOWLEDGE_RECENT = 4
ATTEMPT_RECENT = 8
RELATED_LIMIT = 3
ATTEMPT_KIND = "exploration"


def excerpt(value, limit):
    return str(value or "").strip()[:limit]


def note_preview(body):
    # Existing Gemini notes contain a repeated provenance header and long URLs.
    # Show the actual knowledge, not a header that consumes the entire excerpt.
    lines = str(body or "").splitlines()
    informative = []
    for line in lines:
        if line.startswith("Grounding references:"):
            break
        if line.startswith(("External Gemini conversation;", "Google Search ",
                            "No search references returned.")):
            continue
        informative.append(line)
    return excerpt("\n".join(informative) or body, 320)


def owner_query(history):
    return " ".join(excerpt(r["body"], 450) for r in history if r["kind"] == "user")[-1200:]


def related_owner_records(query, rows, excluded=(), limit=RELATED_LIMIT):
    """Lexical recall over owner evidence only, with a small independent budget."""
    q = cloud_memory.terms(query)
    if not q:
        return []
    excluded = set(excluded)
    scored = []
    seen = set()
    for row in rows:
        if row.get("kind") not in ("user", "profile_note") or row.get("id") in excluded:
            continue
        body = str(row.get("body", ""))
        signature = (row["kind"], body.strip())
        if signature in seen:
            continue
        terms = cloud_memory.terms(body)
        overlap = len(q & terms)
        if not overlap or overlap / max(1, min(len(q), len(terms))) < .15:
            continue
        seen.add(signature)
        score = overlap / max(1, len(q)) + .15 * (row["kind"] == "profile_note")
        scored.append((score, row.get("id", 0), row))
    scored.sort(key=lambda item: item[:2], reverse=True)
    return [row for _, _, row in scored[:limit]]


def owner_context(eva, history, recent_notes, now, *, archive=False):
    query = owner_query(history)
    excluded = {r["id"] for r in [*history, *recent_notes]}
    candidates = eva.rows(
        "SELECT id,kind,body,created,topic,source FROM memories "
        "WHERE kind IN ('user','profile_note') ORDER BY id DESC LIMIT 1000")
    related = related_owner_records(query, candidates, excluded)
    # Only wake-time context preparation may fetch historical pages. No extra
    # embedding/model call is required. Cached records still work offline.
    if archive and query and len(related) < RELATED_LIMIT:
        try:
            older = eva.autonomous_owner_archive(query)
            related = related_owner_records(query, [*candidates, *older], excluded)
        except Exception:
            pass
    return [{
        "id": r["id"], "kind": r["kind"], "text": excerpt(r["body"], 320),
        "recorded_at": eva.local_timestamp(r["created"]),
        "seconds_ago": eva.elapsed_seconds(r["created"], now),
    } for r in related]


def exploration_history(eva):
    attempts = eva.rows(
        "SELECT id,topic,body,created FROM memories WHERE kind=? ORDER BY id DESC LIMIT ?",
        (ATTEMPT_KIND, ATTEMPT_RECENT))
    recent = []
    for r in attempts:
        try:
            body = json.loads(r["body"])
            if not isinstance(body, dict) or not isinstance(body.get("question"), str):
                continue
        except (TypeError, ValueError):
            continue
        recent.append({"topic": excerpt(r["topic"], 80), "question": excerpt(body["question"], 500),
                       "attempted_at": eva.local_timestamp(r["created"])})
    # Bootstrap from historical knowledge even before the new journal exists.
    # Counts refer to notes, NOT exploration sessions.
    learned = eva.rows(
        "SELECT topic,COUNT(*) AS note_count,MAX(id) AS latest_id FROM memories "
        "WHERE kind='knowledge' AND topic<>'' GROUP BY topic ORDER BY latest_id DESC LIMIT 8")
    return {"recent_attempts": recent,
            "learned_topics": [{"topic": excerpt(r["topic"], 80), "note_count": r["note_count"]} for r in learned]}


def normalized_question(question):
    return re.sub(r"[^\w]+", "", str(question).casefold(), flags=re.UNICODE)


def duplicate_question(question, history):
    normalized = normalized_question(question)
    q = cloud_memory.terms(question)
    for attempt in history.get("recent_attempts", []):
        old = attempt.get("question", "")
        if normalized and normalized == normalized_question(old):
            return True
        prior = cloud_memory.terms(old)
        if min(len(q), len(prior)) >= 5 and len(q & prior) / max(1, len(q | prior)) >= .85:
            return True
    return False


def record_attempt(eva, topic, question):
    # This records an attempted opening, never claims API success or learning.
    return eva.remember(ATTEMPT_KIND, json.dumps({"question": question}, ensure_ascii=False),
                        eva.settings() | {"embedding": ""}, topic[:80], "gemini:opening_attempt")
