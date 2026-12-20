import sqlite3
from datetime import date, timedelta

from settings import config

TYPES = ("assignment", "quiz", "test", "exam", "final", "other")

conn = sqlite3.connect(config.DB_PATH)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA journal_mode=WAL")
with conn:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS deadlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            title TEXT NOT NULL,
            deadline_type TEXT NOT NULL,
            due_date TEXT NOT NULL,
            notified_3day INTEGER NOT NULL DEFAULT 0,
            notified_today INTEGER NOT NULL DEFAULT 0,
            manual INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_deadlines_guild_date ON deadlines (guild_id, due_date);
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id TEXT PRIMARY KEY,
            reminder_channel_id TEXT
        );
        CREATE TABLE IF NOT EXISTS syllabi (
            guild_id TEXT PRIMARY KEY,
            content TEXT NOT NULL
        );
    """)


def require_type(raw: str | None) -> str:
    if not raw or not raw.strip():
        return TYPES[0]
    kind = raw.strip().lower()
    if kind not in TYPES:
        raise ValueError("type must be one of: " + ", ".join(TYPES))
    return kind


def normalize_type(raw: str | None) -> str:
    kind = (raw or "").strip().lower()
    return kind if kind in TYPES else "other"


def parse_date(raw: str | None) -> date | None:
    try:
        text = (raw or "").strip()
        return date.fromisoformat(text) if len(text) == 10 and text[4] == text[7] == "-" else None
    except ValueError:
        return None


def _deadline(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["due_date"] = date.fromisoformat(d["due_date"])
    for key in ("notified_3day", "notified_today", "manual"):
        d[key] = bool(d[key])
    return d


def _fetch(sql: str, params: tuple = ()) -> list[dict]:
    return [_deadline(row) for row in conn.execute(sql, params)]


def _get(guild_id: str, deadline_id: int) -> dict:
    rows = _fetch("SELECT * FROM deadlines WHERE id = ? AND guild_id = ?", (deadline_id, guild_id))
    if not rows:
        raise LookupError("Deadline not found")
    return rows[0]


def list_upcoming(guild_id: str, today: date) -> list[dict]:
    return _fetch("SELECT * FROM deadlines WHERE guild_id = ? AND due_date >= ? ORDER BY due_date",
                  (guild_id, today.isoformat()))


def create(guild_id: str, title: str, kind: str | None, due_date: date) -> dict:
    if not title or not title.strip():
        raise ValueError("title is required")
    if due_date is None:
        raise ValueError("dueDate is required")
    with conn:
        cur = conn.execute(
            "INSERT INTO deadlines (guild_id, title, deadline_type, due_date, manual) VALUES (?, ?, ?, ?, 1)",
            (guild_id, title.strip(), require_type(kind), due_date.isoformat()))
    return _get(guild_id, cur.lastrowid)


def update(guild_id: str, deadline_id: int, *, title: str | None = None,
           kind: str | None = None, due_date: date | None = None) -> dict:
    d = _get(guild_id, deadline_id)
    changed = False
    if title and title.strip():
        d["title"] = title.strip()
        changed = True
    if kind and kind.strip():
        d["deadline_type"] = require_type(kind)
        changed = True
    if due_date is not None:
        d["due_date"] = due_date
        changed = True
    if not changed:
        raise ValueError("Nothing to update")
    with conn:
        conn.execute(
            "UPDATE deadlines SET title = ?, deadline_type = ?, due_date = ?, manual = 1, "
            "notified_3day = 0, notified_today = 0 WHERE id = ? AND guild_id = ?",
            (d["title"], d["deadline_type"], d["due_date"].isoformat(), deadline_id, guild_id))
    return _get(guild_id, deadline_id)


def delete(guild_id: str, deadline_id: int) -> None:
    _get(guild_id, deadline_id)
    with conn:
        conn.execute("DELETE FROM deadlines WHERE id = ? AND guild_id = ?", (deadline_id, guild_id))


def set_channel(guild_id: str, channel_id: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO guild_settings (guild_id, reminder_channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET reminder_channel_id = excluded.reminder_channel_id",
            (guild_id, channel_id))


def reminder_channel_id(guild_id: str) -> str | None:
    row = conn.execute("SELECT reminder_channel_id FROM guild_settings WHERE guild_id = ?", (guild_id,)).fetchone()
    return row["reminder_channel_id"] if row else None


def guilds_needing_reminders(today: date, before_days: int) -> list[str]:
    ids: dict[str, None] = {}
    queries = (
        ("SELECT guild_id FROM deadlines WHERE due_date = ? AND notified_today = 0", (today.isoformat(),)),
        ("SELECT guild_id FROM deadlines WHERE due_date BETWEEN ? AND ? AND notified_3day = 0",
         ((today + timedelta(days=1)).isoformat(), (today + timedelta(days=before_days)).isoformat())),
    )
    for sql, params in queries:
        for row in conn.execute(sql, params):
            ids[row["guild_id"]] = None
    return list(ids)


def mark_notified(batch: list[dict], today: date) -> None:
    with conn:
        for d in batch:
            if d["due_date"] == today:
                conn.execute("UPDATE deadlines SET notified_today = 1, notified_3day = 1 WHERE id = ?", (d["id"],))
            else:
                conn.execute("UPDATE deadlines SET notified_3day = 1 WHERE id = ?", (d["id"],))


def _key(title: str, due: date) -> str:
    return title.strip().lower() + "|" + due.isoformat()


def _replace_ai(guild_id: str, items: list[dict]) -> list[dict]:
    old = _fetch("SELECT * FROM deadlines WHERE guild_id = ? AND manual = 0", (guild_id,))
    previous = {}
    for d in old:
        previous.setdefault(_key(d["title"], d["due_date"]), d)
    manual_titles = {
        row["title"].strip().lower()
        for row in conn.execute("SELECT title FROM deadlines WHERE guild_id = ? AND manual = 1", (guild_id,))
    }
    kept = {}
    for item in items:
        title = (item.get("title") or "").strip()
        due = parse_date(item.get("date"))
        if not title or due is None:
            continue
        key = _key(title, due)
        if key in kept or title.lower() in manual_titles:
            continue
        kind = normalize_type(item.get("type"))
        if key in previous:
            conn.execute("UPDATE deadlines SET deadline_type = ? WHERE id = ?", (kind, previous[key]["id"]))
            kept[key] = previous[key]["id"]
        else:
            cur = conn.execute(
                "INSERT INTO deadlines (guild_id, title, deadline_type, due_date) VALUES (?, ?, ?, ?)",
                (guild_id, title[:255], kind, due.isoformat()))
            kept[key] = cur.lastrowid
    kept_ids = set(kept.values())
    for d in old:
        if d["id"] not in kept_ids:
            conn.execute("DELETE FROM deadlines WHERE id = ?", (d["id"],))
    result = [_get(guild_id, i) for i in kept.values()]
    result.sort(key=lambda d: (d["due_date"], d["title"]))
    return result


def save_syllabus_and_replace(guild_id: str, content: str, items: list[dict]) -> list[dict]:
    with conn:
        conn.execute(
            "INSERT INTO syllabi (guild_id, content) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET content = excluded.content", (guild_id, content))
        return _replace_ai(guild_id, items)


def replace_ai_deadlines(guild_id: str, items: list[dict]) -> list[dict]:
    with conn:
        return _replace_ai(guild_id, items)


def get_syllabus(guild_id: str) -> str:
    row = conn.execute("SELECT content FROM syllabi WHERE guild_id = ?", (guild_id,)).fetchone()
    if row is None:
        raise LookupError("No syllabus stored for this guild")
    return row["content"]
