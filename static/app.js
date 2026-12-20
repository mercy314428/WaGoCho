/* Frontend controller for 和語帳 (JLPT N5-N1 FSRS Vocab WebUI) */

const state = {
  queue: [],
  currentIndex: 0,
  isFlipped: false,
  cardStartTime: 0,
  showFurigana: true,
  autoPlayAudio: false,
  vocabPage: 1,
  currentAudio: null,
};

const SMALL_KANA = new Set(["ゃ", "ゅ", "ょ", "ぁ", "ぃ", "ぅ", "ぇ", "ぉ", "ャ", "ュ", "ョ", "ァ", "ィ", "ゥ", "ェ", "ォ"]);

function splitMorae(reading) {
  const morae = [];
  for (const ch of reading || "") {
    if (SMALL_KANA.has(ch) && morae.length > 0) {
      morae[morae.length - 1] += ch;
    } else {
      morae.push(ch);
    }
  }
  return morae;
}

function renderPitchSVG(reading, pitchStr) {
  if (!pitchStr) return `<span class="muted">重音：暫無標註</span>`;
  const primary = String(pitchStr).split(",")[0].trim();
  const accent = parseInt(primary, 10);
  if (Number.isNaN(accent)) return `<span class="muted">重音：${pitchStr}</span>`;

  const morae = splitMorae(reading);
  if (morae.length === 0) return "";

  // Pitch pattern: H=1, L=0
  const levels = [];
  for (let i = 0; i < morae.length; i++) {
    if (accent === 0) {
      levels.push(i === 0 ? 0 : 1);
    } else if (accent === 1) {
      levels.push(i === 0 ? 1 : 0);
    } else {
      if (i === 0) levels.push(0);
      else if (i < accent) levels.push(1);
      else levels.push(0);
    }
  }
  // Following particle level
  const particleLevel = accent === 0 ? 1 : (accent >= morae.length ? 0 : 0);

  const step = 30;
  const padX = 18;
  const totalNodes = morae.length + 1;
  const width = padX * 2 + (totalNodes - 1) * step;
  const yHigh = 14;
  const yLow = 34;

  const pts = levels.map((lv, idx) => ({
    x: padX + idx * step,
    y: lv === 1 ? yHigh : yLow,
    label: morae[idx],
  }));
  pts.push({
    x: padX + morae.length * step,
    y: particleLevel === 1 ? yHigh : yLow,
    label: "が",
    isParticle: true,
  });

  const polyline = pts.map((p) => `${p.x},${p.y}`).join(" ");
  const circles = pts
    .map((p) =>
      p.isParticle
        ? `<circle cx="${p.x}" cy="${p.y}" r="4.5" fill="var(--surface)" stroke="var(--primary)" stroke-width="2" />`
        : `<circle cx="${p.x}" cy="${p.y}" r="4.5" fill="var(--primary)" />`
    )
    .join("");
  const labels = pts
    .map(
      (p) =>
        `<text x="${p.x}" y="54" text-anchor="middle" font-size="12" fill="${
          p.isParticle ? "var(--muted)" : "var(--text)"
        }">${p.label}</text>`
    )
    .join("");

  const typeName =
    accent === 0
      ? "平板型"
      : accent === 1
      ? "頭高型"
      : accent === morae.length
      ? "尾高型"
      : "中高型";

  return `
    <svg width="${width}" height="62" viewBox="0 0 ${width} 62">
      <polyline fill="none" stroke="var(--primary)" stroke-width="2.2" points="${polyline}" />
      ${circles}
      ${labels}
    </svg>
    <span class="muted">重音核 [${primary}] · ${typeName}</span>
  `;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function playAudio(text) {
  if (!text) return;
  if (state.currentAudio) {
    state.currentAudio.pause();
    state.currentAudio = null;
  }
  const url = `/api/tts?text=${encodeURIComponent(text)}`;
  const audio = new Audio(url);
  state.currentAudio = audio;
  audio.play().catch(() => {
    // Fallback to browser Web Speech API
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = "ja-JP";
      window.speechSynthesis.speak(utter);
    }
  });
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

/* Navigation */
function switchTab(tabName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "stories") loadStories();
  if (tabName === "vocab") loadVocabList(1);
  if (tabName === "stats") loadStats();
  if (tabName === "settings") loadSettings();
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

/* Theme */
const themeBtn = document.getElementById("theme-toggle");
if (localStorage.getItem("theme") === "dark") document.body.classList.add("dark");
themeBtn.addEventListener("click", () => {
  document.body.classList.toggle("dark");
  localStorage.setItem("theme", document.body.classList.contains("dark") ? "dark" : "light");
});

/* Study Queue & Card Rendering */
async function loadStudyQueue() {
  const data = await api("/api/study/queue");
  document.getElementById("stat-due").textContent = data.due_count;
  document.getElementById("stat-new-rem").textContent = data.new_remaining;
  document.getElementById("stat-new-done").textContent = data.new_studied_today;

  state.queue = data.cards || [];
  state.currentIndex = 0;
  renderCurrentCard();
}

function renderGrammarTable(conj, tableEl) {
  const tbody = tableEl.querySelector("tbody");
  if (!conj || !conj.conjugatable) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted">${escapeHtml(conj?.grammar_type || "此詞為無活用詞")}</td></tr>`;
    return;
  }
  tbody.innerHTML = conj.forms
    .map(
      (f) => `
      <tr class="${f.is_onbin ? "row-onbin" : ""}">
        <td>${escapeHtml(f.name)}</td>
        <td>${escapeHtml(f.form)}</td>
        <td>${escapeHtml(f.reading)}</td>
        <td class="muted">${escapeHtml(f.connections)}</td>
      </tr>
    `
    )
    .join("");
}

