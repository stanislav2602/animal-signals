"""
HTTP-обёртка над interpret_signal: FastAPI, SQLite, загрузка knowledge_base.json.

Запуск из папки backend:
    python -m uvicorn web_api:app --reload --host 127.0.0.1 --port 8001
Демо одной командой из корня репозитория:
    ./run_demo.sh  →  http://127.0.0.1:8001/
"""

from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import interpret_signal
from knowledge_db import get_connection, startup_database


# --- Pydantic: что принимаем и отдаём в JSON ---


class InterpretRequest(BaseModel):
    """Тело запроса «разобрать сигнал»."""

    species_id: str = Field(..., description="id вида из knowledge_base, например cat")
    signal_text: str = Field(..., description="Что делает животное, звуки, поза")
    context_text: str | None = Field(None, description="Ситуация: гости, ветклиника и т.д.")


class FeedbackRequest(BaseModel):
    """Оценка ответа: полезно или нет — запоминается для следующих разборов."""

    species_id: str
    interpretation_id: str
    useful: bool


class ResetAdaptationRequest(BaseModel):
    """Сброс накопленных оценок; species_id пустой — очистить для всех видов."""

    species_id: str | None = None


class VerifiedAdaptationRequest(BaseModel):
    """Учёт связи трактовки с источником из справочника."""

    species_id: str
    interpretation_id: str
    source_id: str


# --- Преобразование результата interpret в JSON для фронта ---


def hypothesis_to_dict(
    h: interpret_signal.Hypothesis,
    conn: sqlite3.Connection,
    species_name: str,
) -> dict[str, Any]:
    """Одна гипотеза + раскрытие источников по id."""
    sources = fetch_sources_by_ids(conn, h.source_ids)
    return {
        "interpretation_id": h.interpretation_id,
        "title": h.title,
        "body": h.body,
        "score": h.score,
        "confidence": h.confidence,
        "sources": sources,
        "influence": {
            "signal_words": h.matched_signal_words,
            "context_words": h.matched_context_words,
            "explain": interpret_signal.build_influence_explain(
                species_name,
                h.matched_signal_words,
                h.matched_context_words,
            ),
        },
    }


def fetch_sources_by_ids(conn: sqlite3.Connection, source_ids: list[str]) -> list[dict[str, Any]]:
    """Подтягиваем title, url, excerpt для списка id (для карточки в UI)."""
    if not source_ids:
        return []
    placeholders = ",".join("?" for _ in source_ids)
    rows = conn.execute(
        f"SELECT id, title, url, excerpt, year FROM sources WHERE id IN ({placeholders})",
        source_ids,
    ).fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "url": r["url"],
            "excerpt": r["excerpt"],
            "year": r["year"],
        }
        for r in rows
    ]


# --- FastAPI приложение ---


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Хук жизненного цикла: инициализация БД до приёма запросов."""
    startup_database()
    yield


app = FastAPI(
    title="Переводчик сигналов животных",
    description="Прототип по ТЗ №4: справочник сигналов, источники, учёт оценок пользователя.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check() -> dict[str, bool]:
    """Проверка, что сервер жив (удобно перед настройкой фронта)."""
    return {"ok": True}


@app.get("/api/species")
def list_species() -> list[dict[str, str]]:
    """Список видов для выпадающего списка в интерфейсе."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT id, name, description FROM species ORDER BY name").fetchall()
        return [{"id": r["id"], "name": r["name"], "description": r["description"]} for r in rows]
    finally:
        conn.close()


@app.get("/api/sources")
def list_sources(
    species_id: str | None = Query(None, description="Фильтр: источники, упомянутые в правилах вида"),
) -> list[dict[str, Any]]:
    """
    Все источники или только те, что привязаны к правилам выбранного вида.
    """
    conn = get_connection()
    try:
        if species_id:
            rows = conn.execute(
                """
                SELECT DISTINCT s.id, s.title, s.url, s.excerpt, s.year
                FROM sources s
                INNER JOIN rules r ON r.source_ids_json LIKE '%' || s.id || '%'
                WHERE r.species_id = ?
                ORDER BY s.title
                """,
                (species_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, title, url, excerpt, year FROM sources ORDER BY title"
            ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "url": r["url"],
                "excerpt": r["excerpt"],
                "year": r["year"],
            }
            for r in rows
        ]
    finally:
        conn.close()


@app.post("/api/interpret")
def api_interpret(body: InterpretRequest) -> dict[str, Any]:
    """
    Разбор сигнала: делегируем в interpret_signal.interpret,
    возвращаем структуру для отображения на фронте.
    """
    conn = get_connection()
    try:
        species = conn.execute(
            "SELECT id, name FROM species WHERE id = ?", (body.species_id,)
        ).fetchone()
        if not species:
            raise HTTPException(status_code=404, detail=f"Неизвестный вид: {body.species_id}")

        result = interpret_signal.interpret(
            conn, body.species_id, body.signal_text, body.context_text
        )
        species_name = species["name"]

        payload: dict[str, Any] = {
            "species_id": result.species_id,
            "insufficient_data": result.insufficient_data,
            "message": result.message,
            "confidence_help": interpret_signal.CONFIDENCE_HELP,
            "input": {
                "signal_text": body.signal_text,
                "context_text": body.context_text or "",
            },
            "primary": None,
            "alternatives": [
                hypothesis_to_dict(h, conn, species_name) for h in result.alternatives
            ],
        }
        if result.primary:
            payload["primary"] = hypothesis_to_dict(result.primary, conn, species_name)
        return payload
    finally:
        conn.close()


@app.post("/api/feedback")
def api_feedback(body: FeedbackRequest) -> dict[str, Any]:
    """Сохраняем оценку «полезно / не то»."""
    conn = get_connection()
    try:
        interp = conn.execute(
            "SELECT id FROM interpretations WHERE id = ?",
            (body.interpretation_id,),
        ).fetchone()
        if not interp:
            raise HTTPException(status_code=404, detail="Неизвестная трактовка")

        interpret_signal.apply_feedback(
            conn, body.species_id, body.interpretation_id, body.useful
        )
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/adaptation/verified")
def api_verified_adaptation(body: VerifiedAdaptationRequest) -> dict[str, Any]:
    """Адаптация по проверенному источнику: лёгкий сдвиг веса трактовки."""
    conn = get_connection()
    try:
        try:
            result = interpret_signal.apply_verified_support(
                conn,
                body.species_id,
                body.interpretation_id,
                body.source_id,
            )
        except interpret_signal.AdaptationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **result}
    finally:
        conn.close()


@app.post("/api/adaptation/reset")
def api_reset_adaptation(body: ResetAdaptationRequest) -> dict[str, Any]:
    """Сброс накопленных оценок (ТЗ: адаптацию можно обнулить)."""
    conn = get_connection()
    try:
        deleted = interpret_signal.reset_adaptation(conn, body.species_id)
        return {"ok": True, "deleted_rows": deleted}
    finally:
        conn.close()


_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"

if _FRONTEND_DIST.is_dir():
    _assets = _FRONTEND_DIST / "assets"
    if _assets.is_dir():
        app.mount("/assets", StaticFiles(directory=_assets), name="static-assets")

    @app.get("/", include_in_schema=False)
    def serve_frontend_root() -> FileResponse:
        """Главная страница Vue после `npm run build` в frontend/."""
        return FileResponse(_FRONTEND_DIST / "index.html")