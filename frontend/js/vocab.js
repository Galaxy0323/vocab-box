/* ================= 单词本页 ================= */

let allWords = [];
let selectMode = false;
let longPressFired = false;

let cardEl = null;
let contentEl = null;
let selectAllEl = null;
let selCountEl = null;
let batchBtn = null;
let itemChecks = [];

/* ---------- 选择模式 ---------- */

function enterSelectMode() {
  selectMode = true;
  cardEl.classList.add('select-mode');
}

function exitSelectMode() {
  selectMode = false;
  cardEl.classList.remove('select-mode');
  itemChecks.forEach(cb => { cb.checked = false; });
  updateSelection();
}

function updateSelection() {
  if (!selectAllEl) return;
  const checked = itemChecks.filter(cb => cb.checked);
  selCountEl.textContent = checked.length;
  batchBtn.disabled = checked.length === 0;
  selectAllEl.checked = itemChecks.length > 0 && checked.length === itemChecks.length;
}

/* ---------- 长按 / 右键 ---------- */

function setupLongPress(el, onLongPress) {
  let timer = null;

  const start = () => {
    longPressFired = false;
    clearTimeout(timer);
    timer = setTimeout(() => {
      longPressFired = true;
      onLongPress();
    }, 500);
  };
  const cancel = () => clearTimeout(timer);

  el.addEventListener('mousedown', start);
  el.addEventListener('touchstart', start, { passive: true });
  ['mouseup', 'mouseleave', 'touchend', 'touchcancel', 'touchmove']
    .forEach(evt => el.addEventListener(evt, cancel));

  el.addEventListener('contextmenu', e => {
    e.preventDefault();
    cancel();
    longPressFired = true;
    onLongPress();
  });
}

/* ---------- 渲染 ---------- */

async function loadAll() {
  contentEl.innerHTML = '<div class="empty">加载中...</div>';

  try {
    const data = await fetchJSON(API.words);
    allWords = Array.isArray(data) ? data : [];

    document.getElementById('count').textContent = `(${allWords.length})`;

    if (allWords.length === 0) {
      contentEl.innerHTML = `
        <div class="empty">
          还没有保存的单词<br><br>
          <a href="/home" class="back-btn" style="font-size:0.9em;padding:0.5em 1.2em;">去首页搜索</a>
        </div>`;
      return;
    }

    renderList();
  } catch (err) {
    contentEl.innerHTML = `<div class="err">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

function renderList() {
  contentEl.innerHTML = `
    <div class="toolbar">
      <label class="select-all">
      <input type="checkbox" id="selectAll" class="w-check">
      全选
      </label>
      <div class="sel-actions">
        <span class="sel-info">已选 <b id="selCount">0</b> 个</span>
        <button class="batch-btn" id="batchBtn" disabled>批量删除</button>
        <button class="exit-btn" id="exitBtn">退出</button>
      </div>
    </div>
    <ul class="word-list">
      ${allWords.map(w => `
        <li class="word-item" data-word="${escapeHtml(w.word)}" data-id="${w.id}">
          <input type="checkbox" class="w-check item-check" data-id="${w.id}">
          <span class="w-word">${escapeHtml(w.word)}</span>
          ${w.phonetic ? `<span class="w-ph">/${escapeHtml(w.phonetic)}/</span>` : ''}
          <button class="w-del" data-id="${w.id}">删除</button>
        </li>`).join('')}
    </ul>
    <div class="tip">长按或右键单词进入管理模式（Esc 或"退出"按钮退出）</div>
  `;

  // 重新缓存 DOM 引用
  selectAllEl = document.getElementById('selectAll');
  selCountEl = document.getElementById('selCount');
  batchBtn = document.getElementById('batchBtn');
  itemChecks = [...contentEl.querySelectorAll('.item-check')];

  contentEl.querySelectorAll('.word-item').forEach(li => {
    const enterSelect = () => {
      enterSelectMode();
      const cb = li.querySelector('.item-check');
      if (cb) cb.checked = true;
      updateSelection();
    };

    setupLongPress(li, enterSelect);

    li.addEventListener('click', e => {
      // 长按刚触发时，忽略随后产生的 click
      if (longPressFired) {
        longPressFired = false;
        return;
      }
      if (e.target.classList.contains('w-del') || e.target.classList.contains('w-check')) return;

      if (selectMode) {
        const cb = li.querySelector('.item-check');
        if (cb) {
          cb.checked = !cb.checked;
          updateSelection();
        }
        return;
      }

      goDetail(li.dataset.word, 'vocab');
    });
  });

  // 手机端无 Esc，提供"退出"按钮退出管理模式
  document.getElementById('exitBtn').addEventListener('click', exitSelectMode);

  selectAllEl.addEventListener('change', () => {
    itemChecks.forEach(cb => { cb.checked = selectAllEl.checked; });
    updateSelection();
  });

  itemChecks.forEach(cb => cb.addEventListener('change', updateSelection));

  batchBtn.addEventListener('click', async () => {
    const ids = itemChecks
      .filter(cb => cb.checked)
      .map(cb => parseInt(cb.dataset.id, 10));

    if (!ids.length) return;
    if (!confirm(`确定删除选中的 ${ids.length} 个单词？`)) return;

    try {
      await fetchJSON(API.words, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids }),
      });
      exitSelectMode();
      loadAll();
    } catch (err) {
      alert('批量删除失败：' + err.message);
    }
  });

  contentEl.querySelectorAll('.w-del').forEach(btn => {
    btn.addEventListener('click', async e => {
      e.stopPropagation();
      if (!confirm('确定从单词本删除这个单词？')) return;

      try {
        await fetchJSON(API.words + '/' + btn.dataset.id, { method: 'DELETE' });
        exitSelectMode();
        loadAll();
      } catch (err) {
        alert('删除失败：' + err.message);
      }
    });
  });
}

/* ---------- 初始化 ---------- */

cardEl = document.querySelector('.card');
contentEl = document.getElementById('content');

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && selectMode) exitSelectMode();
});

loadAll();