function renderCurrentCard() {
  const emptyEl = document.getElementById("study-empty");
  const cardEl = document.getElementById("flashcard");

  if (state.currentIndex >= state.queue.length) {
    cardEl.classList.add("hidden");
    emptyEl.classList.remove("hidden");
    return;
  }

  emptyEl.classList.add("hidden");
  cardEl.classList.remove("hidden");
  state.isFlipped = false;
  state.cardStartTime = Date.now();

  const card = state.queue[state.currentIndex];
  document.getElementById("card-jlpt").textContent = `N${card.jlpt_level}`;
  document.getElementById("card-pos").textContent = card.pos;

  const onbinBadge = document.getElementById("card-onbin-badge");
  if (card.conjugation?.onbin_type && card.conjugation.onbin_type !== "無音便") {
    onbinBadge.textContent = card.conjugation.onbin_type;
    onbinBadge.classList.remove("hidden");
  } else {
    onbinBadge.classList.add("hidden");
  }

  document.getElementById("btn-star-word").textContent = card.is_starred ? "★" : "☆";
  document.getElementById("card-word").textContent = card.word;

  const readingEl = document.getElementById("card-reading");
  readingEl.textContent = card.reading === card.word ? "" : card.reading;
  readingEl.classList.toggle("masked", !state.showFurigana);

  document.getElementById("card-pitch-box").innerHTML = renderPitchSVG(card.reading, card.pitch_accent);

  document.getElementById("card-reveal-wrap").classList.remove("hidden");
  document.getElementById("card-back").classList.add("hidden");

  // Populate back
  document.getElementById("card-meaning").textContent = card.meaning_zh;

  const exContainer = document.getElementById("card-examples");
  if (card.examples && card.examples.length > 0) {
    exContainer.innerHTML = card.examples
      .map(
        (ex) => `
      <div class="example-item">
        <div>
          <div class="example-ja">${escapeHtml(ex.ja)}</div>
          <div class="example-tr">${escapeHtml(ex.zh || ex.en || "")}</div>
        </div>
        <button class="icon-btn" onclick="playAudio('${escapeHtml(ex.ja).replace(/'/g, "\\'")}')">🔊</button>
      </div>
    `
      )
      .join("");
  } else {
    exContainer.innerHTML = `<div class="muted">尚無例句</div>`;
  }

  document.getElementById("card-grammar-type").textContent = card.conjugation?.grammar_type || "";
  const onbinNoteEl = document.getElementById("card-onbin-note");
  if (card.conjugation?.onbin_note) {
    onbinNoteEl.textContent = card.conjugation.onbin_note;
    onbinNoteEl.classList.remove("hidden");
  } else {
    onbinNoteEl.classList.add("hidden");
  }
  renderGrammarTable(card.conjugation, document.getElementById("card-grammar-table"));

  // Mnemonic & Notes
  renderMnemonicView(card);

  // Interval previews
  for (let r = 1; r <= 4; r++) {
    const p = card.rating_previews?.[r];
    document.getElementById(`int-${r}`).textContent = p ? p.interval : "-";
  }

  if (state.autoPlayAudio) {
    playAudio(card.reading || card.word);
  }
}

