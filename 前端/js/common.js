/* ================= 全站公共工具 ================= */

const API = {
  words:          '/api/words',
  wordsCheck:     '/api/words/check',
  dictionaryEn:   '/api/dictionary/en',
  dictionaryZh:   '/api/dictionary/zh',
  dictionaryExact:'/api/dictionary/exact',
  dictionaryFuzzy:'/api/dictionary/fuzzy',
  dictionaryAI:   '/api/dictionary/ai',
  cleanText:      '/api/tools/clean-text',
};

/* 拼接带查询参数的 URL */
function buildUrl(path, params = {}) {
  const url = new URL(path, location.origin);
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      url.searchParams.set(key, value);
    }
  });
  return url.toString();
}

/* 统一请求封装：非 2xx 时抛出带后端 detail 与 status 的错误 */
async function fetchJSON(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = '';
    try {
      const body = await res.json();
      detail = body.detail || '';
    } catch { /* 非 JSON 响应忽略 */ }
    const err = new Error(detail || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

/* HTML 转义 */
function escapeHtml(value) {
  if (value === undefined || value === null) return '';
  const div = document.createElement('div');
  div.textContent = String(value);
  return div.innerHTML;
}

/* 跳转到单词详情页（from 标记来源页，用于详情页"返回"回跳） */
function goDetail(word, from) {
  if (!word) return;
  let url = `/static/detail.html?word=${encodeURIComponent(word)}`;
  if (from) url += `&from=${encodeURIComponent(from)}`;
  location.href = url;
}
