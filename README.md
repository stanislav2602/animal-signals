# Переводчик сигналов животных

Прототип **тестового задания №4**: три вида (кошка, собака, попугай), ввод сигнала и контекста, трактовка по справочнику с **ссылками на источники**, без LLM в рантайме.

**Репозиторий:** [github.com/stanislav2602/animal-signals](https://github.com/stanislav2602/animal-signals)

Полный текст задания: [docs/TZ_ASSIGNMENT.md](docs/TZ_ASSIGNMENT.md).

---

## Клонирование и запуск

Нужны **Python 3.11+** и **Node.js 18+**. Ключи API не используются; интернет — для `git clone`, `pip install` и `npm install`.

```bash
git clone https://github.com/stanislav2602/animal-signals.git
cd animal-signals
chmod +x run_demo.sh
./run_demo.sh
```

Скрипт соберёт фронтенд, при необходимости создаст `backend/.venv`, установит зависимости и поднимет сервер.

Откройте в браузере: **http://127.0.0.1:8001/** (UI и API на одном порту).

Порт **8001** — если 8000 занят (часто Docker). Swagger `/docs` может быть пустым из‑за CDN; для проверки — UI или `curl`.

---

## Разработка (два терминала)

```bash
# 1
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn web_api:app --reload --host 127.0.0.1 --port 8001

# 2
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173
```

---

## Проверка

1. Выберите вид → **Пример** → **Разобрать сигнал** — трактовка, уверенность, «Почему так», источники.  
2. Сигнал `абракадабра xyz` — сообщение «мало данных», без выдумки.  
3. **Полезно / Не то** → повторный разбор (запоминается адаптация).  
4. Под источниками — **Учесть по этому источнику** (`POST /api/adaptation/verified`), отдельный путь «проверенных данных».  
5. **Сбросить адаптацию** — оценки и учёт по источнику сброшены, справочник не меняется.  
6. Тот же текст для `dog` и `parrot` — другие ответы.

Тесты логики:

```bash
cd backend && source .venv/bin/activate && pytest -q
```

---

## Данные и логика

| Что | Где |
|-----|-----|
| Эталон (виды, правила, тексты, URL) | `backend/knowledge_base.json` |
| Рабочая БД (поиск + оценки пользователя) | `backend/data/app.db` (создаётся при старте) |
| Сопоставление слов, уверенность | `backend/interpret_signal.py` |
| HTTP API | `backend/web_api.py` |
| Интерфейс | `frontend/src/AnimalTranslator.vue` |

---

## Адаптация

- **Обратная связь:** «Полезно» / «Не то» (`POST /api/feedback`).  
- **Проверенные данные:** «Учесть по этому источнику» (`POST /api/adaptation/verified`) — только если источник привязан к правилу вида; пишется в `verified_adaptation_log`.  
- **Начальные приоритеты** правил: `base_weight` в JSON — **не меняются** оценками.  
- **Что меняется:** записи в таблице `adaptation_weights` в `app.db` (шаг ±0.15, предел ±0.5 — см. `interpret_signal.py`).  
- **Сброс:** кнопка в UI или `POST /api/adaptation/reset` с `{"species_id":"cat"}`.  
- **Полный сброс БД:** удалить `backend/data/app.db` и перезапустить сервер.

Оценки не меняют тексты трактовок и ссылки на статьи.

---

## Внешние сервисы

Не используются в работе приложения. Источники — заранее заданные ссылки (в основном ru.wikipedia.org) в `knowledge_base.json`.

---

## Ограничения

- Описаны не все сигналы в природе — только примеры из JSON.  
- Совпадение по **словам** в тексте, без аудио и без онлайн-поиска.  
- Трактовки осторожные («возможная …»), не ветеринарный диагноз.

---

## Решения

- Python + FastAPI + SQLite; Vue 3 + Vite; стили Pico CSS из npm (без CDN).  
- Один сценарий демо: `./run_demo.sh` отдаёт собранный фронт с backend.

---

## Скриншоты

![](screenshots/1.png)

![](screenshots/2.png)

![](screenshots/3.png)

---

## Материалы к сдаче

| Артефакт | Путь |
|----------|------|
| Скриншоты (исходники) | `screenshots/` |
| История работы с AI | [docs/AI_HISTORY.md](docs/AI_HISTORY.md) |
