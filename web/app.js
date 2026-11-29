/* 词光 · 考研英语二单词视频记忆 — front-end */

const $ = (s, el = document) => el.querySelector(s);
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
};

const S = {
  view: "study",
  settings: null,
  queue: [],
  cards: {},
  idx: 0,
  busy: false,
  revealed: false,
  segs: null,
  sessionStartedAt: 0,
  graded: 0,
  gradeSum: 0,
  active: null,
  video: null,
};

/* ------------------------------------------------------------ helpers */
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
}

function fmtIvl(sec) {
  if (!sec || sec <= 0) return "";
  if (sec < 3600) return Math.max(1, Math.round(sec / 60)) + " 分钟";
  if (sec < 86400) return Math.round(sec / 3600) + " 小时";
  const d = sec / 86400;
  if (d < 30) return Math.round(d) + " 天";
  if (d < 365) return Math.round(d / 30) + " 个月";
  return (d / 365).toFixed(1) + " 年";
}

function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec));
  const m = Math.floor(sec / 60), s = sec % 60;
  return m + ":" + String(s).padStart(2, "0");
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 1900);
}

const STATE_LABEL = { 0: "未学", 1: "学习中", 2: "复习中", 3: "重学中" };

/* ------------------------------------------------------------ routing */
function setView(v) {
  S.view = v;
  if (location.hash !== "#" + v) history.replaceState(null, "", "#" + v);
  document.querySelectorAll(".nav-item").forEach(b =>
    b.classList.toggle("active", b.dataset.view === v));
  if (S.video) { S.video.pause(); S.video = null; }
  const main = $("#main");
  main.innerHTML = "";
  if (v === "study") renderStudy(main);
  else if (v === "channel") renderChannel(main);
  else if (v === "supplement") renderSupplement(main);
  else if (v === "browse") renderBrowse(main);
  else if (v === "stats") renderStats(main);
  else if (v === "settings") renderSettings(main);
}

document.querySelectorAll(".nav-item").forEach(b =>
  b.addEventListener("click", () => setView(b.dataset.view)));
window.addEventListener("hashchange", () => {
  const v = location.hash.slice(1);
  if (["study", "channel", "supplement", "browse", "stats", "settings"].includes(v) && v !== S.view) setView(v);
});

/* ------------------------------------------------------------ study */
async function renderStudy(main) {
  main.innerHTML = "";
  const wrap = el("div", "view study");
  main.appendChild(wrap);
  wrap.innerHTML = `
    <div class="study-top">
      <span class="pill new"><i class="dot"></i>新词 <b id="cNew">–</b></span>
      <span class="pill rev"><i class="dot"></i>待复习 <b id="cDue">–</b></span>
      <button class="chip" id="backBrowse" style="display:none">← 返回词库</button>
      <div class="progress"><i id="bar"></i></div>
      <span class="progress-lbl" id="progLbl">加载中…</span>
    </div>
    <div id="stage"></div>`;
  const bb = $("#backBrowse");
  if (bb) bb.onclick = () => setView("browse");
  await startSession();
}

async function startSession() {
  try {
    // a word picked from 词库: load exactly that one instead of the daily queue
    if (S.pendingPreview) {
      const key = S.pendingPreview;
      S.pendingPreview = null;
      const c = await api("api/card?key=" + encodeURIComponent(key));
      S.queue = [key];
      S.cards = { [key]: c };
      S.idx = 0; S.graded = 0; S.gradeSum = 0; S.readd = {};
      S.sessionStartedAt = Date.now();
      S.single = true;
      updateCounts();
      return renderCard();
    }
    S.single = false;
    const data = await api("api/session");
    S.queue = data.queue;
    S.cards = data.cards;
    S.idx = 0;
    S.graded = 0;
    S.gradeSum = 0;
    S.readd = {};
    S.sessionStartedAt = Date.now();
    S.counts = data;
    updateCounts();
    if (!S.queue.length) return showEmpty();
    renderCard();
  } catch (e) {
    $("#stage").innerHTML = `<div class="center-panel"><p>无法连接本地服务：${e.message}</p></div>`;
  }
}

function updateCounts() {
  const c = S.counts || {};
  const bar = $("#bar");
  if (!bar) return;
  const nEl = $("#cNew"), dEl = $("#cDue"), lbl = $("#progLbl");
  if (nEl) nEl.textContent = S.single ? "—" : (c.new_quota ?? "–");
  if (dEl) dEl.textContent = S.single ? "—" : (c.due_total ?? "–");
  const total = S.queue.length;
  const done = S.idx;
  bar.style.width = total ? (done / total * 100) + "%" : "0%";
  if (lbl) lbl.textContent = S.single ? "单词语境" : (total ? `${done} / ${total}` : "—");
}

function showEmpty() {
  const c = S.counts || {};
  $("#stage").innerHTML = `
    <div class="center-panel fade-in">
      <div class="big-emoji">☀️</div>
      <h2>今天的任务完成了</h2>
      <p>待复习 <b>${c.due_total ?? 0}</b> · 今日新词配额 <b>${c.new_quota ?? 0}</b>。
         明天再来，遗忘曲线会安排好在最该复习的时刻。</p>
      <div class="btn-row">
        <button class="btn ghost" id="goStats">查看学习数据</button>
        <button class="btn" id="extra10">再学 10 个新词</button>
      </div>
    </div>`;
  $("#goStats").onclick = () => setView("stats");
  $("#extra10").onclick = async () => {
    await api("api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ new_per_day: (S.settings?.new_per_day || 20) + 10 }),
    });
    S.settings = await api("api/settings");
    startSession();
  };
  const st = $("#stage");
  if (st) st.scrollIntoView({ block: "center" });
}

