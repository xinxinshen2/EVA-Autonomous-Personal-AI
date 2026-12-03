"""Local web frontend for the same bounded LifeEngine used by Discord.

The web chat keeps its existing streaming/persistence path. Its pending turn
invalidates autonomous inference before acquiring the shared model lock.
"""
import asyncio
from contextlib import asynccontextmanager

from core.life_engine import LifeEngine, ACTIONS
from core.interruptible_chat import finish_thread


class WebInbox:
    def __init__(self):
        self.pending = False


class WebChannel:
    def __init__(self, eva):
        self.eva = eva

    async def send(self, text):
        # LifeEngine commits normal autonomous replies and research reports
        # to the shared database immediately after this local handoff.
        return None

    async def send_notice(self, text):
        # Operational notices are not otherwise journaled by LifeEngine.
        await finish_thread(self.eva.remember, "assistant", text,
                            self.eva.settings() | {"embedding": ""},
                            "operational_notice", "autonomous:notice")


class WebLife:
    def __init__(self, eva):
        self.eva = eva
        self.loop = asyncio.get_running_loop()
        self.inbox = WebInbox()
        self.engine = LifeEngine(eva, self.inbox, WebChannel(eva), asyncio.Lock())

    async def _begin(self):
        if self.inbox.pending:
            return False
        self.inbox.pending = True
        self.engine.on_input()
        return True

    def begin_chat(self):
        # Called from a web request worker, not the event-loop thread.
        return asyncio.run_coroutine_threadsafe(self._begin(), self.loop).result()

    def end_chat(self):
        def finish():
            self.inbox.pending = False
            self.engine.after_reply()
        self.loop.call_soon_threadsafe(finish)

    async def _wake(self, action):
        return self.engine.wake_now(action)

    def wake(self, action=None):
        if action is not None and action not in ACTIONS:
            return False
        return asyncio.run_coroutine_threadsafe(self._wake(action), self.loop).result()

    def settings_changed(self, enabled):
        def change():
            if not enabled:
                self.engine.on_input()
            elif not self.inbox.pending and not self.engine.ready:
                self.engine.start()
            else:
                self.engine.changed.set()
        self.loop.call_soon_threadsafe(change)

    @asynccontextmanager
    async def running(self):
        task = asyncio.create_task(self.engine.run())
        self.engine.start()
        try:
            yield self
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
