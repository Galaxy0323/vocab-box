/* ================= 启动页 =================
   流程：深色遮底 → 图片淡入 → 停留 → 淡出缩小 → 进入主页 */

const splash = document.querySelector('.splash');
const logoImg = document.getElementById('logoImg');

// 图片加载完成后再淡入，避免加载过程中露出半张图
if (logoImg.complete && logoImg.naturalWidth > 0) {
  logoImg.classList.add('loaded');
} else {
  logoImg.addEventListener('load', () => logoImg.classList.add('loaded'));
}

// 停留时间：从图片淡入结束算起再留 1.2s；
// 图片加载慢/失败时按 0.8s 淡入时长兜底，保证流程继续
const HOLD_MS = 1200;
const FADE_IN_MS = 800;
const LEAVE_MS = 600; // 与 CSS .leave 的 transition 时长一致

let shownAt = 0;

function startCountdown() {
  shownAt = Date.now();
  setTimeout(leave, HOLD_MS);
}

function leave() {
  splash.classList.add('leave');
  setTimeout(() => location.replace('/home'), LEAVE_MS);
}

if (logoImg.complete && logoImg.naturalWidth > 0) {
  startCountdown();
} else {
  logoImg.addEventListener('load', startCountdown);
  // 兜底：图片迟迟加载不出来也按时进入主页
  setTimeout(() => {
    if (!shownAt) leave();
  }, FADE_IN_MS + HOLD_MS + 1500);
}
