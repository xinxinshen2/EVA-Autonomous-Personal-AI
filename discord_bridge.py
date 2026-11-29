"""Optional owner-only Discord DM frontend; does not start a web server."""
import asyncio
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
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
    return (message.guild is None and not message.author.bot
            and message.author.id == owner_id
            and getattr(message.channel, "recipient", None) is not None)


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


async def serve(token, owner_id):
    import discord
    import eva
    from fastapi import HTTPException

    intents = discord.Intents.none()
    intents.dm_messages = True
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none(),
                            max_messages=None)
    active = asyncio.Lock()
    greeting_attempted = False

    @client.event
    async def on_ready():
        nonlocal greeting_attempted
        print("EVA Discord connected. Owner-only DMs. No web server.", flush=True)
        # Once per process, not on each Gateway reconnect. Set before awaiting
        # to avoid duplicate DMs if another ready event arrives.
        if greeting_attempted:
            return
        greeting_attempted = True
        try:
            owner = await client.fetch_user(owner_id)
            if owner.bot:
                print("Startup greeting skipped: configured owner is a bot.", flush=True)
                return
            await owner.send("主人，EVA上线啦！今天也可以随时来找我聊天哦～ 💙")
            print("EVA startup greeting sent to configured owner.", flush=True)
        except discord.Forbidden:
            print("Startup greeting blocked. Open a DM with EVA and check Discord privacy settings.", flush=True)
        except Exception:
            print("Startup greeting could not be sent. Check owner ID and Discord connectivity.", flush=True)

    @client.event
    async def on_message(message):
        if not isinstance(message.channel, discord.DMChannel) or not allowed(message, owner_id):
            return
        msg = message.content.strip()
        if not msg:
            return
        if len(msg) > 4000:
            await message.channel.send("Please send at most 4000 characters at once.")
            return
        if active.locked():
            await message.channel.send("EVA is still processing your previous message.")
            return
        async with active:
            try:
                async with message.channel.typing():
                    # Use exactly the same conversation and memory path as the web UI.
                    # A busy scheduler is retried without duplicating accepted messages.
                    for attempt in range(15):
                        try:
                            result = await asyncio.to_thread(eva.chat, {"message": msg})
                            break
                        except HTTPException as exc:
                            if exc.status_code != 409 or attempt == 14:
                                raise
                            await asyncio.sleep(2)
                for part in split_reply(result["answer"]):
                    await message.channel.send(part)
            except HTTPException as exc:
                await message.channel.send("EVA is busy or the local model is unavailable. Please try again.")
            except Exception:
                # Never print chat content, credentials, request bodies or exception URLs.
                print("Discord message processing failed.", flush=True)

    # Reuse the scheduler and database lifecycle, without binding an HTTP port.
    async with eva.lifespan(eva.app):
        async with client:
            await client.start(token, reconnect=True)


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
