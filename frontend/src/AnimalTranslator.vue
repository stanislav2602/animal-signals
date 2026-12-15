<script setup>
import { computed, onMounted, ref } from "vue";

const speciesList = ref([]);
const speciesId = ref("");
const signalText = ref("");
const contextText = ref("");

const loading = ref(false);
const errorMsg = ref("");
const result = ref(null);

const speciesEmoji = { cat: "🐱", dog: "🐕", parrot: "🦜" };

/** Примеры под выбранный вид — одна кнопка «Пример» в форме. */
const speciesExamples = {
  cat: {
    signalText: "мурлычет, лежит",
    contextText: "спокойно на коленях",
  },
  dog: {
    signalText: "бегает, прыгает",
    contextText: "видит миску с едой",
  },
  parrot: {
    signalText: "кричит, громко",
    contextText: "незнакомый гость",
  },
};

onMounted(async () => {
  try {
    const r = await fetch("/api/species");
    if (!r.ok) throw new Error("Не удалось загрузить виды животных");
    speciesList.value = await r.json();
    if (speciesList.value.length) {
      speciesId.value = speciesList.value[0].id;
    }
  } catch (e) {
    errorMsg.value =
      (e.message || String(e)) +
      ". Запущен ли сервер (./run_demo.sh или backend на :8001)?";
  }
});

const selectedSpecies = computed(() =>
  speciesList.value.find((s) => s.id === speciesId.value),
);

const confidenceLabel = computed(() => {
  const c = result.value?.primary?.confidence;
  if (c == null) return "";
  if (c < 0.5) return "низкая";
  if (c < 0.75) return "средняя";
  return "высокая";
});

const confidencePercent = computed(() => {
  const c = result.value?.primary?.confidence;
  if (c == null) return "—";
  return `${Math.round(c * 100)}%`;
});

async function interpret() {
  errorMsg.value = "";
  result.value = null;

  if (!signalText.value.trim() && !contextText.value.trim()) {
    errorMsg.value = "Опишите сигнал или контекст — хотя бы одно поле.";
    return;
  }

  loading.value = true;
  try {
    const r = await fetch("/api/interpret", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        species_id: speciesId.value,
        signal_text: signalText.value,
        context_text: contextText.value.trim() || null,
      }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Ошибка разбора");
    result.value = data;
  } catch (e) {
    errorMsg.value = e.message || String(e);
  } finally {
    loading.value = false;
  }
}

async function sendFeedback(useful) {
  const id = result.value?.primary?.interpretation_id;
  if (!id) return;
  try {
    const r = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        species_id: speciesId.value,
        interpretation_id: id,
        useful,
      }),
    });
    if (!r.ok) throw new Error("Не сохранили оценку");
    await interpret();
  } catch (e) {
    errorMsg.value = e.message || String(e);
  }
}

async function sendVerifiedSource(sourceId) {
  const primary = result.value?.primary;
  if (!primary?.interpretation_id || !sourceId) return;
  try {
    const r = await fetch("/api/adaptation/verified", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        species_id: speciesId.value,
        interpretation_id: primary.interpretation_id,
        source_id: sourceId,
      }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || "Не удалось учесть источник");
    await interpret();
  } catch (e) {
    errorMsg.value = e.message || String(e);
  }
}

function fillExample() {
  const sample = speciesExamples[speciesId.value] || speciesExamples.cat;
  signalText.value = sample.signalText;
  contextText.value = sample.contextText;
}

async function resetAdaptation() {
  if (
    !confirm(
      "Забыть оценки «полезно / не то» и учёт по источнику для этого вида? Тексты ответов и ссылки не изменятся.",
    )
  ) {
    return;
  }
  try {
    const r = await fetch("/api/adaptation/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ species_id: speciesId.value }),
    });
    if (!r.ok) throw new Error("Не получилось сбросить оценки");
    if (result.value) await interpret();
  } catch (e) {
    errorMsg.value = e.message || String(e);
  }
}
</script>

