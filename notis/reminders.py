import asyncio
import logging
from dataclasses import dataclass
from datetime import date

import discord

from data import store
from settings import config

log = logging.getLogger(__name__)
MAX_BODY = 1900
INDENT = "\u3164\u3164"


@dataclass(frozen=True)
class DigestResult:
    found: int = 0
    posted: int = 0
    failed: bool = False
    reason: str | None = None


def _short_date(d: date) -> str:
    return f"{d:%a, %b} {d.day}"


def _relative(due: date, today: date) -> str:
    days = (due - today).days
    if days <= 0:
        return " · today"
    if days == 1:
        return " · tomorrow"
    return f" · in {days} days"


def digest(batch: list[dict], today: date) -> str:
    sb = "**Reminder**\n"
    current: date | None = None
    included = 0
    for d in batch:
        due = d["due_date"]
        line = ""
        if due != current:
            if current is not None:
                line += "\n"
            line += f"\n**{_short_date(due)}{_relative(due, today)}**\n"
        else:
            line += "\n"
        line += f"{INDENT}- {d['title']}"
        if len(sb) + len(line) > MAX_BODY:
            break
        sb += line
        current = due
        included += 1
    remaining = len(batch) - included
    if remaining:
        sb += f"\n{INDENT}- …and {remaining} more"
    return sb


async def _send_text(bot: discord.Client, guild_id: str, text: str) -> str | None:
    try:
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            return "the bot is not a member of this server"
        channel_id = store.reminder_channel_id(guild_id)
        if channel_id is None and guild.system_channel is not None:
            channel_id = str(guild.system_channel.id)
        if channel_id is None:
            return "no reminder channel is set — run /setchannel"
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            return "the configured reminder channel no longer exists — run /setchannel"
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages):
            return f"the bot cannot post in {channel.mention} — give it Send Messages there"
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        return None
    except Exception as e:
        log.warning("Failed to send reminders in guild %s: %s", guild_id, e)
        return f"Discord rejected the message: {e}"


async def send_digest(bot: discord.Client, guild_id: str, force: bool = False) -> DigestResult:
    if not bot.is_ready():
        return DigestResult(failed=True, reason="the bot is not connected to Discord")
    today = config.today()
    batch = []
    for d in store.list_upcoming(guild_id, today):
        days = (d["due_date"] - today).days
        if days > config.BEFORE_DAYS:
            break
        if not force and ((days == 0 and d["notified_today"]) or (days != 0 and d["notified_3day"])):
            continue
        batch.append(d)
    if not batch:
        return DigestResult()
    problem = await _send_text(bot, guild_id, digest(batch, today))
    if problem is not None:
        return DigestResult(found=len(batch), failed=True, reason=problem)
    store.mark_notified(batch, today)
    return DigestResult(found=len(batch), posted=len(batch))


async def check_deadlines(bot: discord.Client) -> None:
    if not bot.is_ready():
        return
    today = config.today()
    for guild_id in store.guilds_needing_reminders(today, config.BEFORE_DAYS):
        await send_digest(bot, guild_id, False)


async def run_loop(bot: discord.Client) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            await check_deadlines(bot)
        except Exception:
            log.exception("Reminder check failed")
        await asyncio.sleep(1800)
