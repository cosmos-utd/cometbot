import asyncio
import logging
from typing import Optional

import discord
from discord import app_commands

from data import store, syllabus
from notis import reminders
from settings import config

log = logging.getLogger(__name__)
intents = discord.Intents.none()
intents.guilds = True
bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)


def chunks(text: str, max_len: int) -> list[str]:
    out: list[str] = []
    cur = ""

    def flush() -> None:
        nonlocal cur
        if cur.strip():
            out.append(cur)
        cur = ""

    for line in text.split("\n"):
        while len(line) > max_len:
            flush()
            out.append(line[:max_len])
            line = line[max_len:]
        needed = len(line) if not cur else len(cur) + 1 + len(line)
        if needed > max_len:
            flush()
        if cur:
            cur += "\n"
        cur += line
    flush()
    return out


async def reply(interaction: discord.Interaction, text: str) -> None:
    for chunk in chunks(text, config.MAX_MESSAGE):
        try:
            await interaction.followup.send(chunk, ephemeral=True)
        except Exception as e:
            log.warning("Failed to send ephemeral reply in guild %s: %s", interaction.guild_id, e)
            return


async def interaction_check(interaction: discord.Interaction) -> bool:
    await interaction.response.defer(ephemeral=True)
    if interaction.guild is None:
        await reply(interaction, "CometBot only works inside a server.")
        return False
    if interaction.user.id != config.OWNER_ID:
        log.warning("Refused /%s from user %s in guild %s: not the bot owner",
                    interaction.command.name if interaction.command else "?",
                    interaction.user.id, interaction.guild_id)
        await reply(interaction, "❌ This bot is private.")
        return False
    return True


tree.interaction_check = interaction_check


@tree.error
async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    cause = getattr(error, "original", error)
    log.warning("Slash command /%s failed in guild %s: %s",
                interaction.command.name if interaction.command else "?", interaction.guild_id, cause)
    await reply(interaction, f"❌ {cause}")


def line(d: dict) -> str:
    due = d["due_date"]
    return f"`#{d['id']}` {d['title']} ({d['deadline_type']}) — {due:%a, %b} {due.day} {due.year}\n"


def summary(deadlines: list[dict]) -> str:
    if not deadlines:
        return "✅ Saved syllabus. No new deadlines detected (check the text, or add them with `/adddeadline`)."
    return "✅ Saved syllabus — extracted **" + str(len(deadlines)) + "** deadlines:\n" + "".join(line(d) for d in deadlines)


HELP = f"""**CometBot commands** (private to the bot owner)
`/deadlines` — list upcoming deadlines
`/help` — show this message
`/setsyllabus` — attach a PDF/.txt (or paste text) and extract deadlines
`/scan` — re-extract deadlines from the stored syllabus (keeps ones you added or edited)
`/adddeadline` — add a deadline by hand
`/editdeadline` — change a deadline's title, type, or date
`/deletedeadline` — remove a deadline
`/setchannel` — where reminders are posted
`/remind` — send due reminders now (`force:true` to resend)

Types: {", ".join(store.TYPES)}"""


@tree.command(name="help", description="Show CometBot commands")
@app_commands.default_permissions()
async def help_command(interaction: discord.Interaction) -> None:
    await reply(interaction, HELP)


@tree.command(name="deadlines", description="List upcoming deadlines")
@app_commands.default_permissions()
async def deadlines(interaction: discord.Interaction) -> None:
    items = store.list_upcoming(str(interaction.guild_id), config.today())
    if not items:
        await reply(interaction, "📭 No upcoming deadlines. A moderator can load them with `/setsyllabus`.")
        return
    await reply(interaction, "**Upcoming deadlines:**\n" + "".join(line(d) for d in items))


@tree.command(name="setsyllabus", description="Load a syllabus and extract deadlines")
@app_commands.default_permissions()
@app_commands.describe(file="Syllabus PDF or .txt", text="Pasted syllabus text")
async def setsyllabus(interaction: discord.Interaction, file: Optional[discord.Attachment] = None,
                      text: Optional[str] = None) -> None:
    guild_id = str(interaction.guild_id)
    if file is not None:
        if file.size > config.MAX_FILE_BYTES:
            await reply(interaction, "❌ That file is larger than 10 MB.")
            return
        await reply(interaction, f"📥 Reading `{file.filename}` and extracting deadlines...")
        data = await file.read()
        await reply(interaction, summary(await syllabus.set_syllabus_from_file(
            guild_id, file.filename, file.content_type, data)))
        return
    text = (text or "").strip()
    if not text:
        await reply(interaction, "❌ Attach your syllabus (PDF or .txt) or paste the text in the `text` option.")
        return
    await reply(interaction, "📥 Saving syllabus and extracting deadlines...")
    await reply(interaction, summary(await syllabus.set_syllabus(guild_id, text)))