function renderMnemonicView(card) {
  const view = document.getElementById("card-mnemonic-view");
  const edit = document.getElementById("card-mnemonic-edit");
  edit.classList.add("hidden");
  view.classList.remove("hidden");

  const parts = [];
  if (card.mnemonic) parts.push(card.mnemonic);
  if (card.notes) parts.push(`【筆記】${card.notes}`);
  view.textContent = parts.length ? parts.join("\n\n") : "尚未建立邪修記憶法，點擊上方「✨ 生成記憶法」或「✏️ 編輯」自己寫一個！";
}

function flipCard() {
  if (state.currentIndex >= state.queue.length || state.isFlipped) return;
  state.isFlipped = true;
  document.getElementById("card-reveal-wrap").classList.add("hidden");
  document.getElementById("card-back").classList.remove("hidden");
  document.getElementById("card-reading").classList.remove("masked");
}

async function submitRating(rating) {
  if (state.currentIndex >= state.queue.length) return;
  const card = state.queue[state.currentIndex];
  const duration = Date.now() - state.cardStartTime;
  await api("/api/study/review", {
    method: "POST",
    body: JSON.stringify({ vocab_id: card.id, rating, duration_ms: duration }),
  });

  // If "Again" (1), re-queue card at the end of current session so user drills it again
  if (rating === 1) {
    const updated = await api(`/api/vocab/${card.id}`);
    state.queue.push(updated);
  }

  state.currentIndex += 1;
  renderCurrentCard();
}

document.getElementById("btn-flip").addEventListener("click", flipCard);
document.querySelector(".card-front").addEventListener("click", (e) => {
  if (!state.isFlipped && !e.target.closest("button")) {
    flipCard();
  }
});
document.getElementById("btn-reload-queue").addEventListener("click", loadStudyQueue);
document.getElementById("btn-play-word").addEventListener("click", () => {
  const c = state.queue[state.currentIndex];
  if (c) playAudio(c.reading || c.word);
});
document.getElementById("btn-star-word").addEventListener("click", async () => {
  const c = state.queue[state.currentIndex];
  if (!c) return;
  const res = await api(`/api/vocab/${c.id}/star`, { method: "POST" });
  c.is_starred = res.is_starred;
  document.getElementById("btn-star-word").textContent = c.is_starred ? "★" : "☆";
});
document.getElementById("btn-master-word").addEventListener("click", async () => {
  const c = state.queue[state.currentIndex];
  if (!c) return;
  await api(`/api/vocab/${c.id}/master`, { method: "POST" });
  state.currentIndex += 1;
  renderCurrentCard();
});

document.querySelectorAll(".rate-btn").forEach((btn) => {
  btn.addEventListener("click", () => submitRating(Number(btn.dataset.rating)));
});

document.getElementById("toggle-furigana").addEventListener("change", (e) => {
  state.showFurigana = e.target.checked;
  if (!state.isFlipped) {
    document.getElementById("card-reading").classList.toggle("masked", !state.showFurigana);
  }
});

document.getElementById("btn-gen-mnemonic").addEventListener("click", async () => {
  const c = state.queue[state.currentIndex];
  if (!c) return;
  const res = await api(`/api/vocab/${c.id}/mnemonic/generate`, {
    method: "POST",
    body: JSON.stringify({ force: true }),
  });
  c.mnemonic = res.mnemonic;
  c.mnemonic_type = res.mnemonic_type;
  renderMnemonicView(c);
  if (res.llm_error) {
    alert(`AI 生成失敗，已改用離線規則：\n${res.llm_error}`);
  }
});

document.getElementById("btn-edit-mnemonic").addEventListener("click", () => {
  const c = state.queue[state.currentIndex];
  if (!c) return;
  document.getElementById("input-mnemonic").value = c.mnemonic || "";
  document.getElementById("input-notes").value = c.notes || "";
  document.getElementById("card-mnemonic-view").classList.add("hidden");
  document.getElementById("card-mnemonic-edit").classList.remove("hidden");
});

document.getElementById("btn-cancel-mnemonic").addEventListener("click", () => {
  const c = state.queue[state.currentIndex];
  if (c) renderMnemonicView(c);
});

document.getElementById("btn-save-mnemonic").addEventListener("click", async () => {
  const c = state.queue[state.currentIndex];
  if (!c) return;
  const mnemonic = document.getElementById("input-mnemonic").value;
  const notes = document.getElementById("input-notes").value;
  await api(`/api/vocab/${c.id}/notes`, {
    method: "POST",
    body: JSON.stringify({ mnemonic, notes }),
  });
  c.mnemonic = mnemonic;
  c.notes = notes;
  renderMnemonicView(c);
});