function renderCard() {
  const key = S.queue[S.idx];
  if (!key) return finishSession();
  const c = S.cards[key];
  S.active = c;
  S.revealed = false;
  S.segs = null;
  S.tc = 0;
  updateCounts();

  const useText = (c.text || []).length > 0 && !S.forceVideo;
  S.tcMode = useText;
  S.forceVideo = false;

  const ivl = c.intervals || {};
  const stage = $("#stage");
  const bb = $("#backBrowse");
  if (bb) bb.style.display = S.single ? "" : "none";

  const textBlock = `
      <div class="tcard" id="tcard">
        <div class="tc-body">
          <div class="tc-en" id="tcEn"></div>
          <div class="tc-zh" id="tcZh"></div>
        </div>
        <div class="tc-nav">
          <button class="ctl" id="tcPrev" title="上一句">‹</button>
          <span class="tc-idx" id="tcIdx"></span>
          <button class="ctl" id="tcNext" title="下一句">›</button>
          <span class="ctl-sep"></span>
          <button class="ctl" id="tcSpeak" title="朗读例句">🔊</button>
          ${c.media ? '<button class="ctl" id="tcVideo">看视频</button>' : ""}
        </div>
      </div>`;

  const videoBlock = `
      <div class="video-frame ${c.media ? "" : "no-video"}" id="vframe">
        ${c.media
          ? `<video id="v" playsinline preload="auto" src="${c.media}"></video>
             <div class="video-badge" id="vbadge">0:00 / 0:00</div>`
          : `<div class="placeholder">${c.has_video ? "视频正在生成…" : "这个单词暂无视频，先用文字记忆"}</div>`}
      </div>

      <div class="controls">
        <button class="ctl" id="bPrev" title="上一句">⏮</button>
        <button class="ctl primary" id="bPlay" title="播放/暂停">▶</button>
        <button class="ctl" id="bNext" title="下一句">⏭</button>
        <span class="ctl-sep"></span>
        <button class="ctl" id="bReplay" title="重播">↺</button>
        <button class="ctl speed" id="bSpeed" title="倍速">1×</button>
        <button class="ctl" id="bSpeak" title="朗读单词">🔊</button>
        <span class="ctl-sep"></span>
        <button class="ctl" id="bFull" title="全屏">⛶</button>
      </div>`;

  stage.innerHTML = `
    <div class="card-stage fade-in" id="cardStage">
      <div class="wordline">
        <div class="word">${escapeHtml(c.word)}
          ${c.phonetic ? `<span class="phon">${escapeHtml(c.phonetic)}</span>` : ""}
          ${c.star ? `<span class="star" title="大纲核心词">★</span>` : ""}
        </div>
        <div class="word-meta">${STATE_LABEL[c.state] || ""}
          ${c.reps ? ` · 已复习 ${c.reps} 次` : " · 新词"}
          ${c.lapses ? ` · 遗忘 ${c.lapses} 次` : ""}</div>
      </div>

      ${useText ? textBlock : videoBlock}

      <div class="answer hidden-def ${S.revealed ? "revealed" : ""}" id="answer">
        ${S.revealed ? escapeHtml(c.def) : "点击显示释义，或按 S"}
      </div>

      <div class="grades">
        ${gradeBtn(1, "忘记", ivl["1"], "1")}
        ${gradeBtn(2, "模糊", ivl["2"], "2")}
        ${gradeBtn(3, "记得", ivl["3"], "3")}
        ${gradeBtn(4, "简单", ivl["4"], "4")}
      </div>
      <div class="study-hint">
        ${useText
          ? `<kbd>←</kbd><kbd>→</kbd> 翻例句 · <kbd>1</kbd>–<kbd>4</kbd> 评分 · <kbd>S</kbd> 释义 · <kbd>R</kbd> 朗读`
          : `<kbd>空格</kbd> 播放 · <kbd>1</kbd>–<kbd>4</kbd> 评分 · <kbd>S</kbd> 释义 · <kbd>R</kbd> 重播 · <kbd>→</kbd> 下一句`}
      </div>
    </div>`;

  if (useText) wireText(c); else wireCard(c);
  updateCounts();
  prefetch(2);
}

function showTc(i) {
  const c = S.active;
  const pages = (c && c.text) || [];
  if (!pages.length) return;
  S.tc = Math.max(0, Math.min(pages.length - 1, i));
  const p = pages[S.tc];
  $("#tcEn").textContent = p.en || "";
  $("#tcZh").textContent = p.zh || "";
  $("#tcIdx").textContent = `${S.tc + 1} / ${pages.length}`;
}

