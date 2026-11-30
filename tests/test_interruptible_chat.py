import asyncio
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import eva
from core.interruptible_chat import Inbox, generate_current, pause_requested, record_inputs, run_inbox, discord_message_timestamp


class Channel:
    def __init__(self):
        self.sent = []
        self.sent_event = asyncio.Event()

    @asynccontextmanager
    async def typing(self):
        yield

    async def send(self, text):
        self.sent.append(text)
        self.sent_event.set()


class InterruptibleTests(unittest.IsolatedAsyncioTestCase):
    async def test_superseded_generation_is_cancelled(self):
        inbox = Inbox()
        inbox.add(1, "first")
        batch = inbox.snapshot()
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def fake_generate(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch("core.interruptible_chat.generate", side_effect=fake_generate):
            task = asyncio.create_task(generate_current(eva, inbox, batch, {}))
            await asyncio.wait_for(started.wait(), 2)
            inbox.add(2, "second")
            self.assertIsNone(await asyncio.wait_for(task, 2))
            self.assertTrue(cancelled.is_set())
            self.assertEqual(inbox.snapshot(), [(1, "first"), (2, "second")])

    async def test_worker_immediately_starts_and_only_sends_final_draft(self):
        inbox, channel = Inbox(), Channel()
        entered = asyncio.Event()
        calls = []

        def fake_prepare(eva, batch, ids):
            return {}, [], " ".join(t for _, t in batch), {
                "batch": batch,
                "messages": [{"role": "system", "content": "EVA"},
                             {"role": "user", "content": " ".join(t for _, t in batch)}],
                "think": False
            }

        async def fake_generate(eva, request):
            calls.append(request["batch"])
            if len(calls) == 1:
                entered.set()
                await asyncio.Event().wait()
            if request.get("format"):
                return '{"action":"reply","city":"","days":3}'
            return "combined response"

        with tempfile.TemporaryDirectory() as tmp, patch.object(eva, "DATA", Path(tmp)), \
                patch.dict(eva.STATE, {"sync_status": "not synced", "activity": "idle"}), \
                patch("core.interruptible_chat.prepare", side_effect=fake_prepare), \
                patch("core.interruptible_chat.generate", side_effect=fake_generate), \
                patch("core.interruptible_chat.extract"):
            task = asyncio.create_task(run_inbox(eva, inbox, channel, asyncio.Lock(), lambda s: [s]))
            try:
                inbox.add(100, "first")
                await asyncio.wait_for(entered.wait(), 1)
                inbox.add(101, "second")
                await asyncio.wait_for(channel.sent_event.wait(), 2)
                # Let the completed send be journaled before shutting down.
                for _ in range(100):
                    if eva.rows("SELECT id FROM memories WHERE kind='assistant'"):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(channel.sent, ["combined response"])
                self.assertEqual(calls, [[(100, "first")], [(100, "first"), (101, "second")],
                                         [(100, "first"), (101, "second")]])
                self.assertEqual(eva.rows("SELECT kind,body FROM memories ORDER BY id"), [
                    {"kind": "user", "body": "first"},
                    {"kind": "user", "body": "second"},
                    {"kind": "assistant", "body": "combined response"},
                ])
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_inputs_are_journaled_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(eva, "DATA", Path(tmp)):
            batch = [(10, "first"), (11, "second")]
            self.assertEqual(record_inputs(eva, batch), record_inputs(eva, batch))
            self.assertEqual(len(eva.rows("SELECT id FROM memories")), 2)

    async def test_message_timestamp_comes_from_snowflake(self):
        ms = 1795993860000
        snowflake = ((ms - 1420070400000) << 22) | 42
        self.assertEqual(discord_message_timestamp(snowflake), ms / 1000)

    async def test_pause_commands_are_exact(self):
        self.assertTrue(pause_requested("等等！"))
        self.assertTrue(pause_requested("先别回答"))
        self.assertFalse(pause_requested("等等，我想问另一个问题"))
        self.assertFalse(pause_requested("stop by the shop"))


if __name__ == "__main__":
    unittest.main()