/* Keyboard Shortcuts */
document.addEventListener("keydown", (e) => {
  const studyActive = document.getElementById("tab-study").classList.contains("active");
  if (!studyActive) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;

  if (e.code === "Space") {
    e.preventDefault();
    flipCard();
  } else if (e.key === "r" || e.key === "R") {
    const c = state.queue[state.currentIndex];
    if (c) playAudio(c.reading || c.word);
  } else if (e.key === "f" || e.key === "F") {
    const cb = document.getElementById("toggle-furigana");
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event("change"));
  } else if (state.isFlipped && ["1", "2", "3", "4"].includes(e.key)) {
    submitRating(Number(e.key));
  }
});

/* Stories Tab */
function renderStoryTokens(tokens, fallbackText) {
  if (!tokens || tokens.length === 0) return escapeHtml(fallbackText);
  return tokens
    .map((t) => {
      if (t.vocab_id) {
        return `<span class="story-token-link" onclick="openVocabModal(${t.vocab_id})" title="${escapeHtml(t.reading)} · N${t.jlpt_level}">${escapeHtml(t.text)}</span>`;
      }
      return escapeHtml(t.text);
    })
    .join("");
}

async function loadStories() {
  const data = await api("/api/stories");
  const list = document.getElementById("stories-list");
  if (!data.items.length) {
    list.innerHTML = `<div class="empty-state"><p>還沒有故事，點擊右上角「✨ 生成新故事」來把單字串成故事！</p></div>`;
    return;
  }
  list.innerHTML = data.items
    .map(
      (s) => `
    <div class="story-card">
      <div class="story-head">
        <div>
          <span class="badge badge-jlpt">N${s.jlpt_level}</span>
          <span class="story-title">${escapeHtml(s.title)}</span>
        </div>
        <button class="icon-btn" onclick="playAudio(\`${escapeHtml(s.content_ja).replace(/`/g, "")}\`)">🔊 朗讀故事</button>
      </div>
      <div class="story-ja">${renderStoryTokens(s.tokens, s.content_ja)}</div>
      <div class="story-zh">${escapeHtml(s.content_zh)}</div>
    </div>
  `
    )
    .join("");
}

document.getElementById("btn-gen-story").addEventListener("click", async () => {
  const mode = document.getElementById("story-mode").value;
  const max_level = Number(document.getElementById("story-level").value);
  const btn = document.getElementById("btn-gen-story");
  btn.disabled = true;
  btn.textContent = "生成中...";
  try {
    const story = await api("/api/stories/generate", {
      method: "POST",
      body: JSON.stringify({ mode, max_level, count: 6 }),
    });
    await loadStories();
    if (story.llm_error) {
      alert(`AI 生成故事失敗，已改用離線模式：\n${story.llm_error}`);
    }
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "✨ 生成新故事";
  }
});

/* Dictionary Tab */
async function loadVocabList(page = 1) {
  state.vocabPage = page;
  const q = document.getElementById("search-q").value;
  const level = document.getElementById("filter-level").value;
  const pos_code = document.getElementById("filter-pos").value;
  const status = document.getElementById("filter-status").value;

  const params = new URLSearchParams({ q, level, pos_code, status, page: String(page), per_page: "24" });
  const data = await api(`/api/vocab?${params}`);

  document.getElementById("vocab-total").textContent = `共找到 ${data.total} 個單字`;
  const grid = document.getElementById("vocab-grid");
  grid.innerHTML = data.items
    .map(
      (v) => `
    <div class="vocab-mini" onclick="openVocabModal(${v.id})">
      <div class="vocab-mini-top">
        <span class="vocab-mini-word">${escapeHtml(v.word)}</span>
        <span class="badge badge-jlpt">N${v.jlpt_level}</span>
      </div>
      <div class="vocab-mini-read">${escapeHtml(v.reading)} · ${escapeHtml(v.pos)}</div>
      <div class="vocab-mini-mean">${escapeHtml(v.meaning_zh)}</div>
    </div>
  `
    )
    .join("");

  const totalPages = Math.max(1, Math.ceil(data.total / data.per_page));
  document.getElementById("vocab-pagination").innerHTML = `
    <button class="btn btn-sm btn-ghost" ${page <= 1 ? "disabled" : ""} onclick="loadVocabList(${page - 1})">上一頁</button>
    <span class="muted">第 ${page} / ${totalPages} 頁</span>
    <button class="btn btn-sm btn-ghost" ${page >= totalPages ? "disabled" : ""} onclick="loadVocabList(${page + 1})">下一頁</button>
  `;
}