function wireText(c) {
  showTc(0);
  $("#tcPrev").onclick = () => showTc(S.tc - 1);
  $("#tcNext").onclick = () => showTc(S.tc + 1);
  $("#tcSpeak").onclick = () => speak(((c.text[S.tc] || {}).en) || c.word);
  const v = $("#tcVideo");
  if (v) v.onclick = () => { S.forceVideo = true; renderCard(); };
  $("#answer").onclick = () => revealDef();
  document.querySelectorAll(".grade").forEach(b => {
    b.onclick = () => grade(parseInt(b.dataset.g));
  });
}

const prefetched = new Set();
function prefetch(ahead) {
  for (let i = 1; i <= ahead; i++) {
    const k = S.queue[S.idx + i];
    if (!k) break;
    const c = S.cards[k];
    if (!c || c.media || !c.has_video || prefetched.has(k)) continue;
    prefetched.add(k);
    fetch("/api/ensure?key=" + encodeURIComponent(k)).catch(() => {});
  }
}

const gradeBtn = (g, label, secs, key) => `
  <button class="grade" data-g="${g}">
    <span class="g-key">${key}</span>
    <span class="g-label">${label}</span>
    <span class="g-ivl">${fmtIvl(secs)}</span>
  </button>`;

function wireCard(c) {
  const v = $("#v");
  S.video = v;
  S.speed = parseFloat(S.settings?.speed) || 1;

  if (v) {
    v.playbackRate = S.speed;
    $("#bSpeed").textContent = S.speed + "×";
    v.addEventListener("timeupdate", () => {
      const b = $("#vbadge");
      if (b) b.textContent = `${fmtClock(v.currentTime)} / ${fmtClock(v.duration || c.dur)}`;
    });
    v.addEventListener("ended", () => {
      if ((S.settings?.show_def || "after") === "after") revealDef();
      const p = $("#bPlay"); if (p) p.textContent = "▶";
    });
    v.addEventListener("loadedmetadata", () => {
      const f = $("#vframe");
      if (f && v.videoWidth && v.videoHeight) {
        f.style.aspectRatio = v.videoWidth + " / " + v.videoHeight;
        f.classList.toggle("portrait", v.videoHeight > v.videoWidth);
      }
    });
    v.addEventListener("play", () => { $("#bPlay").textContent = "❚❚"; });
    v.addEventListener("pause", () => { $("#bPlay").textContent = "▶"; });
    if (S.settings?.autoplay !== false) {
      v.play().catch(() => {});
    }
    loadSegments(c.key);
  } else {
    // no media yet: ask the server to build it, then swap in
    if (c.has_video) {
      api("api/ensure?key=" + encodeURIComponent(c.key)).then(r => {
        if (r.media && S.active && S.active.key === c.key) {
          S.active.media = r.media;
          const frame = $("#vframe");
          if (frame) {
            frame.classList.remove("no-video");
            frame.innerHTML = `<video id="v" playsinline preload="auto" src="${r.media}"></video>
              <div class="video-badge" id="vbadge">0:00 / 0:00</div>`;
            wireCard(S.active);
          }
        }
      }).catch(() => {});
    }
  }

  $("#bPlay").onclick = () => {
    if (!S.video) return;
    S.video.paused ? S.video.play() : S.video.pause();
  };
  $("#bReplay").onclick = () => {
    if (!S.video) return;
    S.video.currentTime = 0;
    S.video.play();
  };
  $("#bPrev").onclick = () => jumpSentence(-1);
  $("#bNext").onclick = () => jumpSentence(1);
  $("#bSpeed").onclick = () => cycleSpeed();
  $("#bSpeak").onclick = () => speak(c.word);
  $("#bFull").onclick = () => {
    const f = $("#vframe");
    if (!document.fullscreenElement) f.requestFullscreen?.();
    else document.exitFullscreen?.();
  };
  $("#answer").onclick = () => revealDef();

  document.querySelectorAll(".grade").forEach(b => {
    b.onclick = () => grade(parseInt(b.dataset.g));
  });

  if (!S.settings?.autoplay && v) v.pause();
}

async function loadSegments(key) {
  try {
    const r = await api("api/segments?key=" + encodeURIComponent(key));
    if (S.active && S.active.key === key) S.segs = r.segs || [];
  } catch (_) { S.segs = []; }
}

function jumpSentence(dir) {
  const v = S.video;
  if (!v) return;
  const t = v.currentTime;
  const segs = S.segs || [];
  if (!segs.length) {
    v.currentTime = Math.max(0, t + dir * 10);
    return;
  }
  let target;
  if (dir > 0) target = segs.find(s => s > t + 0.35);
  else target = [...segs].reverse().find(s => s < t - 0.35);
  if (target == null) { if (dir > 0) v.currentTime = v.duration || 0; return; }
  v.currentTime = target;
  v.play().catch(() => {});
}

function cycleSpeed() {
  const speeds = [1, 1.25, 1.5, 0.75, 0.5];
  const cur = S.speed || 1;
  S.speed = speeds[(speeds.indexOf(cur) + 1) % speeds.length];
  if (S.video) S.video.playbackRate = S.speed;
  $("#bSpeed").textContent = S.speed + "×";
}

function revealDef() {
  const a = $("#answer");
  if (!a || !S.active) return;
  S.revealed = true;
  a.classList.remove("hidden-def");
  a.classList.add("revealed");
  a.innerHTML = escapeHtml(S.active.def);
}

