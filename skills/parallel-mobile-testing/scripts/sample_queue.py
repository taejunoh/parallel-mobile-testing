"""Disposable JSON-lines adapter for virtual time tests. Run in a private case directory."""

import json
import os
from pathlib import Path
import sqlite3
import sys


def handle(db, request):
    op, now = request["op"], request["now"]
    with db:
        if op == "enqueue":
            db.execute("INSERT INTO pending VALUES (:id, :value, :now)", request)
        elif op == "poll":
            item = db.execute(
                "SELECT id, value FROM pending WHERE due <= ? ORDER BY due, rowid LIMIT 1",
                (now,),
            ).fetchone()
            if item is None:
                return {"item": None}
            db.execute("UPDATE pending SET due = ? WHERE id = ?", (now + 5, item["id"]))
            return {"item": dict(item)}
        elif op == "deliver":
            db.execute(
                "INSERT INTO saved VALUES (:id, :value) ON CONFLICT(id) DO NOTHING",
                request,
            )
            return {"ack": request["id"]}
        elif op == "ack":
            db.execute("DELETE FROM pending WHERE id = :id", request)
        elif op == "inspect":
            return {
                table: [
                    dict(row)
                    for row in db.execute(
                        f"SELECT id, value FROM {table} ORDER BY rowid"
                    )
                ]
                for table in ("pending", "saved")
            }
        else:
            raise ValueError("Unknown queue operation")
    return {}


def main():
    os.umask(0o077)
    path = Path("queue.sqlite")
    if path.is_symlink():
        raise ValueError("Expected a private queue file")
    db = sqlite3.connect(path)
    try:
        db.row_factory = sqlite3.Row
        db.executescript("""
            PRAGMA temp_store = MEMORY;
            CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, value INTEGER, due INTEGER);
            CREATE TABLE IF NOT EXISTS saved (id TEXT PRIMARY KEY, value INTEGER);
        """)
        for line in sys.stdin:
            print(json.dumps(handle(db, json.loads(line))), flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