let searchTimer = null;
document.getElementById("search-q").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => loadVocabList(1), 250);
});
["filter-level", "filter-pos", "filter-status"].forEach((id) => {
  document.getElementById(id).addEventListener("change", () => loadVocabList(1));
});

/* Vocab Detail Modal */
async function openVocabModal(vocabId) {
  const v = await api(`/api/vocab/${vocabId}`);
  const body = document.getElementById("modal-body");

  const exHtml = (v.examples || [])
    .map(
      (ex) => `
      <div class="example-item">
        <div>
          <div class="example-ja">${escapeHtml(ex.ja)}</div>
          <div class="example-tr">${escapeHtml(ex.zh || ex.en || "")}</div>
        </div>
        <button class="icon-btn" onclick="playAudio('${escapeHtml(ex.ja).replace(/'/g, "\\'")}')">🔊</button>
      </div>
    `
    )
    .join("");

  body.innerHTML = `
    <div class="card-badges mb-2">
      <span class="badge badge-jlpt">N${v.jlpt_level}</span>
      <span class="badge badge-pos">${escapeHtml(v.pos)}</span>
      ${v.conjugation?.onbin_type ? `<span class="badge badge-onbin">${escapeHtml(v.conjugation.onbin_type)}</span>` : ""}
    </div>
    <div style="display:flex;align-items:center;gap:0.75rem;flex-wrap:wrap;">
      <span class="word-display" style="font-size:2.2rem;">${escapeHtml(v.word)}</span>
      <span class="reading-display">${escapeHtml(v.reading)}</span>
      <button class="icon-btn" onclick="playAudio('${escapeHtml(v.reading || v.word).replace(/'/g, "\\'")}')">🔊</button>
      <button class="btn btn-sm btn-primary" onclick="queueWordFromModal(${v.id})">加入 / 標記複習</button>
    </div>
    <div class="pitch-box">${renderPitchSVG(v.reading, v.pitch_accent)}</div>
    <div class="section-block" style="margin-top:1rem;">
      <div class="section-title">釋義</div>
      <div class="meaning-text">${escapeHtml(v.meaning_zh)}</div>
    </div>
    ${exHtml ? `<div class="section-block" style="margin-top:0.75rem;"><div class="section-title">例句</div><div class="examples-list">${exHtml}</div></div>` : ""}
    <div class="section-block" style="margin-top:0.75rem;">
      <div class="section-title">學校語法六大活用 <span class="grammar-type-tag">${escapeHtml(v.conjugation?.grammar_type || "")}</span></div>
      ${v.conjugation?.onbin_note ? `<div class="onbin-note">${escapeHtml(v.conjugation.onbin_note)}</div>` : ""}
      <div class="table-wrap"><table class="grammar-table" id="modal-grammar-table"><thead><tr><th>活用形</th><th>變化</th><th>讀音</th><th>接續</th></tr></thead><tbody></tbody></table></div>
    </div>
    <div class="section-block" style="margin-top:0.75rem;">
      <div class="section-title-row">
        <span class="section-title">邪修記憶法</span>
        <button class="btn btn-sm btn-ghost" onclick="genMnemonicInModal(${v.id})">✨ 生成</button>
      </div>
      <div class="mnemonic-box" id="modal-mnemonic-box">${escapeHtml(v.mnemonic || "尚未生成")}</div>
    </div>
  `;
  renderGrammarTable(v.conjugation, document.getElementById("modal-grammar-table"));
  document.getElementById("vocab-modal").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("vocab-modal").classList.add("hidden");
}

async function queueWordFromModal(vocabId) {
  await api("/api/study/review", {
    method: "POST",
    body: JSON.stringify({ vocab_id: vocabId, rating: 1 }),
  });
  alert("已加入近期 FSRS 複習排程！");
}

async function genMnemonicInModal(vocabId) {
  const res = await api(`/api/vocab/${vocabId}/mnemonic/generate`, {
    method: "POST",
    body: JSON.stringify({ force: true }),
  });
  document.getElementById("modal-mnemonic-box").textContent = res.mnemonic;
}