function speak(text) {
  try {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "en-US";
    u.rate = 0.85;
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  } catch (_) {}
}

async function grade(g) {
  if (S.busy || !S.active) return;
  S.busy = true;
  const key = S.active.key;
  const card = S.active;
  try {
    const r = await api("api/review", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, grade: g }),
    });
    S.counts = { ...(S.counts || {}), ...r.counts };
    S.graded++;
    S.gradeSum += g;
    // encode into the local cache so back-navigation / refetch is consistent
    S.cards[key] = { ...card, ...r.card };

    // a card sent back to a 10-minute learning step should resurface in this
    // session rather than waiting for tomorrow (Anki-style learning steps)
    const st = r.card.state;
    const soon = (r.card.due || 0) - Date.now() / 1000;
    if ((st === 1 || st === 3) && soon < 1800 && !S.readd[key]) {
      S.readd[key] = 1;
      S.queue.push(key);
    }
  } catch (e) {
    toast("保存失败：" + e.message);
  }
  S.idx++;
  S.busy = false;
  if (S.idx >= S.queue.length) return finishSession();
  renderCard();
}

function finishSession() {
  const mins = Math.max(1, Math.round((Date.now() - S.sessionStartedAt) / 60000));
  const acc = S.graded ? Math.round(S.gradeSum / S.graded / 4 * 100) : 0;
  $("#stage").innerHTML = `
    <div class="center-panel fade-in">
      <div class="big-emoji">🎉</div>
      <h2>本轮完成</h2>
      <div class="summary-grid">
        <div class="summary-cell"><b>${S.graded}</b><span>学习单词</span></div>
        <div class="summary-cell"><b>${mins}</b><span>用时 / 分钟</span></div>
        <div class="summary-cell"><b>${acc}%</b><span>记忆强度</span></div>
      </div>
      <p>这些单词的下一次复习时间已经按遗忘曲线排好，
         到点会自动回到今天的队列。</p>
      <div class="btn-row">
        <button class="btn ghost" id="goStats2">查看数据</button>
        <button class="btn" id="again">继续学习</button>
      </div>
    </div>`;
  $("#goStats2").onclick = () => setView("stats");
  $("#again").onclick = () => startSession();
  updateCounts();
  loadStreak();
}

