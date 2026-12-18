import os

import pymysql

from app import store

source = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ.get("DB_PORT", "3306")),
    user=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    database=os.environ.get("DB_NAME", "cometbot"),
    cursorclass=pymysql.cursors.DictCursor,
    ssl_ca=os.environ.get("DB_SSL_CA") or None,
    ssl_disabled=False,
)

with source.cursor() as cur, store.conn:
    cur.execute("SELECT id, guild_id, title, deadline_type, due_date, notified_3day, notified_today, manual FROM deadlines")
    store.conn.executemany(
        "INSERT OR REPLACE INTO deadlines (id, guild_id, title, deadline_type, due_date, notified_3day, notified_today, manual) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(r["id"], r["guild_id"], r["title"], r["deadline_type"], str(r["due_date"]),
          int(r["notified_3day"]), int(r["notified_today"]), int(r["manual"])) for r in cur.fetchall()],
    )
    cur.execute("SELECT guild_id, reminder_channel_id FROM guild_settings")
    store.conn.executemany("INSERT OR REPLACE INTO guild_settings (guild_id, reminder_channel_id) VALUES (?, ?)",
                           [(r["guild_id"], r["reminder_channel_id"]) for r in cur.fetchall()])
    cur.execute("SELECT guild_id, content FROM syllabi")
    store.conn.executemany("INSERT OR REPLACE INTO syllabi (guild_id, content) VALUES (?, ?)",
                           [(r["guild_id"], r["content"]) for r in cur.fetchall()])

source.close()