/* Stats Tab */
async function loadStats() {
  const data = await api("/api/stats");
  document.getElementById("stats-streak").textContent = `${data.streak} 天`;
  document.getElementById("stats-today").textContent = data.reviews_today;

  document.getElementById("stats-levels").innerHTML = data.levels
    .map((lv) => {
      const pct = lv.total ? Math.round((lv.started / lv.total) * 100) : 0;
      return `
      <div class="lv-row">
        <strong>N${lv.level}</strong>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
        <span class="muted">${lv.started} / ${lv.total}（熟 ${lv.mastered}）</span>
      </div>`;
    })
    .join("");

  const maxCnt = Math.max(1, ...data.daily_history.map((d) => d.count));
  document.getElementById("stats-chart").innerHTML = data.daily_history
    .map((d) => {
      const h = Math.round((d.count / maxCnt) * 100);
      return `
      <div class="bar-col">
        <span class="bar-lbl">${d.count}</span>
        <div class="bar-fill" style="height:${h}%"></div>
        <span class="bar-lbl">${d.date}</span>
      </div>`;
    })
    .join("");

  document.getElementById("stats-lapsed").innerHTML = data.top_lapsed.length
    ? data.top_lapsed
        .map(
          (w) => `
      <div class="lapsed-item" onclick="openVocabModal(${w.id})">
        <span><strong>${escapeHtml(w.word)}</strong>（${escapeHtml(w.reading)}）· N${w.jlpt_level}</span>
        <span class="muted">錯 ${w.lapses} 次</span>
      </div>`
        )
        .join("")
    : `<div class="muted">目前沒有錯題記錄，繼續保持！</div>`;
}

/* Settings Tab */
async function loadSettings() {
  const s = await api("/api/settings");
  state.autoPlayAudio = s.auto_play_audio;
  document.querySelectorAll("#settings-levels input").forEach((cb) => {
    cb.checked = s.active_levels.includes(Number(cb.value));
  });
  document.getElementById("set-daily-limit").value = s.daily_new_limit;
  document.getElementById("set-retention").value = s.desired_retention;
  document.getElementById("set-auto-audio").checked = s.auto_play_audio;
  document.getElementById("set-llm-provider").value = s.llm_provider;
  document.getElementById("set-llm-model").value = s.llm_model;
  document.getElementById("set-llm-key").value = s.llm_api_key;
  document.getElementById("set-llm-url").value = s.llm_base_url;
  try {
    const net = await api("/api/network-info");
    document.getElementById("mobile-url-box").textContent = net.mobile_url;
  } catch {
    document.getElementById("mobile-url-box").textContent = "無法取得區網 IP";
  }
}

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const active_levels = Array.from(document.querySelectorAll("#settings-levels input:checked")).map((cb) =>
    Number(cb.value)
  );
  const payload = {
    active_levels: active_levels.length ? active_levels : [5],
    daily_new_limit: Number(document.getElementById("set-daily-limit").value),
    desired_retention: Number(document.getElementById("set-retention").value),
    auto_play_audio: document.getElementById("set-auto-audio").checked,
    llm_provider: document.getElementById("set-llm-provider").value,
    llm_model: document.getElementById("set-llm-model").value,
    llm_api_key: document.getElementById("set-llm-key").value,
    llm_base_url: document.getElementById("set-llm-url").value,
  };
  await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
  state.autoPlayAudio = payload.auto_play_audio;
  const msg = document.getElementById("settings-saved-msg");
  msg.classList.remove("hidden");
  setTimeout(() => msg.classList.add("hidden"), 2500);
});

document.getElementById("btn-test-llm").addEventListener("click", async () => {
  const out = document.getElementById("llm-test-msg");
  out.classList.remove("hidden");
  out.style.color = "var(--muted)";
  out.textContent = "測試連線中...";
  try {
    const res = await api("/api/settings/test-llm", {
      method: "POST",
      body: JSON.stringify({
        llm_provider: document.getElementById("set-llm-provider").value,
        llm_model: document.getElementById("set-llm-model").value,
        llm_api_key: document.getElementById("set-llm-key").value,
        llm_base_url: document.getElementById("set-llm-url").value,
      }),
    });
    out.style.color = res.ok ? "var(--success)" : "var(--danger)";
    out.textContent = res.message;
  } catch (err) {
    out.style.color = "var(--danger)";
    out.textContent = err.message;
  }
});

/* Init */
(async function init() {
  await loadSettings();
  await loadStudyQueue();
})();
