import os
from datetime import datetime
from zoneinfo import ZoneInfo

TOKEN = os.environ.get("DISCORD_TOKEN", "")
OWNER_ID = int(os.environ.get("DISCORD_OWNER_ID") or 0)
TZ = ZoneInfo(os.environ.get("REMINDER_TZ", "America/Chicago"))
DB_PATH = os.environ.get("COMETBOT_DB", "cometbot.db")
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
REGION = os.environ.get("AWS_REGION", "us-east-2")
MAX_MESSAGE = 2000
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_SYLLABUS_CHARS = int(os.environ.get("MAX_SYLLABUS_CHARS", "20000"))
BEFORE_DAYS = 3


def today():
    return datetime.now(TZ).date()