@tree.command(name="scan", description="Re-extract deadlines from the stored syllabus")
@app_commands.default_permissions()
async def scan(interaction: discord.Interaction) -> None:
    await reply(interaction, "🔍 Re-scanning the stored syllabus...")
    await reply(interaction, summary(await syllabus.rescan(str(interaction.guild_id))))


@tree.command(name="adddeadline", description="Add a deadline by hand")
@app_commands.default_permissions()
@app_commands.describe(title="Deadline title", date="Due date, YYYY-MM-DD", type="assignment, exam, quiz, project...")
async def adddeadline(interaction: discord.Interaction, title: str, date: str,
                      type: Optional[str] = None) -> None:
    due = store.parse_date(date)
    if not title.strip() or due is None:
        await reply(interaction, "❌ Invalid title or date. Use `YYYY-MM-DD`.")
        return
    d = store.create(str(interaction.guild_id), title, type, due)
    await reply(interaction, "✅ Added " + line(d))


@tree.command(name="editdeadline", description="Change a deadline")
@app_commands.default_permissions()
@app_commands.describe(id="Deadline id", field="title, type, or date", value="New value")
async def editdeadline(interaction: discord.Interaction, id: int, field: str, value: str) -> None:
    value = value.strip()
    if not value:
        await reply(interaction, "❌ Invalid id or missing new value.")
        return
    field = field.strip().lower()
    if field == "title":
        updated = store.update(str(interaction.guild_id), id, title=value)
    elif field == "type":
        updated = store.update(str(interaction.guild_id), id, kind=value)
    elif field == "date":
        due = store.parse_date(value)
        if due is None:
            await reply(interaction, "❌ Invalid date. Use `YYYY-MM-DD`.")
            return
        updated = store.update(str(interaction.guild_id), id, due_date=due)
    else:
        await reply(interaction, "❌ Field must be `title`, `type`, or `date`.")
        return
    await reply(interaction, "✅ Updated " + line(updated))


@tree.command(name="deletedeadline", description="Remove a deadline")
@app_commands.default_permissions()
@app_commands.describe(id="Deadline id")
async def deletedeadline(interaction: discord.Interaction, id: int) -> None:
    store.delete(str(interaction.guild_id), id)
    await reply(interaction, f"🗑️ Deleted deadline `#{id}`.")


@tree.command(name="setchannel", description="Where reminders are posted")
@app_commands.default_permissions()
@app_commands.describe(channel="Reminder channel")
async def setchannel(interaction: discord.Interaction, channel: discord.abc.GuildChannel) -> None:
    if interaction.guild_id is None or channel.guild.id != interaction.guild_id:
        await reply(interaction, "❌ That channel is in a different server.")
        return
    if not isinstance(channel, discord.TextChannel):
        await reply(interaction, "❌ Reminders can only be posted to a text channel.")
        return
    store.set_channel(str(interaction.guild_id), str(channel.id))
    await reply(interaction, f"✅ Reminders will post to {channel.mention}")


@tree.command(name="remind", description="Send due reminders now")
@app_commands.default_permissions()
@app_commands.describe(force="Resend even if already sent")
async def remind(interaction: discord.Interaction, force: bool = False) -> None:
    result = await reminders.send_digest(bot, str(interaction.guild_id), force)
    if result.failed:
        plural = "" if result.found == 1 else "s"
        await reply(interaction, f"⚠️ Found {result.found} deadline{plural} to remind you about, "
                                 f"but could not post: {result.reason}.")
        return
    if result.posted > 0:
        plural = "" if result.posted == 1 else "s"
        await reply(interaction, f"✅ Posted one reminder list with {result.posted} deadline{plural}.")
        return
    if force:
        await reply(interaction, "📭 Nothing is due in the reminder window (today through 3 days out).")
        return
    await reply(interaction, "📭 Nothing to send — either nothing is due within 3 days, or those reminders "
                             "already went out. Run `/remind force:true` to post them again, and check "
                             "`/setchannel` if you expected a channel.")


async def sync_guild(guild: discord.Guild) -> None:
    tree.copy_global_to(guild=guild)
    try:
        synced = await tree.sync(guild=guild)
        log.info("Registered %d slash commands in guild %s", len(synced), guild.id)
    except Exception as e:
        log.warning("Could not register slash commands in guild %s (is the bot installed with the "
                    "applications.commands scope?): %s", guild.id, e)


async def setup_hook() -> None:
    asyncio.create_task(reminders.run_loop(bot))
    async for guild in bot.fetch_guilds(limit=None):
        await sync_guild(guild)


bot.setup_hook = setup_hook


@bot.event
async def on_guild_join(guild: discord.Guild) -> None:
    await sync_guild(guild)


@bot.event
async def on_ready() -> None:
    log.info("Logged in as %s", bot.user)
    await bot.change_presence(activity=discord.Game("UT Dallas deadlines"))


if __name__ == "__main__":
    if not config.TOKEN:
        raise SystemExit("DISCORD_TOKEN is required")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot.run(config.TOKEN)
