"""Optional owner-only Discord DM frontend; does not start a web server."""
import asyncio
import json
import re
from datetime import datetime, timezone
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "secrets" / "discord.json"


def load_config(path=CONFIG):
    path = Path(path)
    if not path.exists():
        raise ValueError("Create secrets/discord.json first.")
    try:
        if path.stat().st_size > 8192:
            raise ValueError
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(obj, dict):
            raise ValueError
        token = obj.get("bot_token", "")
        owner = str(obj.get("owner_user_id", ""))
        if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{40,250}", token)
                or not re.fullmatch(r"[0-9]{17,22}", owner) or int(owner) <= 0):
            raise ValueError
        return token, int(owner)
    except (OSError, ValueError, TypeError):
        raise ValueError("Invalid Discord configuration: set bot_token and numeric owner_user_id.") from None


def allowed(message, owner_id):
    # Gateway-created DMChannel objects may have recipient=None even for valid DMs.
    # on_message separately requires an actual DMChannel (not group or guild).
    return (message.guild is None and not message.author.bot
            and message.author.id == owner_id)


def split_reply(text, limit=1900):
    # Count UTF-16 units conservatively for Discord's message length.
    parts, current, units = [], [], 0
    for ch in text:
        n = 2 if ord(ch) > 0xFFFF else 1
        if units + n > limit:
            parts.append("".join(current))
            current, units = [], 0
        current.append(ch)
        units += n
    if current:
        parts.append("".join(current))
    return parts


WAKE_ACTIONS = {
    "rest": "rest", "chat": "chat", "explore": "explore", "reflect": "reflect",
    "share": "share", "grass": "grass_check", "grass_check": "grass_check",
    "weather": "weather_check", "weather_check": "weather_check",
}
WAKE_HELP = "Commands: !wake [rest|chat|explore|reflect|share|grass|weather]"


def handle_control_message(text, life):
    """Owner-only wake commands; never enter normal dialogue memory."""
    parts = text.strip().casefold().split()
    if not parts or parts[0] != "!wake":
        return False
    if len(parts) > 2 or (len(parts) == 2 and parts[1] not in WAKE_ACTIONS):
        print("[LIFE] " + WAKE_HELP, flush=True)
        return True
    if life is None:
        print("[LIFE] Manual wake ignored: Life Engine not ready.", flush=True)
    elif len(parts) == 1:
        life.wake_now()
    else:
        life.wake_now(WAKE_ACTIONS[parts[1]])
    return True


async def serve(token, owner_id):
    import discord
    from core import eva
    from core.interruptible_chat import Inbox, run_inbox
    from core.life_engine import LifeEngine

    intents = discord.Intents.none()
    intents.guilds = True
    intents.dm_messages = True
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none(),
                            max_messages=None)
    active = asyncio.Lock()
    startup_initialized = False
    owner_channel = None
    poll_task = None
    chat_task = None
    followup_task = None
    followups = None
    inbox = Inbox()
    cursor = discord.utils.time_snowflake(datetime.now(timezone.utc), high=True)
    seen = OrderedDict()

    async def process_message(message):
        if not allowed(message, owner_id):
            return
        if owner_channel is None or message.channel.id != owner_channel.id:
            return
        if message.id in seen:
            return
        seen[message.id] = None
        if len(seen) > 2048:
            seen.popitem(last=False)
        msg = message.content.strip()
        if not msg:
            print("Owner DM received without text; attachments are not supported.", flush=True)
            return
        if len(msg) > 4000:
            try:
                await owner_channel.send("Please send at most 4000 characters at once.")
            except discord.HTTPException:
                print("Owner DM length notice failed.", flush=True)
            return
        if handle_control_message(msg, followups):
            return
        print("Owner DM received.", flush=True)
        inbox.add(message.id, msg)

    async def poll_owner_dm():
        # Only the verified owner's one-to-one channel, only messages after
        # this process started. Gateway and REST share the same ID deduplication.
        nonlocal cursor
        print("Owner DM history fallback active (5-second checks).", flush=True)
        while not client.is_closed():
            try:
                async for message in owner_channel.history(
                        limit=50, after=discord.Object(id=cursor), oldest_first=True):
                    if allowed(message, owner_id) and message.id not in seen:
                        print("Owner DM recovered via history fallback.", flush=True)
                        await process_message(message)
                    cursor = max(cursor, message.id)
            except discord.HTTPException as exc:
                print("Owner DM history check failed: HTTP " + str(exc.status) + ".", flush=True)
                await asyncio.sleep(30)
            except Exception as exc:
                print("Owner DM history check failed: " + type(exc).__name__ + ".", flush=True)
                await asyncio.sleep(30)
            await asyncio.sleep(5)

    @client.event
    async def on_ready():
        nonlocal startup_initialized, owner_channel, poll_task, chat_task, followup_task, followups
        print("EVA Discord connected. Owner-only DMs. No web server.", flush=True)
        print("Discord bridge: interruptible chat + unified life engine + gateway/history fallback; discord.py " + discord.__version__, flush=True)
        if startup_initialized:
            return
        startup_initialized = True
        try:
            owner = await client.fetch_user(owner_id)
            if owner.bot:
                print("Startup skipped: configured owner is a bot.", flush=True)
                return
            owner_channel = await owner.create_dm()
            # Channel ID comes from Discord's authenticated create-DM response,
            # not from incoming message metadata.
            print("Verified owner DM channel ready.", flush=True)
            async with active:
                poll_task = asyncio.create_task(poll_owner_dm())
                followups = LifeEngine(eva, inbox, owner_channel, active)
                inbox.on_input = followups.on_input
                followup_task = asyncio.create_task(followups.run())
                chat_task = asyncio.create_task(run_inbox(eva, inbox, owner_channel, active, split_reply,
                                                          after_reply=followups.after_reply))
                followups.start()
            print("EVA Life Engine started; first activity is model-selected.", flush=True)
        except discord.Forbidden:
            print("Owner DM setup blocked. Open a DM with EVA and check Discord privacy settings.", flush=True)
        except Exception as exc:
            print("Owner DM setup failed: " + type(exc).__name__ + ".", flush=True)

    @client.event
    async def on_message(message):
        if message.author.bot:
            return
        if message.author.id != owner_id:
            return
        if owner_channel is None:
            print("Owner message received before DM channel setup; history fallback will check.", flush=True)
            return
        if message.channel.id != owner_channel.id or message.guild is not None:
            print("Owner message outside verified private DM ignored.", flush=True)
            return
        print("Owner DM gateway event received.", flush=True)
        await process_message(message)

    # Reuse the scheduler and database lifecycle, without binding an HTTP port.
    async with eva.lifespan(eva.app, managed_life=True):
        async with client:
            try:
                await client.start(token, reconnect=True)
            finally:
                tasks = [task for task in (poll_task, chat_task, followup_task) if task is not None]
                for task in tasks:
                    task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)


def main():
    try:
        token, owner = load_config()
    except ValueError as exc:
        print(str(exc))
        return 1
    try:
        asyncio.run(serve(token, owner))
    except KeyboardInterrupt:
        print("EVA Discord stopped.")
    except Exception as exc:
        print("Discord startup failed (" + type(exc).__name__ + "). Check token, connectivity and dependencies.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
