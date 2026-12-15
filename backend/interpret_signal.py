"""
Логика «переводчика сигналов» — без HTTP и без FastAPI.

"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any


# Если лучший балл ниже порога — честно говорим «мало данных».
MIN_SCORE_THRESHOLD = 0.3

# Насколько сдвигаем после «полезно» / «не то» (не меняет факты в источниках).
FEEDBACK_STEP = 0.15
VERIFIED_STEP = 0.15
FEEDBACK_DELTA_MIN = -0.5
FEEDBACK_DELTA_MAX = 0.5


class AdaptationError(ValueError):
    """Некорректные параметры адаптации (источник, трактовка, вид)."""

# Текст для UI/README: что означает уверенность (не «научная вероятность»).
CONFIDENCE_HELP = (
    "Уверенность — насколько этот ответ выделяется среди других вариантов "
    "для выбранного животного."
)


@dataclass
class Hypothesis:
    """Одна возможная трактовка с баллом и уверенностью."""

    interpretation_id: str
    title: str
    body: str
    score: float
    confidence: float
    source_ids: list[str] = field(default_factory=list)
    matched_signal_words: list[str] = field(default_factory=list)
    matched_context_words: list[str] = field(default_factory=list)


@dataclass
class InterpretResult:
    """Итог разбора сигнала — отдаём в web_api, там превращается в JSON."""

    species_id: str
    insufficient_data: bool
    message: str | None
    primary: Hypothesis | None
    alternatives: list[Hypothesis]


def normalize_text(text: str | None) -> str:
    """
    Приводим пользовательский ввод к единому виду:
    нижний регистр, лишние пробелы убираем. Пустая строка — нормальный случай.
    """
    if not text:
        return ""
    lowered = text.lower().strip()
    return re.sub(r"\s+", " ", lowered)


def words_from_text(text: str) -> set[str]:
    """
    Простой набор «слов» из текста: буквы и цифры, без знаков препинания.
    Для сопоставления с keywords в правилах этого достаточно для прототипа.
    """
    normalized = normalize_text(text)
    if not normalized:
        return set()
    tokens = re.findall(r"[а-яёa-z0-9]+", normalized, flags=re.IGNORECASE)
    return {t.lower() for t in tokens}


def _word_matches_keyword(keyword: str, words: set[str], full_text: str) -> bool:
    """
    Проверяем совпадение ключевого слова из правила с вводом пользователя.
    Поддерживаем и одно слово, и короткую фразу в keyword (подстрока в тексте).
    """
    kw = normalize_text(keyword)
    if not kw:
        return False
    # одно слово — ищем в наборе токенов
    if " " not in kw:
        if kw in words:
            return True
        # Простые формы слова: «миска» ↔ «миску», «еда» ↔ «едой»
        stem_len = 4 if len(kw) >= 5 else 3
        prefix = kw[:stem_len]
        for w in words:
            if len(w) >= stem_len and (
                w.startswith(prefix) or kw.startswith(w[:stem_len])
            ):
                return True
        return False
    # фраза — ищем как подстроку в нормализованном тексте
    return kw in full_text


def score_single_rule(
    rule: dict[str, Any],
    signal_words: set[str],
    context_words: set[str],
    signal_full: str,
    context_full: str,
) -> tuple[float, list[str], list[str]]:
    """
    Считаем, насколько одно правило подходит под ввод.

    Возвращаем:
    - rule_score от 0 до ~1+ (чем больше, тем лучше совпадение),
    - список совпавших keywords,
    - список совпавших context_tags.
    """
    keywords: list[str] = json.loads(rule["keywords_json"])
    context_tags: list[str] = json.loads(rule["context_tags_json"])

    matched_kw: list[str] = []
    for kw in keywords:
        # ключевое слово может относиться к сигналу или к контексту
        in_signal = _word_matches_keyword(kw, signal_words, signal_full)
        in_context = _word_matches_keyword(kw, context_words, context_full)
        if in_signal or in_context:
            matched_kw.append(kw)

    matched_ctx: list[str] = []
    for tag in context_tags:
        if _word_matches_keyword(tag, context_words, context_full) or _word_matches_keyword(
            tag, signal_words, signal_full
        ):
            matched_ctx.append(tag)

    if not matched_kw and not matched_ctx:
        return 0.0, [], []

    # Доля совпавших keywords от всех keywords правила (минимум 0.3 если что-то совпало)
    kw_divisor = min(len(keywords), 4)
    kw_part = min(1.0, len(matched_kw) / max(kw_divisor, 1))
    ctx_divisor = min(len(context_tags), 4) if context_tags else 1
    ctx_part = (
        min(1.0, len(matched_ctx) / max(ctx_divisor, 1)) if context_tags else 0.0
    )

    if matched_kw and matched_ctx:
        rule_score = 0.72 * kw_part + 0.28 * ctx_part
    elif matched_kw:
        rule_score = kw_part
    else:
        rule_score = ctx_part * 0.85

    if len(matched_kw) >= 2:
        rule_score = min(1.15, rule_score + 0.12)
    if len(matched_ctx) >= 2:
        rule_score = min(1.15, rule_score + 0.08)

    return rule_score, matched_kw, matched_ctx


def load_adaptation_deltas(conn: sqlite3.Connection, species_id: str) -> dict[str, float]:
    """
    Как пользователь оценивал прошлые ответы («полезно» / «не то») — для приоритета вариантов.
    """
    rows = conn.execute(
        "SELECT interpretation_id, delta FROM adaptation_weights WHERE species_id = ?",
        (species_id,),
    ).fetchall()
    return {row["interpretation_id"]: row["delta"] for row in rows}


def fetch_rules_for_species(conn: sqlite3.Connection, species_id: str) -> list[sqlite3.Row]:
    """Все правила только для выбранного вида — другие виды не участвуют в разборе."""
    return conn.execute(
        "SELECT * FROM rules WHERE species_id = ?",
        (species_id,),
    ).fetchall()


def fetch_interpretation(
    conn: sqlite3.Connection, interpretation_id: str
) -> sqlite3.Row | None:
    """Текст трактовки по id (заголовок и описание для карточки в UI)."""
    return conn.execute(
        "SELECT * FROM interpretations WHERE id = ?",
        (interpretation_id,),
    ).fetchone()


def compute_confidence(top_score: float, second_score: float) -> float:
    """
    Уверенность — не «нейросеть 87%», а насколько главный вариант
    оторвался от второго. Чем ближе второй, тем ниже уверенность.

    Диапазон примерно 0.35 … 0.95 для удобства отображения в UI.
    """
    if top_score <= 0:
        return 0.0
    gap = top_score - second_score
    raw = top_score / (top_score + second_score + 0.25)
    adjusted = raw + min(0.15, gap * 0.2)
    return round(max(0.35, min(0.95, adjusted)), 2)


def build_influence_explain(
    species_name: str,
    signal_words: list[str],
    context_words: list[str],
) -> str:
    """Человекочитаемое объяснение без технических id правил."""
    parts = [f"Мы смотрели только примеры для «{species_name}», не для других животных."]
    if signal_words:
        parts.append(
            "В описании сигнала узнали слова: " + ", ".join(sorted(signal_words)) + "."
        )
    if context_words:
        parts.append(
            "В ситуации узнали слова: " + ", ".join(sorted(context_words)) + "."
        )
    return " ".join(parts)


def interpret(
    conn: sqlite3.Connection,
    species_id: str,
    signal_text: str,
    context_text: str | None = None,
) -> InterpretResult:
    """
    Главная функция: разобрать сигнал для выбранного вида.

    1. Загружаем правила и дельты адаптации.
    2. Оцениваем каждое правило.
    3. Суммируем баллы по interpretation_id с учётом base_weight и delta.
    4. Сортируем гипотезы и считаем уверенность.
    """
    signal_full = normalize_text(signal_text)
    context_full = normalize_text(context_text)

    if not signal_full and not context_full:
        return InterpretResult(
            species_id=species_id,
            insufficient_data=True,
            message="Напишите, что делает животное, или опишите ситуацию — хотя бы одно из двух.",
            primary=None,
            alternatives=[],
        )

    signal_words = words_from_text(signal_full)
    context_words = words_from_text(context_full)
    deltas = load_adaptation_deltas(conn, species_id)
    rules = fetch_rules_for_species(conn, species_id)

    # interpretation_id -> накопленный score и id источников
    buckets: dict[str, dict[str, Any]] = {}

    for rule in rules:
        rule_score, matched_kw, matched_ctx = score_single_rule(
            rule, signal_words, context_words, signal_full, context_full
        )
        if rule_score <= 0:
            continue

        interp_id = rule["interpretation_id"]
        base_weight = float(rule["base_weight"])
        delta = deltas.get(interp_id, 0.0)
        weighted = rule_score * (base_weight + delta)

        source_ids: list[str] = json.loads(rule["source_ids_json"])

        if interp_id not in buckets:
            buckets[interp_id] = {
                "score": 0.0,
                "sources": set(),
                "signal": set(),
                "context": set(),
            }
        buckets[interp_id]["score"] += weighted
        buckets[interp_id]["sources"].update(source_ids)
        buckets[interp_id]["signal"].update(matched_kw)
        buckets[interp_id]["context"].update(matched_ctx)

    if not buckets:
        return InterpretResult(
            species_id=species_id,
            insufficient_data=True,
            message=(
                "В нашей базе нет подходящего примера под это описание. "
                "Добавьте звук или позу, что происходит рядом (гости, кормление, шум)."
            ),
            primary=None,
            alternatives=[],
        )

    # Собираем гипотезы и сортируем по убыванию балла
    hypotheses: list[Hypothesis] = []
    for interp_id, data in buckets.items():
        row = fetch_interpretation(conn, interp_id)
        if not row:
            continue
        hypotheses.append(
            Hypothesis(
                interpretation_id=interp_id,
                title=row["title"],
                body=row["body"],
                score=round(data["score"], 3),
                confidence=0.0,  # заполним после сортировки
                source_ids=sorted(data["sources"]),
                matched_signal_words=sorted(data["signal"]),
                matched_context_words=sorted(data["context"]),
            )
        )

    hypotheses.sort(key=lambda h: h.score, reverse=True)
    top = hypotheses[0]
    second_score = hypotheses[1].score if len(hypotheses) > 1 else 0.0

    if top.score < MIN_SCORE_THRESHOLD:
        return InterpretResult(
            species_id=species_id,
            insufficient_data=True,
            message=(
                "Совпадение слабое — уверенного ответа нет. "
                "Опишите подробнее: 2–3 признака (звук, поза, хвост/уши) и обстановку."
            ),
            primary=None,
            alternatives=hypotheses[:3],
        )

    top.confidence = compute_confidence(top.score, second_score)
    for alt in hypotheses[1:3]:
        alt.confidence = compute_confidence(alt.score, top.score)

    return InterpretResult(
        species_id=species_id,
        insufficient_data=False,
        message=None,
        primary=top,
        alternatives=hypotheses[1:3],
    )


def _adjust_adaptation_delta(
    conn: sqlite3.Connection,
    species_id: str,
    interpretation_id: str,
    step: float,
) -> float:
    """Сдвигаем delta в adaptation_weights с учётом пределов."""
    conn.execute(
        """
        INSERT INTO adaptation_weights (species_id, interpretation_id, delta)
        VALUES (?, ?, ?)
        ON CONFLICT(species_id, interpretation_id)
        DO UPDATE SET delta = MIN(?, MAX(?, delta + ?))
        """,
        (
            species_id,
            interpretation_id,
            step,
            FEEDBACK_DELTA_MAX,
            FEEDBACK_DELTA_MIN,
            step,
        ),
    )
    row = conn.execute(
        "SELECT delta FROM adaptation_weights WHERE species_id = ? AND interpretation_id = ?",
        (species_id, interpretation_id),
    ).fetchone()
    return float(row["delta"]) if row else 0.0


def interpretation_linked_to_source(
    conn: sqlite3.Connection,
    species_id: str,
    interpretation_id: str,
    source_id: str,
) -> bool:
    """Есть ли правило вида, связывающее трактовку с этим источником."""
    rows = conn.execute(
        """
        SELECT source_ids_json FROM rules
        WHERE species_id = ? AND interpretation_id = ?
        """,
        (species_id, interpretation_id),
    ).fetchall()
    for row in rows:
        ids: list[str] = json.loads(row["source_ids_json"])
        if source_id in ids:
            return True
    return False


def apply_feedback(
    conn: sqlite3.Connection,
    species_id: str,
    interpretation_id: str,
    useful: bool,
) -> dict[str, float]:
    """
    Оценка «полезно / не то» слегка влияет на приоритет этого варианта в будущем.
    Тексты трактовок и источники не меняются.
    """
    step = FEEDBACK_STEP if useful else -FEEDBACK_STEP
    delta = _adjust_adaptation_delta(conn, species_id, interpretation_id, step)
    conn.commit()
    return {"interpretation_id": interpretation_id, "delta": delta}


def apply_verified_support(
    conn: sqlite3.Connection,
    species_id: str,
    interpretation_id: str,
    source_id: str,
) -> dict[str, Any]:
    """
    Учёт «проверенных данных»: опора на источник из справочника.
    Меняются только веса трактовки, не тексты и не статус факта.
    """
    species = conn.execute(
        "SELECT id FROM species WHERE id = ?", (species_id,)
    ).fetchone()
    if not species:
        raise AdaptationError(f"Неизвестный вид: {species_id}")

    interp = conn.execute(
        "SELECT id FROM interpretations WHERE id = ?",
        (interpretation_id,),
    ).fetchone()
    if not interp:
        raise AdaptationError("Неизвестная трактовка")

    source = conn.execute(
        "SELECT id, title FROM sources WHERE id = ?",
        (source_id,),
    ).fetchone()
    if not source:
        raise AdaptationError("Неизвестный источник")

    if not interpretation_linked_to_source(
        conn, species_id, interpretation_id, source_id
    ):
        raise AdaptationError(
            "Этот источник не привязан к правилам для выбранной трактовки и вида"
        )

    delta = _adjust_adaptation_delta(
        conn, species_id, interpretation_id, VERIFIED_STEP
    )
    conn.execute(
        """
        INSERT INTO verified_adaptation_log (species_id, interpretation_id, source_id)
        VALUES (?, ?, ?)
        """,
        (species_id, interpretation_id, source_id),
    )
    conn.commit()
    return {
        "interpretation_id": interpretation_id,
        "source_id": source_id,
        "source_title": source["title"],
        "delta": delta,
    }


def reset_adaptation(conn: sqlite3.Connection, species_id: str | None = None) -> int:
    """
    Сброс адаптации: оценки «полезно / не то» и учёт по источнику.
    Если передан species_id — только для одного вида, иначе для всех.
    Возвращаем число удалённых строк в adaptation_weights.
    """
    if species_id:
        conn.execute(
            "DELETE FROM verified_adaptation_log WHERE species_id = ?",
            (species_id,),
        )
        cur = conn.execute(
            "DELETE FROM adaptation_weights WHERE species_id = ?",
            (species_id,),
        )
    else:
        conn.execute("DELETE FROM verified_adaptation_log")
        cur = conn.execute("DELETE FROM adaptation_weights")
    conn.commit()
    return cur.rowcount