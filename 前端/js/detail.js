/* ================= 单词详情页 ================= */
//获取查询词
const params = new URLSearchParams(location.search);
const queryWord = (params.get('word') || '').trim();

// 按来源页设置"返回"目标：wash → 文本清洗（恢复结果）、vocab → 单词本、其他/默认 → 首页
const BACK_TARGETS = {
  wash: '/wash?restore=1',
  vocab: '/vocab',
  home: '/home',
};
document.getElementById('backBtn').href =
  BACK_TARGETS[params.get('from')] || '/home';

if (!queryWord) {
  document.getElementById('card').innerHTML =
    '<div class="status">缺少查询词，请从首页搜索进入</div>';
} else {
  loadWord(queryWord);
}

async function loadWord(word) {
  const card = document.getElementById('card');
  try {
    // 先精确匹配
    let data = await fetchJSON(buildUrl(API.dictionaryExact, { word }));

    // 没结果再模糊匹配
    if (!Array.isArray(data) || data.length === 0) {
      data = await fetchJSON(buildUrl(API.dictionaryFuzzy, { q: word }));
    }

    if (!Array.isArray(data) || data.length === 0) {
      card.innerHTML = `<div class="status">没找到「${escapeHtml(word)}」的释义</div>`;
      return;
    }

    render(data[0]);
  } catch (err) {
    console.error(err);
    card.innerHTML = `<div class="status">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

function render(item) {
  const card = document.getElementById('card');
  const wordText = item.word || '';

  card.innerHTML = `
    <div class="head">
      <div>
        <div class="word-title">${escapeHtml(wordText)}</div>
        ${item.phonetic ? `<div class="phonetic">/${escapeHtml(item.phonetic)}/</div>` : ''}
      </div>
      <button class="save-btn" id="saveBtn">保存到单词本</button>
    </div>
    <div class="meanings">
      ${item.definition ? `
        <div class="meaning-block">
          <h3>英文释义</h3>
          <div class="content">${escapeHtml(item.definition)}</div>
        </div>
      ` : ''}
      ${item.translation ? `
        <div class="meaning-block">
          <h3>中文翻译</h3>
          <div class="content">${escapeHtml(item.translation)}</div>
        </div>
      ` : ''}
    </div>
  `;

  const btn = document.getElementById('saveBtn');
  btn.addEventListener('click', () => saveWord(wordText, btn));
  checkSaved(wordText, btn);
}

async function checkSaved(word, btn) {
  try {
    const data = await fetchJSON(buildUrl(API.wordsCheck, { word }));
    if (data.saved) {
      markSaved(btn, '已在单词本中');
    }
  } catch { /* 静默忽略 */ }
}

async function saveWord(word, btn) {
  btn.disabled = true;
  btn.textContent = '保存中...';
  try {
    await fetchJSON(API.words, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ word }),
    });
    markSaved(btn, '已保存');
  } catch (err) {
    // 409 表示已存在，按已保存处理（判 status，不依赖后端文案）
    if (err.status === 409) {
      markSaved(btn, '已在单词本中');
      return;
    }
    console.error(err);
    btn.disabled = false;
    btn.textContent = '保存失败，重试';
  }
}

function markSaved(btn, text) {
  btn.classList.add('saved');
  btn.textContent = `✓ ${text}`;
  btn.disabled = true;
}
