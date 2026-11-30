import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from core.autonomous_followup import Followups, parse_plan, parse_message, MAX_UNANSWERED
from core.interruptible_chat import Inbox


def plan(delay=5):
    return json.dumps({"schedule": True, "delay_seconds": delay, "hint": "a relevant thought"})


def message(text="A short thought"):
    return json.dumps({"send": True, "message": text})


class FollowupTests(unittest.IsolatedAsyncioTestCase):
    def make_worker(self):
        eva = SimpleNamespace(local_timestamp=lambda value: str(value))
        inbox = Inbox()
        worker = Followups(eva, inbox, Mock(), asyncio.Lock())
        inbox.on_input = worker.on_input
        return worker, inbox

    def test_plan_validation(self):
        self.assertEqual(parse_plan(plan(45)), (45.0, "a relevant thought"))
        for value in (0, -5, True, 86401, float("nan"), "10"):
            self.assertIsNone(parse_plan(plan(value)))
        self.assertIsNone(parse_plan('{"schedule":false}'))
        self.assertIsNone(parse_plan("not JSON"))
        self.assertIsNone(parse_message('{"send":false}'))
        self.assertIsNone(parse_message(message("x" * 301)))
        self.assertEqual(parse_message(message()), "A short thought")

    async def test_silence_does_not_schedule(self):
        worker, _ = self.make_worker()
        worker.infer = AsyncMock(return_value='{"schedule":false}')
        worker.deliver = AsyncMock()
        await worker.chain(0)
        worker.deliver.assert_not_awaited()
        self.assertEqual(worker.infer.await_count, 1)

    async def test_new_message_cancels_wait(self):
        worker, inbox = self.make_worker()
        worker.infer = AsyncMock(return_value=plan(600))
        worker.deliver = AsyncMock()
        entered = asyncio.Event()
        real_wait = worker.wait_until

        async def wait(epoch, deadline):
            entered.set()
            return await real_wait(epoch, deadline)

        worker.wait_until = wait
        task = asyncio.create_task(worker.chain(0))
        await asyncio.wait_for(entered.wait(), 1)
        inbox.add(1, "new user message")
        await asyncio.wait_for(task, 1)
        worker.deliver.assert_not_awaited()
        self.assertFalse(worker.valid(0))

    async def test_wake_can_cancel(self):
        worker, _ = self.make_worker()
        worker.infer = AsyncMock(side_effect=[plan(), '{"send":false}'])
        worker.wait_until = AsyncMock(return_value=True)
        worker.deliver = AsyncMock()
        await worker.chain(0)
        worker.deliver.assert_not_awaited()

    async def test_unanswered_limit_and_fresh_generation(self):
        worker, _ = self.make_worker()
        worker.infer = AsyncMock(side_effect=[plan(), message(), plan(100), message("second thought")])
        worker.wait_until = AsyncMock(return_value=True)
        worker.deliver = AsyncMock(return_value=True)
        await worker.chain(0)
        self.assertEqual(worker.deliver.await_count, MAX_UNANSWERED)
        self.assertEqual(worker.infer.await_count, 2 * MAX_UNANSWERED)
        self.assertEqual(worker.deliver.await_args_list[-1].args[1], "second thought")

    async def test_pending_user_input_has_priority(self):
        worker, inbox = self.make_worker()
        inbox.add(1, "already waiting")
        worker.after_reply()
        self.assertIsNone(worker.job)
        worker.infer = AsyncMock()
        await worker.chain(worker.epoch)
        worker.infer.assert_not_awaited()

    async def test_input_interrupts_active_followup_generation(self):
        from threading import Lock
        worker, inbox = self.make_worker()
        worker.eva.LOCK = Lock()
        worker.eva.STATE = {"sync_status": "not synced", "activity": "idle"}
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def fake_generate(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch("core.autonomous_followup.prepare_request", return_value={ "test": True }), \
                patch("core.autonomous_followup.generate", side_effect=fake_generate):
            task = asyncio.create_task(worker.infer(0, "plan", 0))
            await asyncio.wait_for(started.wait(), 1)
            inbox.add(1, "interrupt")
            self.assertIsNone(await asyncio.wait_for(task, 1))
            self.assertTrue(cancelled.is_set())
            self.assertFalse(worker.eva.LOCK.locked())

if __name__ == "__main__":
    unittest.main()