function escapeHtml(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/* ------------------------------------------------------------ 连播 */
const CH = { scope: "cores", items: [], total: 0, i: 0, playing: false, speed: 1 };

async function renderChannel(main) {
  main.innerHTML = "";
  const wrap = el("div", "view channel");
  wrap.innerHTML = `
    <div class="ch-top">
      <div class="chips" id="chScope">
        <button class="chip" data-s="cores">核心词</button>
        <button class="chip" data-s="all">全部词汇</button>
      </div>
      <div class="progress"><i id="chBar"></i></div>
      <div class="ch-count" id="chCount">加载中…</div>
    </div>
    <div class="ch-stage" id="chStage">
      <div class="ch-frame" id="chFrame">
        <video id="chv" playsinline preload="auto"></video>
        <div class="ch-info">
          <div class="ch-word" id="chWord">—<span class="phon" id="chPhon"></span></div>
          <div class="ch-def" id="chDef"></div>
        </div>
      </div>
    </div>
    <div class="ch-ctl">
      <button class="ctl" id="chPrev" title="上一个">⏮</button>
      <button class="ctl primary" id="chPlay">▶</button>
      <button class="ctl" id="chNext" title="下一个">⏭</button>
      <span class="ctl-sep"></span>
      <button class="ctl speed" id="chSpeed">1×</button>
      <span class="ctl-sep"></span>
      <label class="ch-jump">跳到
        <input type="number" id="chJump" min="1" value="1">
      </label>
      <span class="ctl-sep"></span>
      <button class="ctl" id="chReset">从头</button>
      <button class="ctl" id="chFull">⛶</button>
    </div>
    <div class="study-hint">空格 播放/暂停 · ← → 切换 · 播完自动下一个（不记入学习进度）</div>`;
  main.appendChild(wrap);

  $("#chScope").onclick = e => {
    const b = e.target.closest(".chip"); if (!b) return;
    CH.scope = b.dataset.s; CH.i = 0; loadChannel();
  };
  $("#chPlay").onclick = () => toggleCh();
  $("#chPrev").onclick = () => goCh(CH.i - 1);
  $("#chNext").onclick = () => goCh(CH.i + 1);
  $("#chReset").onclick = () => { CH.i = 0; goCh(0); };
  $("#chSpeed").onclick = () => {
    const speeds = [1, 1.25, 1.5, 2, 0.75];
    CH.speed = speeds[(speeds.indexOf(CH.speed) + 1) % speeds.length];
    const v = $("#chv"); if (v) v.playbackRate = CH.speed;
    $("#chSpeed").textContent = CH.speed + "×";
  };
  $("#chJump").onchange = e => {
    const n = parseInt(e.target.value || 1) - 1;
    goCh(Math.max(0, Math.min(CH.total - 1, n)));
  };
  $("#chFull").onclick = () => {
    const f = $("#chFrame");
    if (!document.fullscreenElement) f.requestFullscreen?.(); else document.exitFullscreen?.();
  };
  await loadChannel();
}

async function loadChannel() {
  const d = await api("api/channel?scope=" + CH.scope);
  CH.items = d.items; CH.total = d.total;
  document.querySelectorAll("#chScope .chip").forEach(c =>
    c.classList.toggle("active", c.dataset.s === CH.scope));
  const saved = parseInt(localStorage.getItem("ch_pos_" + CH.scope) || "0");
  CH.i = Math.min(Math.max(0, saved), Math.max(0, CH.total - 1));
  showCh();
}

function showCh() {
  const it = CH.items[CH.i];
  if (!it) return;
  const v = $("#chv");
  $("#chWord").firstChild.textContent = it.word;
  $("#chPhon").textContent = it.phonetic || "";
  $("#chDef").textContent = it.def || "";
  $("#chCount").textContent = `第 ${CH.i + 1} / ${CH.total}`;
  $("#chJump").value = CH.i + 1;
  $("#chBar").style.width = CH.total ? ((CH.i + 1) / CH.total * 100) + "%" : "0%";
  localStorage.setItem("ch_pos_" + CH.scope, String(CH.i));

  v.src = it.media;
  v.playbackRate = CH.speed;
  v.onloadedmetadata = () => {
    const f = $("#chFrame");
    if (v.videoWidth && v.videoHeight) {
      f.style.aspectRatio = v.videoWidth + " / " + v.videoHeight;
      f.classList.toggle("portrait", v.videoHeight > v.videoWidth);
    }
  };
  v.onended = () => { if (CH.i < CH.total - 1) goCh(CH.i + 1); else finishCh(); };
  v.play().then(() => { CH.playing = true; $("#chPlay").textContent = "❚❚"; })
        .catch(() => { CH.playing = false; $("#chPlay").textContent = "▶"; });
  prefetchCh(2);
}

function prefetchCh(n) {
  for (let i = 1; i <= n; i++) {
    const nx = CH.items[CH.i + i];
    if (nx) { const im = new Image(); im.src = nx.media; }
  }
}

function toggleCh() {
  const v = $("#chv"); if (!v) return;
  if (v.paused) { v.play(); CH.playing = true; $("#chPlay").textContent = "❚❚"; }
  else { v.pause(); CH.playing = false; $("#chPlay").textContent = "▶"; }
}

function goCh(n) {
  if (n < 0 || n >= CH.total) return;
  CH.i = n;
  showCh();
}

function finishCh() {
  CH.playing = false;
  $("#chPlay").textContent = "▶";
  toast("全部播完了 🎉");
}

/* ------------------------------------------------------------ 补录 */
let capPoll = null;

async function renderSupplement(main) {
  main.innerHTML = "";
  const wrap = el("div", "view");
  wrap.innerHTML = `
    <div class="view-head"><h1>补录</h1>
      <span class="sub">这些词在视频库里没有片段，用不背单词现场录一段补上</span></div>
    <div class="panel capbar">
      <div class="capbar-l">
        <span class="s-label">录制时长</span>
        <select id="capSec">
          <option value="30">30 秒</option>
          <option value="45">45 秒</option>
          <option value="60" selected>60 秒</option>
          <option value="90">90 秒</option>
          <option value="120">120 秒</option>
        </select>
        <span class="s-label">画面</span>
        <select id="capMode">
          <option value="panel" selected>沉浸卡片（右侧）</option>
          <option value="window">整窗（例句页）</option>
        </select>
        <span class="s-label">自动翻页</span>
        <select id="capAdv">
          <option value="0">不自动</option>
          <option value="4">每 4 秒</option>
          <option value="6" selected>每 6 秒</option>
          <option value="9">每 9 秒</option>
        </select>
      </div>
      <div class="capbar-r" id="capStatus">准备就绪</div>
    </div>
    <p class="cap-tip">
      <b>沉浸卡片</b>模式只录右侧那张电影卡（剧照 + 例句 + 原声），录制时会按设定间隔
      <b>自动左右切换例句</b>，把多条电影音频都录进来。<br>
      点「录制」后程序自动激活不背单词并开始录；你只需要先把 App 切到目标词的沉浸视图
      （⌘V 粘贴单词去搜）。录完自动裁切转码入库。</p>
    <div class="wlist" id="missList"><div class="wrow"><div class="w-main">加载中…</div></div></div>`;
  main.appendChild(wrap);
  loadMissing();
  pollCapture(true);
}

async function loadMissing() {
  const r = await api("api/missing");
  const list = $("#missList");
  if (!list) return;
  if (!r.words.length) {
    list.innerHTML = `<div class="wrow"><div class="w-main"><div class="w-word">全部补齐了 🎉</div>
      <div class="w-def">每个大纲词都有对应视频</div></div></div>`;
    return;
  }
  list.innerHTML = "";
  for (const it of r.words) {
    const row = el("div", "wrow");
    row.innerHTML = `
      <div class="w-main">
        <div class="w-word">${escapeHtml(it.word)}${it.star ? '<span class="st">★</span>' : ""}</div>
        <div class="w-def">${escapeHtml(it.def)}</div>
      </div>
      <span class="badge novideo">无视频</span>
      <button class="btn ghost cap-btn" data-key="${escapeHtml(it.key)}">录制</button>`;
    row.querySelector(".cap-btn").onclick = (e) => {
      e.stopPropagation();
      startCapture(it.key);
    };
    list.appendChild(row);
  }
}

async function startCapture(key) {
  const seconds = parseInt($("#capSec")?.value || 60);
  const mode = $("#capMode")?.value || "panel";
  const advance = parseFloat($("#capAdv")?.value || 0);
  try {
    await api("api/capture", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ word: key, seconds, mode, advance }),
    });
  } catch (e) {
    toast("启动失败：" + e.message);
    return;
  }
  toast(`开始录制 ${seconds} 秒，切到不背单词滑动吧`);
  pollCapture(false);
}

