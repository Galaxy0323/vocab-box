/* ================= 文本清洗页 ================= */

const inputEl = document.getElementById('input');
const washBtn = document.getElementById('washBtn');
const clearBtn = document.getElementById('clearBtn');
const resultEl = document.getElementById('result');

const STORAGE_KEY = 'wash_result';

// 仅"从单词详情返回"（URL 带 restore=1）时恢复上次结果；
// 其他方式进入本页视为新一轮，清掉旧结果
const params = new URLSearchParams(location.search);
const cached = sessionStorage.getItem(STORAGE_KEY);
if (params.get('restore') === '1' && cached) {
  try {
    const { text, data } = JSON.parse(cached);
    inputEl.value = text || '';
    resultEl.style.display = 'block';
    renderResult(data);
  } catch {
    sessionStorage.removeItem(STORAGE_KEY);
  }
} else {
  sessionStorage.removeItem(STORAGE_KEY);
}

washBtn.addEventListener('click', async () => {
  const text = inputEl.value.trim();
  if (!text) {
    inputEl.focus();
    return;
  }

  washBtn.disabled = true;
  washBtn.textContent = '清洗中...';

  try {
    const data = await fetchJSON(API.cleanText, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    resultEl.style.display = 'block';
    renderResult(data);

    // 缓存本次结果，供从详情页返回时恢复（新一轮清洗自然覆盖）
    // sessionStorage 约 5MB 上限，超长文章会导致完整缓存超限：
    // 先存原文+结果，失败则降级为只存单词列表（体积小得多），
    // 这样超长文本下返回仍能恢复结果，只是输入框不再保留原文
    const candidates = [{ text, data }, { text: '', data }];
    let cachedOK = false;
    for (const payload of candidates) {
      try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
        cachedOK = true;
        break;
      } catch { /* 当前负载仍超限，尝试更小的下一档 */ }
    }
    if (!cachedOK) {
      // 完全存不下就清掉旧缓存，避免下次返回时恢复出上一轮的过期结果
      sessionStorage.removeItem(STORAGE_KEY);
      console.warn('[wash] 结果过大，本次无法缓存，返回后将不会恢复');
    }
  } catch (err) {
    resultEl.style.display = 'block';
    resultEl.innerHTML = `<div class="err">清洗失败：${escapeHtml(err.message)}</div>`;
  } finally {
    washBtn.disabled = false;
    washBtn.textContent = '开始清洗';
  }
});

function renderResult(data) {
  const words = Array.isArray(data && data.words) ? data.words : [];
  const total = Number(data && data.total) || words.length;

  if (total === 0) {
    resultEl.innerHTML = '<div class="err">没提取到任何英文单词</div>';
    return;
  }

  const tags = words
    .map(w => `<span class="word-tag">${escapeHtml(w)}</span>`)
    .join('');

  resultEl.innerHTML = `
    <h3>提取到 <b>${total}</b> 个唯一单词
      <span class="word-count">（点击单词可查看释义）</span>
    </h3>
    <div class="word-tags">${tags}</div>
  `;

  resultEl.querySelectorAll('.word-tag').forEach(tag => {
    tag.addEventListener('click', () => goDetail(tag.textContent, 'wash'));
  });
}

clearBtn.addEventListener('click', () => {
  inputEl.value = '';
  resultEl.style.display = 'none';
  sessionStorage.removeItem(STORAGE_KEY);
  inputEl.focus();
});