<template>
  <div class="page">
    <header class="hero">
      <h1>Переводчик сигналов животных</h1>
      <p class="lead">
        Ответы из <strong>справочника сигналов</strong> и
        <strong>ссылок на материалы</strong>, а не «из головы нейросети».
        Это возможные трактовки, не ветеринарный диагноз.
      </p>
    </header>

    <p v-if="errorMsg" class="banner error" role="alert">{{ errorMsg }}</p>

    <div class="grid">
      <section class="panel form-panel" aria-label="Ввод сигнала">
        <h2>Что наблюдаете?</h2>

        <label class="field">
          Вид животного
          <select v-model="speciesId" :disabled="loading">
            <option v-for="s in speciesList" :key="s.id" :value="s.id">
              {{ speciesEmoji[s.id] || "🐾" }} {{ s.name }}
            </option>
          </select>
        </label>
        <p v-if="selectedSpecies" class="hint">{{ selectedSpecies.description }}</p>

        <aside class="tip-box" aria-label="Как заполнять поля">
          <strong>Как писать, чтобы ответ был точнее</strong>
          <ul>
            <li>
              <b>Сигнал</b> — что видите и слышите: «шипит», «мурлычет», «хвост
              поднят», «прячется».
            </li>
            <li>
              <b>Контекст</b> — обстановка: «ветклиника», «гости», «кормление»,
              «гладят».
            </li>
            <li>Лучше <b>2–4 коротких фразы</b>, чем одно слово.</li>
          </ul>
        </aside>

        <label class="field">
          Сигнал (звук, поза, движение)
          <textarea
            v-model="signalText"
            rows="4"
            placeholder="Пример: шипит, прижимает уши, убегает от руки"
            :disabled="loading"
          />
        </label>
        <p class="field-hint">
          Перечислите признаки через запятую — так проще найти похожий пример.
        </p>

        <label class="field">
          Контекст (ситуация)
          <textarea
            v-model="contextText"
            rows="3"
            placeholder="Пример: ветклиника, незнакомый человек, шумно"
            :disabled="loading"
          />
        </label>
        <p class="field-hint">Необязательно, но помогает уточнить трактовку.</p>
        <p class="field-hint">
          Кнопка «Пример» подставляет типичный сигнал для <b>выбранного</b> вида.
        </p>

        <div class="actions">
          <button type="button" class="btn-main" :disabled="loading" @click="interpret">
            {{ loading ? "Разбираем…" : "Разобрать сигнал" }}
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="loading"
            @click="fillExample"
          >
            Пример
          </button>
        </div>
      </section>

      <section class="panel result-panel" aria-label="Результат">
        <h2>Результат</h2>

        <div v-if="!result && !loading" class="empty">
          <p>
            Опишите сигнал и ситуацию слева или нажмите «Пример», затем «Разобрать
            сигнал».
          </p>
        </div>

        <div v-if="loading" class="empty">
          <p>Ищем похожие примеры для выбранного животного…</p>
        </div>

        <template v-if="result && !loading">
          <article v-if="result.insufficient_data" class="card warn soft-warn">
            <h3>Пока рано делать вывод</h3>
            <p>{{ result.message }}</p>
            <article
              v-if="result.alternatives?.length"
              class="card alt nested"
            >
              <h4>Может быть, имелось в виду одно из этого</h4>
              <ul>
                <li
                  v-for="alt in result.alternatives"
                  :key="alt.interpretation_id"
                >
                  <strong>{{ alt.title }}</strong>
                  <p class="muted small">{{ alt.body }}</p>
                </li>
              </ul>
            </article>
          </article>

          <template v-else-if="result.primary">
            <article v-if="result.input" class="card input-echo">
              <h4>Что вы ввели</h4>
              <p class="muted small">
                <b>Сигнал:</b> {{ result.input.signal_text || "—" }}
              </p>
              <p class="muted small">
                <b>Контекст:</b> {{ result.input.context_text || "—" }}
              </p>
            </article>

            <article class="card primary">
              <header class="card-head">
                <h3>{{ result.primary.title }}</h3>
                <span
                  class="badge"
                  :data-level="confidenceLabel"
                  :title="'Насколько этот вариант выделяется среди других — не диагноз и не процент истины'"
                >
                  Уверенность: {{ confidencePercent }} ({{ confidenceLabel }})
                </span>
              </header>
              <p>{{ result.primary.body }}</p>
              <p v-if="result.confidence_help" class="muted small confidence-note">
                {{ result.confidence_help }}
              </p>

              <div class="feedback">
                <span>Это помогло понять сигнал?</span>
                <button type="button" class="outline" @click="sendFeedback(true)">
                  Полезно
                </button>
                <button
                  type="button"
                  class="outline secondary"
                  @click="sendFeedback(false)"
                >
                  Не то
                </button>
              </div>
              <p class="muted small">
                Ваша оценка запоминается и слегка влияет на следующие ответы.
                Тексты и ссылки не меняются, это не подтверждение диагноза.
              </p>
            </article>

            <article
              v-if="result.primary.influence?.explain"
              class="card influence"
            >
              <h4>Почему так</h4>
              <p class="muted small">{{ result.primary.influence.explain }}</p>
            </article>

            <article
              v-if="result.alternatives?.length"
              class="card alt"
            >
              <h4>Другие возможные объяснения</h4>
              <ul>
                <li v-for="alt in result.alternatives" :key="alt.interpretation_id">
                  <strong>{{ alt.title }}</strong>
                  <span class="muted">
                    (уверенность
                    {{ Math.round((alt.confidence || 0) * 100) }}%)
                  </span>
                </li>
              </ul>
            </article>

            <article class="card sources">
              <h4>Источники</h4>
              <ul>
                <li v-for="src in result.primary.sources" :key="src.id">
                  <a :href="src.url" target="_blank" rel="noopener noreferrer">
                    {{ src.title }}
                  </a>
                  <p class="muted small">{{ src.excerpt }}</p>
                  <button
                    type="button"
                    class="outline verified-btn"
                    @click="sendVerifiedSource(src.id)"
                  >
                    Учесть по этому источнику
                  </button>
                </li>
              </ul>
              <p class="muted small verified-note">
                Отдельно от «Полезно / Не то»: фиксируется опора на материал из
                справочника. Меняется только приоритет похожих ответов, не
                диагноз и не текст трактовки.
              </p>
            </article>
          </template>
        </template>
      </section>
    </div>

    <footer class="footer">
      <button type="button" class="secondary" @click="resetAdaptation">
        Сбросить адаптацию
      </button>
      <p class="muted small">
        После сброса снова как «с чистого листа»: без оценок и без учёта по источнику.
        Справочник сигналов и статьи по ссылкам те же.
      </p>
    </footer>
  </div>
