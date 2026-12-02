"""Interruptible owner chat. No fixed debounce; one model worker at a time."""
import asyncio
import json
import re
from collections import OrderedDict

import httpx
from skills.optional import grass
from skills import router
from core.console_log import ThinkingLog, log, log_generation_end
from core.model_context import refresh_request_clock


class Inbox:
    def __init__(self):
        self.pending = OrderedDict()
        self.changed = asyncio.Event()
        self.on_input = None

    def add(self, ident, text):
        if ident not in self.pending:
            self.pending[ident] = text
            if self.on_input is not None:
                self.on_input()
            self.changed.set()

    def snapshot(self):
        return sorted(self.pending.items())

    def acknowledge(self, batch):
        for ident, _ in batch:
            self.pending.pop(ident, None)

    def is_current(self, batch):
        return self.snapshot() == batch


def pause_requested(text):
    normalized = re.sub(r"[。！？!?，,.\s]+$", "", text.strip().lower())
    return normalized in {"等等", "等一下", "等一等", "先别回答", "先别回", "先不要回答",
                          "wait", "hold on", "don't answer yet", "stop"}


async def finish_thread(fn, *args):
    """Do not release the shared worker lock while a synchronous DB/model task runs."""
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        finally:
            raise


def discord_message_timestamp(ident):
    # Discord snowflake timestamps are UTC milliseconds since 2015-01-01.
    return ((int(ident) >> 22) + 1420070400000) / 1000


def record_inputs(eva, batch):
    """Save each received message once, independently of generated answers."""
    ids = []
    with eva.db() as conn:
        for ident, text in batch:
            source = "discord:message:" + str(ident)
            row = conn.execute("SELECT id FROM memories WHERE kind='user' AND source=?",
                               (source,)).fetchone()
            if row:
                ids.append(row[0])
                continue
            cur = conn.execute(
                "INSERT INTO memories(kind,body,topic,source,created,vector,embed_model) "
                "VALUES(?,?,?,?,?,NULL,NULL)",
                ("user", text, "", source, discord_message_timestamp(ident)))
            ids.append(cur.lastrowid)
    eva.request_sync()
    return ids


def prepare(eva, batch, ids):
    s = eva.settings()
    # The entire pending turn is sent once, not also as historical messages.
    marks = ",".join("?" for _ in ids)
    history = list(reversed(eva.rows(
        "SELECT kind,body,created,topic,source FROM memories WHERE kind IN ('user','assistant') "
        "AND id NOT IN (" + marks + ") ORDER BY id DESC LIMIT 6", tuple(ids))))
    # Raw inputs remain complete in SQLite. Bound only the inference context.
    merged = "\n".join(text for _, text in batch)
    prompt = merged[-6500:]
    now = eva.time.time()
    stamps = [discord_message_timestamp(ident) for ident, _ in batch]
    memory = eva.retrieve(prompt, s, exclude_ids=ids, now=now)
    system = eva.conversation_system(s, memory, history, stamps)
    # Keep each merged input paired with its own trusted timestamp. Bound text
    # before adding metadata so truncation never detaches a timestamp.
    remaining = 5500
    timed = []
    for (ident, text), stamp in reversed(list(zip(batch, stamps))):
        if remaining <= 0:
            break
        body = text[-remaining:]
        timed.append(eva.timed_message(body, stamp, now))
        remaining -= len(body) + 130
    timed_prompt = "\n\n".join(reversed(timed))
    identity = str(s.get("identity") or "").strip()
    print("Chat character: " + (str(len(identity)) + " characters loaded" if identity else "MISSING")
          + "; local time " + eva.local_timestamp(eva.time.time()) + ".", flush=True)
    return s, history, prompt, eva.model_request(
        s, system, timed_prompt, stream=True, history=eva.dialogue_messages(history, now=now))


async def generate(eva, request, label="chat", *, capture_analysis=False):
    """Cancellation closes the streaming HTTP request, rather than killing a thread."""
    parts, size, done = [], 0, False
    reasoning_parts, reasoning_size = [], 0
    request = refresh_request_clock(request)
    final_event = None
    with ThinkingLog(request.get("think") is True, label) as thinking:
        async with httpx.AsyncClient(timeout=240, trust_env=False) as client:
            async with client.stream("POST", eva.OLLAMA + "/api/chat", json=request) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if event.get("error"):
                        raise ValueError("Model streaming failed.")
                    message = event.get("message", {})
                    thinking.feed(message)
                    if capture_analysis:
                        thought = message.get("thinking", "")
                        if isinstance(thought, str) and thought:
                            # Keep bounded transient analysis, never persistent console logs.
                            chunk = thought[:max(0, 24000 - reasoning_size)]
                            reasoning_parts.append(chunk)
                            reasoning_size += len(chunk)
                    token = message.get("content", "")
                    if not isinstance(token, str):
                        raise ValueError("Invalid model token.")
                    size += len(token)
                    if size > 12000:
                        raise ValueError("Model output exceeds memory limit.")
                    parts.append(token)
                    if event.get("done") is True:
                        done = True
                        final_event = event
                        break
    log_generation_end(final_event, request, label)
    answer = "".join(parts).strip()
    if capture_analysis and done:
        return {"content": answer, "thinking": "".join(reasoning_parts).strip(),
                "done_reason": (final_event or {}).get("done_reason", "unknown")}
    if not done or (not answer and not request.get("format")):
        raise ValueError("Incomplete or empty response.")
    return answer