function pollCapture(once) {
  clearInterval(capPoll);
  const tick = async () => {
    let st;
    try { st = await api("api/capture/status"); } catch (_) { return; }
    const el2 = $("#capStatus");
    if (el2) {
      if (st.running) {
        el2.innerHTML = `<span class="rec-dot"></span>正在录制 <b>${escapeHtml(st.word || "")}</b>
          · 剩余 ${st.remaining}s`;
        el2.classList.add("recording");
      } else if (st.error) {
        el2.textContent = "录制失败：" + st.error;
        el2.classList.remove("recording");
      } else if (st.done) {
        el2.textContent = `已入库：${st.word}`;
        el2.classList.remove("recording");
        loadMissing();
      } else {
        el2.textContent = "准备就绪";
        el2.classList.remove("recording");
      }
    }
    if (!st.running && st.done) {
      clearInterval(capPoll);
      toast("补录完成，已加入视频库");
    }
  };
  tick();
  if (!once) capPoll = setInterval(tick, 1000);
  else capPoll = setInterval(tick, 4000);
}

/* ------------------------------------------------------------ browse */
const browseState = { q: "", filter: "all", offset: 0, total: 0 };

async function renderBrowse(main) {
  main.innerHTML = "";
  const wrap = el("div", "view");
  wrap.innerHTML = `
    <div class="view-head"><h1>词库</h1><span class="sub">考研英语二大纲词汇 5500 · 点任意单词即可播放它的例句视频</span></div>
    <div class="toolbar">
      <input class="search" id="q" placeholder="搜索单词或中文释义…" value="${browseState.q}">
      <div class="chips" id="chips">
        ${[["all", "全部"], ["new", "未学"], ["learning", "学习中"], ["review", "复习中"], ["star", "核心词"]]
          .map(([k, l]) => `<button class="chip ${browseState.filter === k ? "active" : ""}" data-f="${k}">${l}</button>`).join("")}
      </div>
    </div>
    <div class="wlist" id="wlist"></div>
    <div class="btn-row" style="justify-content:center;margin-top:18px">
      <button class="btn ghost" id="more">加载更多</button>
      <span class="progress-lbl" id="bcount"></span>
    </div>`;
  main.appendChild(wrap);

  $("#chips").onclick = e => {
    const b = e.target.closest(".chip"); if (!b) return;
    browseState.filter = b.dataset.f;
    browseState.offset = 0;
    document.querySelectorAll(".chip").forEach(c => c.classList.toggle("active", c === b));
    loadBrowse(true);
  };
  let t;
  $("#q").oninput = e => {
    clearTimeout(t);
    t = setTimeout(() => {
      browseState.q = e.target.value;
      browseState.offset = 0;
      loadBrowse(true);
    }, 220);
  };
  $("#more").onclick = () => loadBrowse(false);
  loadBrowse(true);
}

async function loadBrowse(reset) {
  const r = await api(`api/browse?q=${encodeURIComponent(browseState.q)}&filter=${browseState.filter}&offset=${browseState.offset}&limit=80`);
  const list = $("#wlist");
  if (reset) list.innerHTML = "";
  browseState.total = r.total;
  for (const it of r.items) {
    const row = el("div", "wrow");
    row.innerHTML = `
      <div class="w-main">
        <div class="w-word">${escapeHtml(it.word)}${it.star ? '<span class="st">★</span>' : ""}</div>
        <div class="w-def">${escapeHtml(it.def)}</div>
      </div>
      <span class="badge ${it.state === 0 ? "new" : it.state === 2 ? "review" : "learning"}">
        ${STATE_LABEL[it.state]}</span>
      <span class="badge ${it.has_video ? "review" : "novideo"}">${it.has_video ? "视频" : "无视频"}</span>
      <button class="play-btn" title="播放这个词的视频">▶</button>`;
    row.onclick = (e) => {
      if (e.target.closest(".play-btn")) e.stopPropagation();
      previewWord(it.key);
    };
    list.appendChild(row);
  }
  browseState.offset += r.items.length;
  $("#more").style.display = browseState.offset < r.total ? "" : "none";
  $("#bcount").textContent = `${Math.min(browseState.offset, r.total)} / ${r.total}`;
}

function previewWord(key) {
  S.pendingPreview = key;
  setView("study");
}