</template>

<style scoped>
.page {
  max-width: 1100px;
  margin: 0 auto;
  padding: 2rem 1.25rem 3.5rem;
}

.hero {
  text-align: center;
  margin-bottom: 1.75rem;
}

.hero h1 {
  margin: 0 0 0.5rem;
  font-size: clamp(1.65rem, 4vw, 2.15rem);
  font-weight: 700;
  color: var(--app-text);
  letter-spacing: -0.02em;
}

.lead {
  color: var(--app-text-soft);
  max-width: 40rem;
  margin: 0 auto;
  line-height: 1.6;
  font-size: 0.98rem;
}

.banner.error {
  background: #fde8e8;
  border: 1px solid #e8a0a0;
  padding: 0.75rem 1rem;
  border-radius: 0.5rem;
  margin-bottom: 1rem;
}

.grid {
  display: grid;
  gap: 1.25rem;
  grid-template-columns: 1fr;
}

@media (min-width: 900px) {
  .grid {
    grid-template-columns: 1fr 1.1fr;
    align-items: start;
  }
}

.panel {
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.8);
  border-radius: 1rem;
  padding: 1.35rem 1.5rem;
  box-shadow:
    0 1px 0 rgba(255, 255, 255, 0.9) inset,
    0 8px 28px rgba(22, 48, 36, 0.1);
  color: var(--app-text);
}

.panel h2 {
  margin-top: 0;
  font-size: 1.12rem;
  font-weight: 650;
  color: var(--app-text);
  padding-bottom: 0.65rem;
  border-bottom: 1px solid var(--app-border);
  margin-bottom: 1rem;
}

.field {
  display: block;
  margin-bottom: 1rem;
  font-weight: 600;
}

.field select,
.field textarea {
  display: block;
  width: 100%;
  margin-top: 0.4rem;
  font-weight: 400;
  border: 1px solid rgba(140, 170, 155, 0.45);
  border-radius: 0.85rem;
  padding: 0.65rem 0.85rem;
  background: rgba(255, 255, 255, 0.95);
  box-shadow: 0 1px 2px rgba(30, 60, 45, 0.04);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}