async def generate_current(eva, inbox, batch, request):
    """Return None for a superseded draft. Await cancellation before restarting."""
    if not inbox.is_current(batch):
        return None
    inbox.changed.clear()
    draft = asyncio.create_task(generate(eva, request))
    new_input = asyncio.create_task(inbox.changed.wait())
    try:
        await asyncio.wait((draft, new_input), return_when=asyncio.FIRST_COMPLETED)
        if not inbox.is_current(batch):
            return None
        return await draft
    finally:
        for task in (draft, new_input):
            if not task.done():
                task.cancel()
        await asyncio.gather(draft, new_input, return_exceptions=True)


def save_delivered(eva, s, ids, delivered):
    if not delivered:
        return None
    answer = "".join(delivered)
    with eva.db() as conn:
        cur = conn.execute(
            "INSERT INTO memories(kind,body,topic,source,created,vector,embed_model) "
            "VALUES(?,?,?,?,?,NULL,NULL)",
            ("assistant", answer, "", "discord:reply:" + ":".join(map(str, ids)),
             eva.time.time()))
        reply_id = cur.lastrowid
    eva.request_sync()
    return reply_id


def extract(eva, s, ids, reply_id, prompt, answer, history):
    try:
        marks = ",".join("?" for _ in ids)
        originals = eva.rows("SELECT body,created FROM memories WHERE id IN (" + marks +
                             ") ORDER BY id", tuple(ids)) if ids else []
        timed = "\n".join(eva.timed_message(r["body"], r["created"]) for r in originals)
        eva.extract_cognitive_memory(s, timed or prompt, answer, recent=history,
                                     source="chat:" + ":".join(map(str, [*ids, reply_id])),
                                     message_times=[r["created"] for r in originals])
    except Exception:
        # Already-delivered raw dialogue is committed.
        pass


async def run_inbox(eva, inbox, channel, active, split_reply, after_reply=None):
    """Only the send boundary commits a model answer; new input supersedes drafts."""
    while True:
        await inbox.changed.wait()
        inbox.changed.clear()
        if not inbox.pending:
            continue
        async with active:
            while inbox.pending:
                while (eva.STATE["sync_status"] == "waiting for initial sync"
                       or not eva.LOCK.acquire(blocking=False)):
                    await asyncio.sleep(.25)
                batch = inbox.snapshot()
                inbox.changed.clear()
                try:
                    eva.STATE["activity"] = "chatting"
                    ids = await finish_thread(record_inputs, eva, batch)
                    if not inbox.is_current(batch):
                        continue
                    if pause_requested(batch[-1][1]):
                        print("Owner requested a pause; waiting for the next message.", flush=True)
                        break
                    async with channel.typing():
                        s, history, prompt, request = await finish_thread(prepare, eva, batch, ids)
                        turn = router.Turn(request, message=prompt)
                        answer = None
                        while inbox.is_current(batch) and not turn.ready:
                            draft = await generate_current(eva, inbox, batch, turn.request)
                            if draft is None or not inbox.is_current(batch):
                                break
                            turn.select(draft)
                        if turn.ready and inbox.is_current(batch):
                            for call in turn.calls:
                                if not inbox.is_current(batch):
                                    break
                                log("SKILL", "Skill call: " + call[0])
                                data = await finish_thread(router.execute, call)
                                if not inbox.is_current(batch):
                                    break
                                turn.add(call, data)
                            if inbox.is_current(batch):
                                answer = turn.direct_answer()
                                if answer is None:
                                    draft = await generate_current(eva, inbox, batch, turn.prepare_answer())
                                    if draft is not None and inbox.is_current(batch):
                                        answer = turn.finish(draft)
                        if answer is None or not inbox.is_current(batch):
                            print("New owner message: superseded draft discarded; regenerating.", flush=True)
                            continue
                    # Exiting typing() can await; check again immediately before sending.
                    if not inbox.is_current(batch):
                        continue
                    delivered = []
                    try:
                        for part in split_reply(answer):
                            await channel.send(part)
                            delivered.append(part)
                    finally:
                        # Once transmission begins, finish this reply; new inputs belong
                        # to the next turn. Save confirmed delivered portions only.
                        inbox.acknowledge(batch)
                        reply_id = await finish_thread(save_delivered, eva, s, ids, delivered)
                    print("Owner DM reply sent.", flush=True)
                    if reply_id is not None:
                        if turn.grass_login_notice():
                            await finish_thread(grass.mark_login_notified)
                        if not turn.records:
                            await finish_thread(extract, eva, s, ids, reply_id,
                                            prompt, "".join(delivered), history)
                        if after_reply is not None and not inbox.pending:
                            after_reply()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print("Owner chat failed: " + type(exc).__name__ + ".", flush=True)
                    # If a new message superseded a failed draft, try the combined turn.
                    if not inbox.is_current(batch) and any(
                            ident in inbox.pending for ident, _ in batch):
                        continue
                    inbox.acknowledge(batch)
                    try:
                        await channel.send("这次没能完成回复，主人可以再试一次。")
                    except Exception:
                        print("Owner chat error notice delivery failed.", flush=True)
                finally:
                    eva.STATE["activity"] = "idle"
                    eva.LOCK.release()