/* ------------------------------------------------------------ stats */
async function renderStats(main) {
  const d = await api("api/stats");
  main.innerHTML = "";
  const wrap = el("div", "view");
  const ret = d.retention_30d == null ? "—" : Math.round(d.retention_30d * 100) + "%";
  wrap.innerHTML = `
    <div class="view-head"><h1>学习数据</h1><span class="sub">遗忘曲线驱动的复习进度</span></div>
    <div class="stat-grid">
      <div class="stat accent"><div class="num">${d.seen}</div><div class="lbl">已学单词</div>
        <div class="hint">共 ${d.total_words} · 还剩 ${d.new_left}</div></div>
      <div class="stat blue"><div class="num">${d.due_now}</div><div class="lbl">到期待复习</div></div>
      <div class="stat green"><div class="num">${ret}</div><div class="lbl">近 30 天记忆保持率</div></div>
      <div class="stat violet"><div class="num">${d.streak}</div><div class="lbl">连续打卡 / 天</div></div>
    </div>

    <div class="two-col">
      <div class="panel">
        <h3 class="panel-title">学习热力图 · 近 12 个月</h3>
        <div class="heat" id="heat"></div>
        <div class="legend" style="margin-top:14px">
          <span><i style="background:rgba(245,165,36,.22)"></i>少量</span>
          <span><i style="background:rgba(245,165,36,.42)"></i>一般</span>
          <span><i style="background:rgba(245,165,36,.66)"></i>较多</span>
          <span><i style="background:rgba(245,165,36,.95)"></i>很多</span>
        </div>
      </div>
      <div class="panel">
        <h3 class="panel-title">未来 30 天复习预测</h3>
        <div class="forecast" id="forecast"></div>
        <div class="forecast-x"><span>今天</span><span>15 天</span><span>30 天</span></div>
      </div>
    </div>

    <div class="two-col">
      <div class="panel">
        <h3 class="panel-title">掌握程度分布</h3>
        <div class="dist" id="dist"></div>
        <div class="legend">
          <span><i style="background:var(--dim)"></i>未学 <b>${d.new_left}</b></span>
          <span><i style="background:var(--accent)"></i>学习中 <b>${d.learning}</b></span>
          <span><i style="background:var(--blue)"></i>巩固期 <b>${d.young}</b></span>
          <span><i style="background:var(--green)"></i>已掌握 <b>${d.mature}</b></span>
        </div>
      </div>
      <div class="panel">
        <h3 class="panel-title">总览</h3>
        <div class="legend" style="gap:18px;font-size:13px;line-height:2">
          <div>累计复习次数 <b>${d.total_reviews}</b></div>
          <div>今日复习次数 <b>${d.today_reviews}</b></div>
          <div>平均每日 <b>${(() => {
            const vals = Object.values(d.days);
            return vals.length ? Math.round(vals.reduce((a, b) => a + b.n, 0) / vals.length) : 0;
          })()}</b> 词</div>
        </div>
      </div>
    </div>`;
  main.appendChild(wrap);

  // heatmap: 53 weeks x 7 days
  const heat = $("#heat");
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const start = new Date(today); start.setDate(start.getDate() - 7 * 52 - today.getDay());
  for (let i = 0; i < 7 * 53; i++) {
    const day = new Date(start); day.setDate(start.getDate() + i);
    const k = day.getFullYear() + "-" + String(day.getMonth() + 1).padStart(2, "0") + "-" + String(day.getDate()).padStart(2, "0");
    const n = (d.days[k] || {}).n || 0;
    const lvl = n === 0 ? "" : n < 10 ? "l1" : n < 30 ? "l2" : n < 60 ? "l3" : "l4";
    const it = el("i", lvl);
    it.title = `${k} · ${n} 词`;
    heat.appendChild(it);
  }

  const fc = $("#forecast");
  const max = Math.max(1, ...d.forecast);
  d.forecast.forEach((n, i) => {
    const b = el("div", "bar" + (i === 0 ? " today" : ""));
    b.style.height = Math.max(2, n / max * 100) + "%";
    b.title = `${i === 0 ? "今天" : "第 " + i + " 天"}：${n} 词`;
    fc.appendChild(b);
  });

  const total = d.new_left + d.learning + d.young + d.mature || 1;
  $("#dist").innerHTML = `
    <span style="width:${d.new_left / total * 100}%;background:var(--dim)"></span>
    <span style="width:${d.learning / total * 100}%;background:var(--accent)"></span>
    <span style="width:${d.young / total * 100}%;background:var(--blue)"></span>
    <span style="width:${d.mature / total * 100}%;background:var(--green)"></span>`;
}

