"""
Тесты только для interpret_signal — без запуска HTTP-сервера.
"""

import sqlite3
from pathlib import Path

import interpret_signal
from knowledge_db import init_db, seed_from_knowledge_base

BACKEND_DIR = Path(__file__).resolve().parent


def make_test_db() -> sqlite3.Connection:
    """В памяти создаём БД и заливаем knowledge_base.json — как при первом старте сервера."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    seed_from_knowledge_base(conn)
    return conn


def test_cat_purr_finds_interpretation():
    conn = make_test_db()
    result = interpret_signal.interpret(
        conn, "cat", "мурлычет и лежит", "спокойно на коленях"
    )
    assert result.insufficient_data is False
    assert result.primary is not None
    assert result.primary.interpretation_id == "i_cat_purr_relax"


def test_empty_input_is_insufficient():
    conn = make_test_db()
    result = interpret_signal.interpret(conn, "cat", "   ", "")
    assert result.insufficient_data is True
    assert result.primary is None


def test_gibberish_low_match():
    conn = make_test_db()
    result = interpret_signal.interpret(conn, "dog", "абракадабра xyz", "")
    assert result.insufficient_data is True


def test_same_words_different_species():
    """Один текст, но вид другой — должны сработать разные наборы правил."""
    conn = make_test_db()
    cat = interpret_signal.interpret(conn, "cat", "шипит уши назад", "трогать рука")
    dog = interpret_signal.interpret(conn, "dog", "рычит оскал", "трогать еда")
    assert cat.primary is not None or cat.alternatives
    assert dog.primary is not None
    if cat.primary and dog.primary:
        assert cat.primary.interpretation_id != dog.primary.interpretation_id


def test_feedback_changes_delta():
    conn = make_test_db()
    interpret_signal.apply_feedback(conn, "cat", "i_cat_purr_relax", useful=True)
    deltas = interpret_signal.load_adaptation_deltas(conn, "cat")
    assert deltas["i_cat_purr_relax"] > 0


def test_dog_food_bowl_excitement():
    conn = make_test_db()
    result = interpret_signal.interpret(
        conn,
        "dog",
        "бегает прыгает",
        "видит миску с едой",
    )
    assert result.insufficient_data is False
    assert result.primary is not None
    assert result.primary.interpretation_id == "i_dog_food_excitement"


def test_parrot_scream_alarm():
    conn = make_test_db()
    result = interpret_signal.interpret(
        conn,
        "parrot",
        "кричит очень громко",
        "незнакомый гость в комнате",
    )
    assert result.insufficient_data is False
    assert result.primary is not None
    assert result.primary.interpretation_id == "i_parrot_scream_alarm"
    assert "кричит" in result.primary.matched_signal_words


def test_reset_clears_adaptation():
    conn = make_test_db()
    interpret_signal.apply_feedback(conn, "cat", "i_cat_purr_relax", useful=True)
    deleted = interpret_signal.reset_adaptation(conn, "cat")
    assert deleted >= 1
    deltas = interpret_signal.load_adaptation_deltas(conn, "cat")
    assert "i_cat_purr_relax" not in deltas or deltas.get("i_cat_purr_relax", 0) == 0


def test_verified_support_increases_delta():
    conn = make_test_db()
    result = interpret_signal.apply_verified_support(
        conn,
        "cat",
        "i_cat_purr_relax",
        "src_cat_wiki",
    )
    assert result["delta"] > 0
    deltas = interpret_signal.load_adaptation_deltas(conn, "cat")
    assert deltas["i_cat_purr_relax"] > 0
    log = conn.execute("SELECT COUNT(*) AS c FROM verified_adaptation_log").fetchone()
    assert log["c"] >= 1


def test_verified_rejects_unlinked_source():
    conn = make_test_db()
    try:
        interpret_signal.apply_verified_support(
            conn,
            "cat",
            "i_cat_purr_relax",
            "src_dog_wiki",
        )
        raise AssertionError("expected AdaptationError")
    except interpret_signal.AdaptationError:
        pass