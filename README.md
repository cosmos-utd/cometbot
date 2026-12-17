# CometBot

A Discord bot for UT Dallas courses. Upload a syllabus and Amazon Nova Lite on Bedrock extracts every dated
assignment, quiz, test, exam, and final. The bot then posts reminders before each one is due.

## How it works

Everything runs in one Python process in this repository:

- **Discord:** `discord.py` gateway connection and slash commands.
- **AI:** `boto3` calls Bedrock Converse directly (no separate AI service).
- **Files:** `pdfplumber` reads PDF syllabi; `.txt`/`.md` uploads and pasted text are read as UTF-8.
- **Storage:** one local SQLite database (`cometbot.db`) in WAL mode.

The bot only makes outbound connections to Discord and Bedrock. It opens no ports and runs no web server.

Reminders go to the channel set with `/setchannel` (or the server's system channel if none is set). Each
deadline gets an advance reminder once it is within 3 days and another on its due date. If the bot was offline,
a missed reminder goes out on the next run. Reminders are the only public messages; all command responses are
ephemeral. Public reminder messages never mention anyone.

Deadlines added or edited by hand are marked as manual and are never overwritten by `/scan` or a new
`/setsyllabus`.

## Discord commands

The bot is single-owner: every command is refused unless it comes from `DISCORD_OWNER_ID`, and an unset owner
id fails closed. Commands are hidden from `@everyone` in the Discord client and enforced again at runtime.

| Command | Options | What it does |
|---|---|---|
| `/deadlines` | | List upcoming deadlines |
| `/help` | | Show commands |
| `/setsyllabus` | `file` or `text` | Store the syllabus and extract deadlines |
| `/scan` | | Re-extract deadlines from the stored syllabus |
| `/adddeadline` | `title`, `date`, optional `type` | Add a deadline by hand |
| `/editdeadline` | `id`, `field`, `value` | Edit a deadline's `title`, `type`, or `date` |
| `/deletedeadline` | `id` | Delete a deadline |
| `/setchannel` | `channel` | Choose where reminders are posted |
| `/remind` | optional `force` | Send due reminders now; `force:true` re-sends |

Types are `assignment`, `quiz`, `test`, `exam`, `final`, `other`.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `DISCORD_TOKEN` | required | Bot token; startup stops if unset |
| `DISCORD_OWNER_ID` | empty | Discord user id allowed to run commands; empty denies everyone |
| `REMINDER_TZ` | `America/Chicago` | Timezone used for "today" |
| `COMETBOT_DB` | `cometbot.db` | SQLite database path |
| `AWS_REGION` | `us-east-2` | Bedrock region |
| `BEDROCK_MODEL_ID` | `amazon.nova-lite-v1:0` | Any Bedrock Converse-capable model |
| `MAX_SYLLABUS_CHARS` | `20000` | Cost guard for syllabus size |

AWS credentials come from the EC2 instance role in production, or the usual AWS environment variables
locally. Syllabus uploads are capped at 10 MB.

## Development

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DISCORD_TOKEN=...
export DISCORD_OWNER_ID=...
python bot.py
```

Deployment and data migration: see [DEPLOY.md](DEPLOY.md).