/* ------------------------------------------------------------ settings */
async function renderSettings(main) {
  const s = S.settings || await api("api/settings");
  main.innerHTML = "";
  const wrap = el("div", "view");
  wrap.innerHTML = `
    <div class="view-head"><h1>设置</h1><span class="sub">调整学习节奏与播放行为</span></div>
    <div class="panel">
      <div class="setting">
        <div><div class="s-label">每日新词数</div>
          <div class="s-desc">每天引入多少个新单词。建议 15–30，配合复习量逐步提高。</div></div>
        <div style="display:flex;align-items:center;gap:14px">
          <input type="range" id="s_new" min="5" max="100" step="5" value="${s.new_per_day}">
          <span class="val-badge" id="v_new">${s.new_per_day}</span>
        </div>
      </div>
      <div class="setting">
        <div><div class="s-label">每日复习上限</div>
          <div class="s-desc">单日最多安排多少张到期复习卡，避免堆积时一次刷太多。</div></div>
        <div style="display:flex;align-items:center;gap:14px">
          <input type="range" id="s_rev" min="20" max="500" step="10" value="${s.review_limit}">
          <span class="val-badge" id="v_rev">${s.review_limit}</span>
        </div>
      </div>
      <div class="setting">
        <div><div class="s-label">目标记忆保持率</div>
          <div class="s-desc">FSRS 会按这个概率安排间隔。0.90 是默认值；越高复习越频繁。</div></div>
        <div style="display:flex;align-items:center;gap:14px">
          <input type="range" id="s_ret" min="0.80" max="0.95" step="0.01" value="${s.desired_retention}">
          <span class="val-badge" id="v_ret">${Math.round(s.desired_retention * 100)}%</span>
        </div>
      </div>
      <div class="setting">
        <div><div class="s-label">新词顺序</div>
          <div class="s-desc">核心词（大纲星标）优先，还是按字母顺序。</div></div>
        <select id="s_order">
          <option value="star" ${s.new_order === "star" ? "selected" : ""}>核心词优先</option>
          <option value="alpha" ${s.new_order === "alpha" ? "selected" : ""}>字母顺序</option>
          <option value="random" ${s.new_order === "random" ? "selected" : ""}>随机</option>
        </select>
      </div>
      <div class="setting">
        <div><div class="s-label">自动播放</div>
          <div class="s-desc">打开卡片时自动播放例句视频。</div></div>
        <label class="switch"><input type="checkbox" id="s_auto" ${s.autoplay ? "checked" : ""}><span class="slider"></span></label>
      </div>
      <div class="setting">
        <div><div class="s-label">默认播放速度</div>
          <div class="s-desc">视频默认倍速，学习中随时可切换。</div></div>
        <select id="s_speed">
          ${[0.75, 1, 1.25, 1.5].map(v => `<option value="${v}" ${s.speed == v ? "selected" : ""}>${v}×</option>`).join("")}
        </select>
      </div>
      <div class="setting">
        <div><div class="s-label">重置学习记录</div>
          <div class="s-desc">清空所有进度与统计，重新开始。此操作不可撤销。</div></div>
        <button class="btn ghost" id="reset">重置</button>
      </div>
    </div>`;
  main.appendChild(wrap);

  const save = async (patch) => { S.settings = await api("api/settings", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch) }); };

  const bindRange = (id, vid, key, fmt) => {
    const r = $("#" + id);
    r.oninput = () => { $("#" + vid).textContent = fmt(parseFloat(r.value)); };
    r.onchange = () => save({ [key]: parseFloat(r.value) }).then(() => toast("已保存"));
  };
  bindRange("s_new", "v_new", "new_per_day", v => v);
  bindRange("s_rev", "v_rev", "review_limit", v => v);
  bindRange("s_ret", "v_ret", "desired_retention", v => Math.round(v * 100) + "%");

  $("#s_order").onchange = e => save({ new_order: e.target.value }).then(() => toast("已保存"));
  $("#s_auto").onchange = e => save({ autoplay: e.target.checked }).then(() => toast("已保存"));
  $("#s_speed").onchange = e => save({ speed: parseFloat(e.target.value) }).then(() => toast("已保存"));
  $("#reset").onclick = async () => {
    if (!confirm("确定清空所有学习记录？")) return;
    await api("api/reset", { method: "POST" });
    toast("已重置");
    setView("study");
  };
}

/* ------------------------------------------------------------ misc */
async function loadStreak() {
  try {
    const d = await api("api/stats");
    $("#streakNum").textContent = d.streak;
  } catch (_) {}
}

/* ------------------------------------------------------------ keyboard */
document.addEventListener("keydown", e => {
  if (S.view === "channel") {
    if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
    if (e.key === " ") { e.preventDefault(); toggleCh(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); if (CH.i < CH.total - 1) goCh(CH.i + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); if (CH.i > 0) goCh(CH.i - 1); }
    return;
  }
  if (S.view !== "study") return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  if (e.key === " ") {
    e.preventDefault();
    if (S.video) S.video.paused ? S.video.play() : S.video.pause();
  } else if (["1", "2", "3", "4"].includes(e.key)) {
    grade(parseInt(e.key));
  } else if (e.key.toLowerCase() === "s") {
    revealDef();
  } else if (e.key.toLowerCase() === "r") {
    if (S.tcMode) {
      const c = S.active; const p = (c.text || [])[S.tc];
      if (p) speak(p.en);
    } else if (S.video) { S.video.currentTime = 0; S.video.play(); }
  } else if (e.key === "ArrowRight") {
    if (S.tcMode) showTc(S.tc + 1); else jumpSentence(1);
  } else if (e.key === "ArrowLeft") {
    if (S.tcMode) showTc(S.tc - 1); else jumpSentence(-1);
  }
});

/* ------------------------------------------------------------ boot */
(async function boot() {
  try {
    S.settings = await api("api/settings");
  } catch (_) { S.settings = { new_per_day: 20, autoplay: true, speed: 1, show_def: "after" }; }
  const h = location.hash.slice(1);
  setView(["study", "channel", "supplement", "browse", "stats", "settings"].includes(h) ? h : "study");
  loadStreak();
})();