.field select:focus,
.field textarea:focus {
  border-color: rgba(31, 107, 66, 0.55);
  box-shadow: 0 0 0 3px rgba(31, 107, 66, 0.12);
  outline: none;
}

.tip-box {
  font-size: 0.88rem;
  color: var(--app-text-soft);
  background: rgba(240, 248, 243, 0.9);
  border: 1px solid rgba(180, 210, 195, 0.5);
  border-radius: 0.85rem;
  padding: 0.75rem 1rem;
  margin-bottom: 1rem;
}

.tip-box ul {
  margin: 0.4rem 0 0;
  padding-left: 1.15rem;
}

.tip-box li {
  margin-bottom: 0.35rem;
}

.field-hint {
  margin: -0.55rem 0 0.85rem;
  font-size: 0.82rem;
  color: var(--app-muted);
}

.soft-warn {
  border-style: dashed;
  border-color: #d4b86a;
}

.card.nested {
  margin-top: 1rem;
  margin-bottom: 0;
}

.hint,
.muted {
  color: var(--pico-muted-color, var(--app-muted));
  font-size: 0.9rem;
}

.muted.small {
  font-size: 0.82rem;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 0.5rem;
}

.empty {
  color: var(--pico-muted-color, var(--app-muted));
  padding: 1rem 0;
}

.card {
  border-radius: 0.75rem;
  padding: 1.1rem 1.2rem;
  margin-bottom: 1rem;
  border: 1px solid var(--app-border);
  color: var(--app-text);
  background: #fafcfa;
}

.card.primary {
  border-left: 4px solid var(--app-primary);
  background: linear-gradient(145deg, #f0f8f3 0%, #ffffff 55%);
}

.card.primary p,
.card.alt p,
.card.warn p {
  color: var(--app-text-soft);
  line-height: 1.55;
  margin: 0;
}

.card.primary h3 {
  color: var(--app-text);
  font-size: 1.08rem;
}

.card.warn {
  border-left: 4px solid #c98700;
  background: linear-gradient(145deg, #fffbeb 0%, #fffef8 100%);
}

.card.warn h3 {
  color: #8a5a00;
}

.card.alt {
  background: #f4f7f5;
}

.card.alt h4,
.card.sources h4,
.card.input-echo h4,
.card.influence h4 {
  color: var(--app-text);
  font-weight: 600;
}

.card.input-echo,
.card.influence {
  background: #f8faf9;
}

.confidence-note {
  margin-top: 0.75rem;
}

.footer {
  margin-top: 2rem;
  padding: 1rem 1.25rem;
  border-radius: 0.75rem;
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.65);
  max-width: 40rem;
}

.card-head {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin-bottom: 0.75rem;
}

@media (min-width: 600px) {
  .card-head {
    flex-direction: row;
    justify-content: space-between;
    align-items: flex-start;
  }
}

.card h3,
.card h4 {
  margin: 0;
}

.badge {
  font-size: 0.8rem;
  padding: 0.25rem 0.55rem;
  border-radius: 999px;
  background: #e8f0ea;
  white-space: nowrap;
}

.badge[data-level="низкая"] {
  background: #f0e8e8;
}
.badge[data-level="средняя"] {
  background: #f5f0e0;
}
.badge[data-level="высокая"] {
  background: #e0f0e4;
}

.feedback {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-top: 1rem;
}

.feedback .outline {
  margin: 0;
}

.sources ul {
  list-style: none;
  padding: 0;
  margin: 0;
}

.sources li + li {
  margin-top: 0.75rem;
}

.verified-btn {
  margin-top: 0.35rem;
  width: auto;
}

.verified-note {
  margin-top: 0.75rem;
  margin-bottom: 0;
}

.sources a {
  color: var(--app-primary);
  font-weight: 500;
}

.sources a:hover {
  color: var(--app-primary-hover);
}

.actions button {
  margin-bottom: 0;
}

.btn-main {
  flex: 1;
  min-width: 10rem;
}

.feedback button {
  width: auto;
  margin: 0;
}

textarea {
  resize: vertical;
  min-height: 4rem;
}
</style>