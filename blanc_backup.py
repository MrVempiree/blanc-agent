#!/usr/bin/env python3
"""Blanc backup - yaadein, goals aur reminders ek JSON file me save/restore karo.

Usage (parent wiring):
    import blanc_backup
    counts = blanc_backup.export_backup(DEFAULT_DB, "blanc-backup.json")
    counts = blanc_backup.import_backup(DEFAULT_DB, "blanc-backup.json")

Ya seedha terminal se:
    python blanc_backup.py export blanc-backup.json
    python blanc_backup.py import blanc-backup.json

Restore ka tareeka: MERGE hota hai, purana data mita nahi.
- Har row ko nayi id milti hai, isliye purani id se takraav nahi hota.
- goal_progress apne goal se judi rehti hai (purani goal id -> nayi goal id
  ka map bana kar joda jata hai).
- Ek hi backup do baar import karoge to data do baar aa jayega (duplicate).
  Galti se do baar mat chalana bro.
- Conversations backup me nahi jati, sirf memories/goals/goal_progress/
  reminders jate hain (yahi asli kaam ka data hai).

Note: backup file me tumhari yaadein saaf text me hoti hain - use private
rakho, kisi ko bhejo mat, public jagah upload mat karo.
"""
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# blanc.py ke MemoryStore wala hi schema. Table missing ho to bhi chalega.
TABLES = {
    "memories": ["id", "ts", "category", "text"],
    "goals": ["id", "ts", "title", "status", "note"],
    "goal_progress": ["id", "ts", "goal_id", "note", "count"],
    "reminders": ["id", "ts", "text", "due", "done"],
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories(
    id INTEGER PRIMARY KEY, ts TEXT, category TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS goals(
    id INTEGER PRIMARY KEY, ts TEXT, title TEXT, status TEXT DEFAULT 'active', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY, ts TEXT, text TEXT, due TEXT DEFAULT '', done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS goal_progress(
    id INTEGER PRIMARY KEY, ts TEXT, goal_id INTEGER, note TEXT, count INTEGER DEFAULT 0);
"""

_DEFAULTS = {"ts": "", "category": "general", "text": "", "title": "",
             "status": "active", "note": "", "due": "", "done": 0, "count": 0}


def _existing_tables(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    return {r[0] for r in rows}


def export_backup(db_path, out_path):
    """DB se JSON backup banao. Return: {table: kitni rows gayi} counts dict."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Bro, database file nahi mili: {db_path} - "
            "pehle Blanc ek baar chalao, db khud ban jayegi.")
    conn = sqlite3.connect(str(db_path))
    try:
        present = _existing_tables(conn)
        tables = {}
        counts = {}
        for table, columns in TABLES.items():
            if table not in present:
                tables[table] = []  # table hi nahi hai, khaali maan lo
                counts[table] = 0
                continue
            rows = conn.execute(
                f"SELECT {','.join(columns)} FROM {table} ORDER BY id"
            ).fetchall()
            tables[table] = [dict(zip(columns, row)) for row in rows]
            counts[table] = len(rows)
    finally:
        conn.close()

    payload = {
        "app": "blanc",
        "kind": "blanc-backup",
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "tables": tables,
    }
    out_path = Path(out_path)
    if out_path.parent and str(out_path.parent) not in ("", "."):
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return counts


def _insert_row(conn, table, row, extra=None):
    """Row ko nayi id ke saath daalo, nayi id wapas do."""
    columns = [c for c in TABLES[table] if c != "id"]
    values = []
    for col in columns:
        if extra and col in extra:
            values.append(extra[col])
        else:
            values.append(row.get(col, _DEFAULTS.get(col, "")))
    cur = conn.execute(
        f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' * len(columns))})",
        values,
    )
    return cur.lastrowid


def import_backup(db_path, in_path):
    """JSON backup ko DB me merge karo (purana data nahi mitega).

    Return: {table: kitni rows aayi} counts dict.
    goal_progress sirf tab aati hai jab uska goal backup me ho.
    """
    in_path = Path(in_path)
    if not in_path.is_file():
        raise FileNotFoundError(f"Bro, backup file nahi mili: {in_path}")
    try:
        payload = json.loads(in_path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError(
            "Bro, ye backup file sahi JSON nahi hai - file kharab ho sakti hai, "
            "doosri copy try karo.")
    tables = payload.get("tables") if isinstance(payload, dict) else None
    if not isinstance(tables, dict):
        raise ValueError(
            "Bro, ye Blanc ki backup file nahi lagti (tables wala hissa missing hai).")

    db_path = Path(db_path)
    if db_path.parent and str(db_path.parent) not in ("", "."):
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    counts = {table: 0 for table in TABLES}
    try:
        conn.executescript(_SCHEMA)
        with conn:  # ek hi transaction - beech me fail ho to kuch aadha nahi ghusega
            for row in tables.get("memories") or []:
                if isinstance(row, dict):
                    _insert_row(conn, "memories", row)
                    counts["memories"] += 1

            goal_id_map = {}
            for row in tables.get("goals") or []:
                if isinstance(row, dict):
                    new_id = _insert_row(conn, "goals", row)
                    if row.get("id") is not None:
                        goal_id_map[row["id"]] = new_id
                    counts["goals"] += 1

            for row in tables.get("goal_progress") or []:
                if not isinstance(row, dict):
                    continue
                new_goal_id = goal_id_map.get(row.get("goal_id"))
                if new_goal_id is None:
                    continue  # goal hi backup me nahi, ye progress akeli bekaar hai
                _insert_row(conn, "goal_progress", row,
                            extra={"goal_id": new_goal_id})
                counts["goal_progress"] += 1

            for row in tables.get("reminders") or []:
                if isinstance(row, dict):
                    _insert_row(conn, "reminders", row)
                    counts["reminders"] += 1
    finally:
        conn.close()
    return counts


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    db = base / "blanc_memory.db"
    if len(sys.argv) == 3 and sys.argv[1] in ("export", "import"):
        try:
            if sys.argv[1] == "export":
                result = export_backup(db, sys.argv[2])
                print(f"Backup ban gaya bro: {sys.argv[2]}")
            else:
                result = import_backup(db, sys.argv[2])
                print("Backup restore (merge) ho gaya bro. "
                      "Purana data bhi waisa ka waisa hai.")
            for table, n in result.items():
                print(f"  {table}: {n}")
        except (FileNotFoundError, ValueError) as exc:
            print(exc)
            sys.exit(1)
    else:
        print("Aise chalao bro:")
        print("  python blanc_backup.py export blanc-backup.json")
        print("  python blanc_backup.py import blanc-backup.json")
        sys.exit(1)
