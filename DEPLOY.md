# CometBot deployment (AWS)

Target: **1 EC2 instance** running one Python process (`bot.py`), with **SQLite on local disk** and
Bedrock for extraction. No RDS, no web ports, no Docker.

## 0. Discord

- Commands are slash commands, so the app needs the `applications.commands` scope as well as `bot`.
  Invite with scopes `bot%20applications.commands` and permissions Send Messages + View Channels.
- The bot requests only the `guilds` gateway intent (no Message Content intent). Command responses are
  ephemeral; reminders are the only messages posted in a channel.
- Commands are registered per guild on startup and whenever the bot joins a guild.

## 1. Bedrock

- In the Bedrock console for `us-east-2`, confirm **Amazon Nova Lite** (`amazon.nova-lite-v1:0`) model access.
- The model is called through the **Converse API**, so `BEDROCK_MODEL_ID` can point at any Converse-capable
  model without code changes.
- Syllabi over `MAX_SYLLABUS_CHARS` (default 20,000) are rejected as a cost guard.

## 2. EC2

- Launch Ubuntu 24.04 (Python 3.12 is included). Attach an **IAM instance role** allowed to call
  `bedrock:InvokeModel` for the model.
- Security group: allow **22** (SSH) from your IP only. Do not open 8000 or 8080; the bot opens no ports.
- Keep the SQLite database and its `-wal`/`-shm` files on persistent disk (instance store or EBS).

## 3. Install

```bash
git clone https://github.com/cosmos-utd/cometbot.git /opt/cometbot
cd /opt/cometbot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Create `/etc/cometbot.env` with secrets and settings (keep it root-readable only):

```ini
DISCORD_TOKEN=<bot-token>
DISCORD_OWNER_ID=<your-discord-user-id>
REMINDER_TZ=America/Chicago
COMETBOT_DB=/opt/cometbot/cometbot.db
AWS_REGION=us-east-2
BEDROCK_MODEL_ID=amazon.nova-lite-v1:0
MAX_SYLLABUS_CHARS=20000
```

```bash
sudo chmod 600 /etc/cometbot.env
```

Create `/etc/systemd/system/cometbot.service`:

```ini
[Unit]
Description=CometBot
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/cometbot
EnvironmentFile=/etc/cometbot.env
ExecStart=/opt/cometbot/.venv/bin/python bot.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now cometbot
```

## 4. Migrate data from the old MySQL/RDS deployment

Do this only after testing the new bot with a second token in a test server, and with the old bot stopped.

```bash
sudo systemctl stop cometbot-server cometbot-ai
cd /opt/cometbot
.venv/bin/pip install pymysql
export DB_HOST=<old-rds-endpoint> DB_PORT=3306 DB_NAME=cometbot DB_USER=cometbot DB_PASSWORD=<db-password>
# Optional: export DB_SSL_CA=/path/to/rds-ca-bundle.pem
.venv/bin/python migrate.py
```

`migrate.py` copies deadlines (preserving ids, manual flags, and reminder flags), guild settings, and stored
syllabi into the SQLite file at `COMETBOT_DB`. Keep the old MySQL database untouched until the new bot has run
successfully through a reminder cycle.

## 5. Verify

```bash
sudo journalctl -u cometbot -f
```

In Discord, run `/help`. Only the owner id receives a response; other users get the private-bot rejection.
Then run `/setsyllabus` with a real course PDF and confirm the extracted deadlines look correct. `/deadlines`
should list them, and `/setchannel` should select the reminder channel.

## 6. Backups

SQLite runs in WAL mode. Back up the database daily with SQLite's online backup while the bot is running:

```bash
mkdir -p /opt/cometbot/backups
sqlite3 /opt/cometbot/cometbot.db \
  ".backup '/opt/cometbot/backups/cometbot-$(date +\%F).db'"
```

## Updating

```bash
cd /opt/cometbot && git pull
/opt/cometbot/.venv/bin/pip install -r /opt/cometbot/requirements.txt
sudo systemctl restart cometbot
```

## Local development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DISCORD_TOKEN=... DISCORD_OWNER_ID=...
python bot.py
```

For local Bedrock access, set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and optionally
`AWS_SESSION_TOKEN`, or use an AWS profile with credentials.
