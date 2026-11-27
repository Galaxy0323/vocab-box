/* ================= 首页：双搜索框 + 联想 + 入口 ================= */

const DEBOUNCE_MS = 150;

/* ---------- 渲染 ---------- */

function showTip(box, text) {
  box.innerHTML = `<div class="suggestion-empty">${escapeHtml(text)}</div>`;
  box.classList.add('active');
}

function renderSuggestions(box, list) {
  box.innerHTML = '';
  box.classList.add('active');

  if (!Array.isArray(list) || list.length === 0) {
    box.innerHTML = '<div class="suggestion-empty">没找到相关单词</div>';
    return;
  }

  list.forEach(item => {
    const div = document.createElement('div');
    div.className = 'suggestion-item';
    div.innerHTML = `
      <span class="s-word">${escapeHtml(item.word)}</span>
      <span class="s-phonetic">${escapeHtml(item.phonetic)}</span>
      ${item.translation ? `<span class="s-translation">${escapeHtml(item.translation)}</span>` : ''}
    `;
    div.addEventListener('click', () => goDetail((item.word || '').trim(), 'home'));
    box.appendChild(div);
  });
}

function renderAISuggestions(box, items, query) {
  box.innerHTML = '';
  box.classList.add('active');

  const header = document.createElement('div');
  header.className = 'ai-header';
  header.innerHTML = `由"${escapeHtml(query)}" 查询以下单词`
  box.appendChild(header);

  items.forEach(item => {
    const div = document.createElement('div');
    div.className = 'suggestion-item';
    div.innerHTML = `
      <span class="s-word">${escapeHtml(item.word)}</span>
      <span class="ai-badge ${item.in_dict ? 'ok' : 'miss'}">${item.in_dict ? '词库中' : '不在词库'}</span>
      ${item.reason ? `<div class="ai-reason">${escapeHtml(item.reason)}</div>` : ''}
    `;
    div.addEventListener('click', () => goDetail((item.word || '').trim(), 'home'));
    box.appendChild(div);
  });
}

function hideBox(box) {
  box.classList.remove('active');
}

/* ---------- AI 查词 ---------- */

async function tryAISearch(query) {
  try {
    const data = await fetchJSON(API.dictionaryAI, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, count: 6 }),
    });
    return Array.isArray(data) && data.length ? data : null;
  } catch {
    return null;
  }
}

/* ---------- 主动搜索（回车 / 点击搜索图标）---------- */

// 英文：回车直接模糊纠错（soundex + 相似度），查不到再用 AI 兜底
// 联想下拉已是前缀查词；回车意味着下拉里没有想要的词，需要纠错
async function submitEnglish(inputEl, boxEl) {
  const q = inputEl.value.trim();
  if (!q) {
    inputEl.focus();
    return;
  }

  showTip(boxEl, '搜索中...');
  try {
    let data = await fetchJSON(buildUrl(API.dictionaryFuzzy, { q }));

    if (!Array.isArray(data) || data.length === 0) {
      const ai = await tryAISearch(q);
      if (ai) {
        renderAISuggestions(boxEl, ai, q);
        return;
      }
    }

    renderSuggestions(boxEl, data);
  } catch (err) {
    showTip(boxEl, `搜索失败：${err.message}`);
  }
}

// 中文：直接调用 AI 查词，AI 不可用时回退到词库中文匹配
async function submitChinese(inputEl, boxEl) {
  const q = inputEl.value.trim();
  if (!q) {
    inputEl.focus();
    return;
  }

  showTip(boxEl, 'AI 正在理解你的描述...');

  const ai = await tryAISearch(q);
  if (ai) {
    renderAISuggestions(boxEl, ai, q);
    return;
  }

  try {
    const data = await fetchJSON(buildUrl(API.dictionaryZh, { q }));
    renderSuggestions(boxEl, data);
  } catch (err) {
    showTip(boxEl, `搜索失败：${err.message}`);
  }
}

/* ---------- 输入联想 ---------- */

function bindSearch(inputEl, boxEl, iconEl, typingUrl, submit, emptyTip) {
  let timer = null;
  let abortCtrl = null;

  inputEl.addEventListener('input', () => {
    const q = inputEl.value.trim();
    clearTimeout(timer);

    if (!q) {
      hideBox(boxEl);
      return;
    }

    timer = setTimeout(async () => {
      if (abortCtrl) abortCtrl.abort();
      abortCtrl = new AbortController();
      const signal = abortCtrl.signal;

      try {
        const data = await fetchJSON(buildUrl(typingUrl, { q }), { signal });
        // 词库无结果时不断言"没找到"，回车还有纠错/AI 兜底
        if (!Array.isArray(data) || data.length === 0) {
          showTip(boxEl, emptyTip);
          return;
        }
        renderSuggestions(boxEl, data);
      } catch (err) {
        if (err.name !== 'AbortError') console.error('搜索失败:', err);
      }
    }, DEBOUNCE_MS);
  });

  inputEl.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    clearTimeout(timer);
    submit();
  });

  iconEl.addEventListener('click', () => {
    clearTimeout(timer);
    submit();
    inputEl.focus();
  });

  // 失焦延迟隐藏；mousedown 阻止失焦保证下拉可点击
  inputEl.addEventListener('blur', () => setTimeout(() => hideBox(boxEl), 200));
  boxEl.addEventListener('mousedown', e => e.preventDefault());
}

/* ---------- 初始化 ---------- */

const inputEn = document.getElementById('inputEn');
const boxEn = document.getElementById('suggestionsEn');
const inputCh = document.getElementById('inputCh');
const boxCh = document.getElementById('suggestionsCh');

bindSearch(
  inputEn,
  boxEn,
  document.getElementById('searchBtnEn'),
  API.dictionaryEn,
  () => submitEnglish(inputEn, boxEn),
  '词库未收录，回车/点击搜索图标智能查询'
);

bindSearch(
  inputCh,
  boxCh,
  document.getElementById('searchBtnCh'),
  API.dictionaryZh,
  () => submitChinese(inputCh, boxCh),
  `词库未收录，回车/点击搜索图标智能查询`
);

document.addEventListener('click', e => {
  if (!boxEn.contains(e.target) && e.target !== inputEn && e.target !== document.getElementById('searchBtnEn')) hideBox(boxEn);
  if (!boxCh.contains(e.target) && e.target !== inputCh && e.target !== document.getElementById('searchBtnCh')) hideBox(boxCh);
});

document.getElementById('wordNoteBtn').addEventListener('click', () => {
  location.href = '/static/vocab.html';
});

document.getElementById('textWashBtn').addEventListener('click', () => {
  location.href = '/static/wash.html';
});
