"""
Работа с SQLite и загрузка knowledge_base.json в таблицы.

Отдельный файл, чтобы и web_api, и тесты могли пользоваться одной и той же
схемой БД, не импортируя FastAPI.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
KNOWLEDGE_PATH = BACKEND_DIR / "knowledge_base.json"
DB_PATH = BACKEND_DIR / "data" / "app.db"


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """
    Открываем SQLite. По умолчанию — файл data/app.db рядом с backend.
    В тестах можно передать :memory: через отдельный conn.
    """
    target = db_path or DB_PATH
    if str(target) != ":memory:":
        target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Создаём таблицы, если приложение запускается впервые."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS species (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            excerpt TEXT NOT NULL,
            year INTEGER
        );

        CREATE TABLE IF NOT EXISTS interpretations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rules (
            id TEXT PRIMARY KEY,
            species_id TEXT NOT NULL,
            keywords_json TEXT NOT NULL,
            context_tags_json TEXT NOT NULL,
            interpretation_id TEXT NOT NULL,
            base_weight REAL NOT NULL,
            source_ids_json TEXT NOT NULL,
            FOREIGN KEY (species_id) REFERENCES species(id),
            FOREIGN KEY (interpretation_id) REFERENCES interpretations(id)
        );

        CREATE TABLE IF NOT EXISTS adaptation_weights (
            species_id TEXT NOT NULL,
            interpretation_id TEXT NOT NULL,
            delta REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (species_id, interpretation_id)
        );

        CREATE TABLE IF NOT EXISTS verified_adaptation_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            species_id TEXT NOT NULL,
            interpretation_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    conn.commit()


def database_is_empty(conn: sqlite3.Connection) -> bool:
    """True, если виды ещё не загружены — пора читать JSON."""
    row = conn.execute("SELECT COUNT(*) AS c FROM species").fetchone()
    return row["c"] == 0


def seed_from_knowledge_base(conn: sqlite3.Connection) -> None:
    """
    Заливаем species, sources, interpretations, rules из knowledge_base.json.
    Повторный вызов перезапишет строки с теми же id (INSERT OR REPLACE).
    """
    if not KNOWLEDGE_PATH.exists():
        raise FileNotFoundError(f"Нет файла: {KNOWLEDGE_PATH}")

    payload = json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8"))

    for item in payload.get("species", []):
        conn.execute(
            "INSERT OR REPLACE INTO species (id, name, description) VALUES (?, ?, ?)",
            (item["id"], item["name"], item["description"]),
        )

    for item in payload.get("sources", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO sources (id, title, url, excerpt, year)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item["id"], item["title"], item["url"], item["excerpt"], item.get("year")),
        )

    for item in payload.get("interpretations", []):
        conn.execute(
            "INSERT OR REPLACE INTO interpretations (id, title, body) VALUES (?, ?, ?)",
            (item["id"], item["title"], item["body"]),
        )

    rule_ids: list[str] = []
    for item in payload.get("rules", []):
        rule_ids.append(item["id"])
        conn.execute(
            """
            INSERT OR REPLACE INTO rules (
                id, species_id, keywords_json, context_tags_json,
                interpretation_id, base_weight, source_ids_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["id"],
                item["species_id"],
                json.dumps(item["keywords"], ensure_ascii=False),
                json.dumps(item.get("context_tags", []), ensure_ascii=False),
                item["interpretation_id"],
                float(item.get("base_weight", 1.0)),
                json.dumps(item["source_ids"], ensure_ascii=False),
            ),
        )

    species_ids = [s["id"] for s in payload.get("species", [])]
    interp_ids = [i["id"] for i in payload.get("interpretations", [])]

    # Порядок важен: сначала дочерние таблицы, иначе FOREIGN KEY при удалении видов.
    if rule_ids:
        placeholders = ",".join("?" for _ in rule_ids)
        conn.execute(f"DELETE FROM rules WHERE id NOT IN ({placeholders})", rule_ids)
    if species_ids:
        placeholders = ",".join("?" for _ in species_ids)
        conn.execute(
            f"DELETE FROM adaptation_weights WHERE species_id NOT IN ({placeholders})",
            species_ids,
        )
        conn.execute(
            f"DELETE FROM verified_adaptation_log WHERE species_id NOT IN ({placeholders})",
            species_ids,
        )
    if interp_ids:
        placeholders = ",".join("?" for _ in interp_ids)
        conn.execute(
            f"DELETE FROM adaptation_weights WHERE interpretation_id NOT IN ({placeholders})",
            interp_ids,
        )
        conn.execute(
            f"DELETE FROM verified_adaptation_log WHERE interpretation_id NOT IN ({placeholders})",
            interp_ids,
        )
    if species_ids:
        placeholders = ",".join("?" for _ in species_ids)
        conn.execute(f"DELETE FROM species WHERE id NOT IN ({placeholders})", species_ids)

    conn.commit()


def startup_database() -> None:
    """
    Таблицы + загрузка knowledge_base.json при каждом старте.
    Правила и источники обновляются из JSON; adaptation_weights сохраняются.
    """
    conn = get_connection()
    try:
        init_db(conn)
        seed_from_knowledge_base(conn)
    finally:
        conn.close()