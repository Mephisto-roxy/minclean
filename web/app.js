/* ============================================================
   极简清理 · Windows 版 —— 前端逻辑（原生 JS，无框架）
   ============================================================ */
'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function fmtSize(n) {
  n = Number(n) || 0;
  if (n < 1024) return Math.round(n) + ' B';
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)) + ' ' + units[i];
}
function fmtDate(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const resp = await fetch(path, opt);
  let data = null;
  try {
    data = await resp.json();
  } catch (e) {
    data = { error: '返回数据解析失败' };
  }
  if (!resp.ok) throw new Error((data && data.error) || 'HTTP ' + resp.status);
  return data;
}

function toast(msg, type = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toast-root').appendChild(el);
  setTimeout(() => {
    el.classList.add('out');
    setTimeout(() => el.remove(), 300);
  }, 2600);
}

function openModal(html) {
  const root = $('#modal-root');
  root.innerHTML = `<div class="modal-overlay"><div class="modal">${html}</div></div>`;
  const overlay = root.firstElementChild;
  overlay.addEventListener('mousedown', (e) => {
    if (e.target === overlay) closeModal();
  });
  return overlay;
}
function closeModal() {
  $('#modal-root').innerHTML = '';
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeModal();
});

/* ------------------------------------------------------------------ 状态 */
const VIEW_META = {
  junk: ['垃圾清理', '扫描并清理系统、浏览器和常用软件留下的垃圾'],
  big: ['大文件', '找出占地方的大文件，该清的清、该移的移'],
  dup: ['重复文件', '按内容哈希找出完全相同的文件，只留一份'],
  stale: ['长期未用', '找出很久没动过的文件，标注作用并给出删除建议'],
  disk: ['磁盘分析', '矩形树图看清每个文件夹占了多少空间'],
  startup: ['启动项', '管理开机自启的程序，禁用可随时恢复'],
  apps: ['应用卸载', '查看已安装的软件并启动卸载程序'],
  memory: ['内存释放', '整理进程工作集，让系统回收空闲内存'],
  history: ['清理历史', '看看之前每次清理释放了多少空间'],
  about: ['关于与规则', '规则引擎说明与当前规则集'],
};

const state = {
  view: 'junk',
  overview: null,
  junk: { result: null, selected: new Set(), scanning: false, cleaning: false, progress: null, jobId: null, hasScanned: false },
  big: { drive: null, minMb: 50, scanning: false, result: null, selected: new Set(), progress: null, jobId: null },
  dup: { drives: [], inited: false, minMb: 1, scanning: false, result: null, selected: new Set(), progress: null, jobId: null },
  stale: { scopes: ['user'], days: 365, minMb: 10, scanning: false, result: null, selected: new Set(), progress: null, jobId: null, filter: 'all' },
  disk: { path: '', scanning: false, result: null, progress: null, jobId: null },
  startup: { items: null, loading: false },
  apps: { items: null, loading: false, query: '' },
  memory: { cleaning: false, last: null },
  history: { items: null },
  about: null,
};

/* ------------------------------------------------------------------ 通用渲染小件 */
const CAT_ICONS = {
  system: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
  browser: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.7 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.7-3.8-9S9.5 5.6 12 3z"/></svg>',
  app: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/></svg>',
  optional: '<svg viewBox="0 0 24 24"><path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6-5.4-3-5.4 3 1.2-6L3.3 9.3l6.1-.7L12 3z"/></svg>',
};
const REVEAL_SVG = '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/></svg>';

function progressCard(id, progress, title, jobKey) {
  const pct = progress && typeof progress.pct === 'number' ? progress.pct : null;
  return `<div class="card scan-progress" id="${id}">
    <div class="sp-label"><span>${esc((progress && progress.label) || title || '准备中…')}</span><span>${pct !== null ? pct.toFixed(0) + '%' : ''}${jobKey ? ` <button class="job-cancel" data-key="${jobKey}" title="取消">取消</button>` : ''}</span></div>
    <div class="progress ${pct === null ? 'indeterminate' : ''}"><i style="width:${pct !== null ? pct : 0}%"></i></div>
  </div>`;
}

document.addEventListener('click', (e) => {
  const btn = e.target.closest && e.target.closest('.job-cancel');
  if (!btn) return;
  const jobId = state[btn.dataset.key] && state[btn.dataset.key].jobId;
  if (jobId) api('/api/job/' + jobId + '/cancel', {}).catch(() => {});
});

async function runJob(type, params, onProgress, jobKey) {
  const { job_id } = await api('/api/job/start', { type, params });
  if (jobKey) state[jobKey].jobId = job_id;
  for (;;) {
    const job = await api('/api/job/' + job_id);
    if (onProgress) onProgress(job);
    if (job.status !== 'running') return job;
    await sleep(220);
  }
}

function diskChipText() {
  const ov = state.overview;
  if (!ov) return '磁盘信息读取中…';
  const c = ov.disks.find((d) => d.letter === 'C') || ov.disks[0];
  if (!c) return '';
  return `${c.letter} 盘可用 <b>${fmtSize(c.free)}</b> / ${fmtSize(c.total)}`;
}

/* ================================================================== 垃圾清理 */
function junkTotals() {
  const res = state.junk.result;
  if (!res) return { total: 0, selSize: 0, selCount: 0, itemCount: 0 };
  let total = 0;
  let selSize = 0;
  let selCount = 0;
  let itemCount = 0;
  for (const cat of res.categories) {
    for (const it of cat.items) {
      total += it.size;
      itemCount++;
      if (state.junk.selected.has(it.id)) {
        selSize += it.size;
        selCount++;
      }
    }
  }
  return { total, selSize, selCount, itemCount };
}

function renderJunk() {
  const root = $('#view-junk');
  const j = state.junk;
  const ov = state.overview;
  const rulesStats = ov ? ov.rules : null;
  const lastHist = state.history.items && state.history.items.find((h) => h.kind === '垃圾清理');

  let ringInner;
  let ringPct = 0;
  let ringClass = '';
  if (j.scanning) {
    ringClass = 'scanning';
    const pct = j.progress && typeof j.progress.pct === 'number' ? j.progress.pct : null;
    ringPct = pct || 0;
    ringInner = `<div class="ring-big">${pct !== null ? Math.round(pct) + '<small>%</small>' : '<span class="spinner"></span>'}</div><div class="ring-label">扫描中…</div>`;
  } else if (j.result) {
    const t = junkTotals();
    ringPct = 100;
    ringInner = `<div class="ring-big">${fmtSize(t.selSize).replace(' ', '<small>')}${'</small>'}</div><div class="ring-label">可释放</div><div class="ring-sub">重新扫描</div>`;
  } else {
    ringInner = `<div class="ring-big" style="font-size:22px">一键扫描</div><div class="ring-sub">点这里开始</div>`;
  }

  let html = `
  <div class="hero">
    <div class="scan-ring ${ringClass}" id="scan-ring" style="--p:${ringPct}">
      <button id="btn-junk-scan" ${j.scanning || j.cleaning ? 'disabled' : ''}>${ringInner}</button>
    </div>
    <div class="hero-info">
      <h2>${j.result ? '扫完了，看看能清出多少' : '给电脑做个大扫除'}</h2>
      <p>${j.result ? '勾选想清理的项目，点右下角「一键清理」。带「需管理员」标记的项目在普通权限下可能会被跳过。' : '按照规则扫描系统临时文件、浏览器缓存和常用软件的垃圾，只清垃圾，不动你的文档和聊天记录。'}</p>
      <div class="hero-chips">
        <span class="chip">规则 <b>${rulesStats ? rulesStats.categories + ' 类 ' + rulesStats.items + ' 项' : '…'}</b></span>
        <span class="chip">${diskChipText()}</span>
        <span class="chip">上次清理 <b>${lastHist ? fmtSize(lastHist.freed) + ' · ' + esc(lastHist.time.slice(5, 16)) : '暂无记录'}</b></span>
      </div>
    </div>
  </div>`;

  if (j.scanning) {
    html += progressCard('junk-progress', j.progress, '正在扫描…', 'junk');
  }

  if (j.result && !j.scanning) {
    const t = junkTotals();
    html += `<div class="summary-row"><span class="big">${fmtSize(t.selSize)}</span><span class="sub">已选 ${t.selCount} 项，共扫描出 ${fmtSize(t.total)} 垃圾</span></div>`;
    for (const cat of j.result.categories) {
      const selectable = cat.items.filter((i) => i.size > 0);
      const selInCat = selectable.filter((i) => j.selected.has(i.id)).length;
      const allChecked = selectable.length > 0 && selInCat === selectable.length;
      const someChecked = selInCat > 0 && !allChecked;
      const catTotal = cat.items.reduce((s, i) => s + i.size, 0);
      html += `<div class="card cat-card">
        <div class="cat-head">
          <div class="cat-ico">${CAT_ICONS[cat.icon] || CAT_ICONS.system}</div>
          <div><div class="cat-title">${esc(cat.title)}</div><div class="cat-tips">${esc(cat.tips)}</div></div>
          <div class="cat-right">
            <span class="cat-size">${fmtSize(catTotal)}</span>
            <label class="cat-all"><input type="checkbox" class="cb cat-check" data-cat="${cat.id}" ${allChecked ? 'checked' : ''} ${selectable.length === 0 ? 'disabled' : ''}>全选</label>
          </div>
        </div>
        ${cat.items
          .map((it) => {
            const checked = j.selected.has(it.id);
            const zero = it.size === 0;
            return `<div class="item-row ${zero ? 'zero' : ''}">
              <input type="checkbox" class="cb item-check" data-id="${it.id}" ${checked ? 'checked' : ''} ${zero ? 'disabled' : ''}>
              <div class="item-main">
                <div class="item-title">${esc(it.title)}
                  ${it.recommend ? '<span class="badge rec">推荐</span>' : ''}
                  ${it.admin ? '<span class="badge admin">需管理员</span>' : ''}
                </div>
                <div class="item-tips">${esc(it.tips)}</div>
              </div>
              <div class="item-count">${zero ? '' : it.count + (it.type === 'recyclebin' ? ' 项' : ' 个')}</div>
              <div class="item-size">${zero ? '很干净' : fmtSize(it.size)}</div>
            </div>`;
          })
          .join('')}
      </div>`;
    }
    html += `<div class="action-bar">
      <div class="action-info">已选 <span class="sel-count">${t.selCount}</span> 项 · 可释放 <b>${fmtSize(t.selSize)}</b></div>
      <div class="action-btns">
        <button class="btn ghost" id="btn-junk-rescan" ${j.cleaning ? 'disabled' : ''}>重新扫描</button>
        <button class="btn lg" id="btn-junk-clean" ${t.selCount === 0 || j.cleaning ? 'disabled' : ''}>一键清理</button>
      </div>
    </div>`;
  }
  root.innerHTML = html;

  const scanBtn = $('#btn-junk-scan');
  if (scanBtn) scanBtn.addEventListener('click', () => startJunkScan());
  const rescan = $('#btn-junk-rescan');
  if (rescan) rescan.addEventListener('click', () => startJunkScan());
  const cleanBtn = $('#btn-junk-clean');
  if (cleanBtn) cleanBtn.addEventListener('click', () => confirmJunkClean());

  $$('.item-check', root).forEach((cb) =>
    cb.addEventListener('change', () => {
      const id = cb.dataset.id;
      if (cb.checked) j.selected.add(id);
      else j.selected.delete(id);
      renderJunk();
    })
  );
  $$('.cat-check', root).forEach((cb) =>
    cb.addEventListener('change', () => {
      const cat = j.result.categories.find((c) => c.id === cb.dataset.cat);
      cat.items.forEach((it) => {
        if (it.size === 0) return;
        if (cb.checked) j.selected.add(it.id);
        else j.selected.delete(it.id);
      });
      renderJunk();
    })
  );
}

async function startJunkScan() {
  const j = state.junk;
  if (j.scanning) return;
  j.scanning = true;
  j.progress = { label: '准备扫描…', pct: null };
  j.result = null;
  j.selected = new Set();
  renderJunk();
  try {
    const job = await runJob('junk_scan', {}, (jb) => {
      j.progress = jb.progress;
      renderJunk();
    });
    if (job.status !== 'done') throw new Error(job.error || '扫描被取消');
    j.result = job.result;
    j.selected = new Set();
    for (const cat of j.result.categories) {
      for (const it of cat.items) {
        if (it.recommend && it.size > 0) j.selected.add(it.id);
      }
    }
    j.hasScanned = true;
  } catch (e) {
    toast(String(e.message).includes('取消') ? '已取消' : '扫描失败：' + e.message, String(e.message).includes('取消') ? '' : 'err');
  } finally {
    j.scanning = false;
    j.progress = null;
    renderJunk();
  }
}

function confirmJunkClean() {
  const t = junkTotals();
  if (t.selCount === 0) return;
  const chosen = [];
  for (const cat of state.junk.result.categories) {
    for (const it of cat.items) {
      if (state.junk.selected.has(it.id)) chosen.push(it);
    }
  }
  const hasRecycle = chosen.some((i) => i.type === 'recyclebin');
  const hasAdmin = chosen.some((i) => i.admin);
  const html = `
    <h3>确认清理这 ${chosen.length} 项？</h3>
    <p class="m-sub">文件会被直接删除（不进回收站），正在使用或无权限的文件会自动跳过。</p>
    <div class="m-list">${chosen.map((i) => `<div class="ml-row"><span>${esc(i.title)}${i.admin ? ' · 需管理员' : ''}</span><b>${fmtSize(i.size)}</b></div>`).join('')}</div>
    ${hasRecycle ? '<div class="m-warn danger">包含「回收站」：清空后里面的文件将无法恢复，请确认没有还要用的东西。</div>' : ''}
    ${hasAdmin && state.overview && !state.overview.admin ? '<div class="m-warn">当前是普通权限，标记「需管理员」的项目可能会被跳过，想要清得更干净可以在左下角以管理员身份重启。</div>' : ''}
    <div class="m-total"><span>预计释放</span><b>${fmtSize(t.selSize)}</b></div>
    <div class="m-actions">
      <button class="btn ghost" id="m-cancel">再想想</button>
      <button class="btn" id="m-ok">确认清理</button>
    </div>`;
  openModal(html);
  $('#m-cancel').addEventListener('click', closeModal);
  $('#m-ok').addEventListener('click', () => {
    closeModal();
    doJunkClean(chosen.map((i) => i.id));
  });
}

async function doJunkClean(ids) {
  const j = state.junk;
  j.cleaning = true;
  const overlay = openModal(`
    <h3>正在清理…</h3>
    <p class="m-sub" id="clean-label">准备中…</p>
    <div class="progress" id="clean-bar"><i style="width:0%"></i></div>`);
  const labelEl = $('#clean-label', overlay);
  const barEl = $('#clean-bar', overlay);
  try {
    const job = await runJob('junk_clean', { ids }, (jb) => {
      if (jb.progress) {
        labelEl.textContent = jb.progress.label || '正在清理…';
        const pct = typeof jb.progress.pct === 'number' ? jb.progress.pct : 0;
        barEl.classList.toggle('indeterminate', typeof jb.progress.pct !== 'number');
        barEl.firstElementChild.style.width = pct + '%';
      }
    });
    if (job.status !== 'done') throw new Error(job.error || '清理失败');
    showCleanResult(job.result);
  } catch (e) {
    closeModal();
    toast('清理失败：' + e.message, 'err');
  } finally {
    j.cleaning = false;
  }
}

function showCleanResult(res) {
  const items = (res.items || []).filter((i) => i.freed > 0 || i.deleted > 0);
  const html = `
    <div class="result-big">
      <div class="result-emoji"><svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M8 12.5l2.7 2.7L16 9.5"/></svg></div>
      <div class="rb-num">${fmtSize(res.freed)}</div>
      <div class="rb-cap">清理完成，共删除 ${res.deleted} 项${res.skipped ? '，跳过 ' + res.skipped + ' 项（正在使用或无权限）' : ''}</div>
    </div>
    ${items.length ? `<div class="m-list">${items.map((i) => `<div class="ml-row"><span>${esc(i.title)}</span><b>${fmtSize(i.freed)}</b></div>`).join('')}</div>` : ''}
    <div class="m-actions"><button class="btn" id="m-done">完成</button></div>`;
  openModal(html);
  $('#m-done').addEventListener('click', () => {
    closeModal();
    state.junk.result = null;
    state.junk.selected = new Set();
    state.history.items = null;
    startJunkScan();
  });
}

/* ================================================================== 大文件 */
function driveButtons(active, idPrefix) {
  const disks = (state.overview && state.overview.disks) || [];
  return disks
    .map(
      (d) =>
        `<button data-drive="${d.letter}" class="${d.letter === active ? 'on' : ''}">${d.letter}:\\</button>`
    )
    .join('');
}

function renderBig() {
  const root = $('#view-big');
  const b = state.big;
  if (!b.drive) {
    const disks = (state.overview && state.overview.disks) || [];
    b.drive = (disks.find((d) => d.letter === 'C') || disks[0] || { letter: 'C' }).letter;
  }
  const minOpts = [
    [50, '50 MB'],
    [100, '100 MB'],
    [500, '500 MB'],
    [1024, '1 GB'],
  ];
  let html = `<div class="card toolbar">
    <span class="label">扫描位置</span>
    <div class="seg" id="big-drives">${driveButtons(b.drive, 'big')}</div>
    <span class="label" style="margin-left:6px">大于</span>
    <div class="seg" id="big-mins">${minOpts.map(([v, t]) => `<button data-min="${v}" class="${v === b.minMb ? 'on' : ''}">${t}</button>`).join('')}</div>
    <div class="spacer"></div>
    <button class="btn" id="big-scan-btn" ${b.scanning ? 'disabled' : ''}>${b.scanning ? '<span class="spinner"></span> 扫描中' : '开始扫描'}</button>
  </div>`;

  if (b.scanning) {
    html += progressCard('big-progress', b.progress, '正在扫描大文件…', 'big');
  } else if (b.result) {
    const r = b.result;
    const selItems = r.items.filter((i) => b.selected.has(i.path));
    const selSize = selItems.reduce((s, i) => s + i.size, 0);
    html += `<div class="summary-row"><span class="big">${r.found}</span><span class="sub">个大于 ${fmtSize(r.min_size)} 的文件，合计 ${fmtSize(r.total_bytes)}（扫描了 ${r.scanned} 个文件）</span></div>`;
    if (r.items.length === 0) {
      html += `<div class="card empty-state"><div class="em-ico">🎉</div><div class="em-title">这个位置没有大文件</div><div class="em-sub">换个位置或者把阈值调小试试</div></div>`;
    } else {
      html += `<div class="card" style="padding:8px 4px">
        <div class="list-head big-grid"><span></span><span>文件</span><span style="text-align:right">大小</span><span>修改时间</span><span></span></div>
        ${r.items
          .map(
            (it) => `<div class="list-row big-grid">
              <input type="checkbox" class="cb big-check" data-path="${esc(it.path)}" ${b.selected.has(it.path) ? 'checked' : ''}>
              <div class="col-name"><div class="nm">${esc(it.name)}</div><div class="pt" title="${esc(it.path)}">${esc(it.path)}</div></div>
              <div class="col-size">${fmtSize(it.size)}</div>
              <div class="col-date">${fmtDate(it.mtime)}</div>
              <button class="icon-btn big-reveal" data-path="${esc(it.path)}" title="在资源管理器中显示">${REVEAL_SVG}</button>
            </div>`
          )
          .join('')}
      </div>`;
      html += `<div class="action-bar">
        <div class="action-info">已选 <span class="sel-count">${selItems.length}</span> 个 · 共 <b>${fmtSize(selSize)}</b></div>
        <div class="action-btns">
          <button class="btn ghost" id="big-clear" ${selItems.length ? '' : 'disabled'}>清空选择</button>
          <button class="btn soft" id="big-recycle" ${selItems.length ? '' : 'disabled'}>移入回收站</button>
          <button class="btn danger-soft" id="big-delete" ${selItems.length ? '' : 'disabled'}>永久删除</button>
        </div>
      </div>`;
    }
  } else {
    html += `<div class="card empty-state" style="margin-top:14px">
      <div class="em-ico">📦</div>
      <div class="em-title">选一个磁盘，找出占空间的大文件</div>
      <div class="em-sub">扫描只读，不会修改任何文件；删除前还会再让你确认一次</div>
    </div>`;
  }
  root.innerHTML = html;

  $$('#big-drives button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (b.scanning) return;
      b.drive = btn.dataset.drive;
      renderBig();
    })
  );
  $$('#big-mins button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (b.scanning) return;
      b.minMb = Number(btn.dataset.min);
      renderBig();
    })
  );
  const scanBtn = $('#big-scan-btn', root);
  if (scanBtn) scanBtn.addEventListener('click', () => startBigScan());
  $$('.big-check', root).forEach((cb) =>
    cb.addEventListener('change', () => {
      if (cb.checked) b.selected.add(cb.dataset.path);
      else b.selected.delete(cb.dataset.path);
      renderBig();
    })
  );
  $$('.big-reveal', root).forEach((btn) =>
    btn.addEventListener('click', () => api('/api/open', { path: btn.dataset.path, reveal: true }))
  );
  const clearBtn = $('#big-clear', root);
  if (clearBtn)
    clearBtn.addEventListener('click', () => {
      b.selected = new Set();
      renderBig();
    });
  const recBtn = $('#big-recycle', root);
  if (recBtn) recBtn.addEventListener('click', () => deleteBigSelected(true));
  const delBtn = $('#big-delete', root);
  if (delBtn) delBtn.addEventListener('click', () => deleteBigSelected(false));
}

async function startBigScan() {
  const b = state.big;
  if (b.scanning) return;
  b.scanning = true;
  b.result = null;
  b.selected = new Set();
  b.progress = { label: '准备扫描…', pct: null };
  renderBig();
  try {
    const job = await runJob(
      'big_scan',
      { roots: [b.drive + ':\\'], min_mb: b.minMb },
      (jb) => {
        b.progress = jb.progress;
        renderBig();
      },
      'big'
    );
    if (job.status !== 'done') throw new Error(job.error || '扫描被取消');
    b.result = job.result;
  } catch (e) {
    toast(String(e.message).includes('取消') ? '已取消' : '扫描失败：' + e.message, String(e.message).includes('取消') ? '' : 'err');
  } finally {
    b.scanning = false;
    b.progress = null;
    renderBig();
  }
}

function deleteBigSelected(recycle) {
  const b = state.big;
  const items = b.result.items.filter((i) => b.selected.has(i.path));
  if (!items.length) return;
  const size = items.reduce((s, i) => s + i.size, 0);
  const html = `
    <h3>${recycle ? '把 ' + items.length + ' 个文件移到回收站？' : '永久删除这 ' + items.length + ' 个文件？'}</h3>
    <p class="m-sub">${recycle ? '文件会进入回收站，之后还能从回收站还原；清空回收站后才真正释放空间。' : '文件会被直接删除，不进回收站，删除后无法恢复。'}</p>
    ${!recycle ? '<div class="m-warn danger">永久删除不可恢复，请确认这些文件都不再需要。</div>' : ''}
    <div class="m-list">${items.slice(0, 30).map((i) => `<div class="ml-row"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.name)}</span><b>${fmtSize(i.size)}</b></div>`).join('')}${items.length > 30 ? `<div class="ml-row"><span>… 还有 ${items.length - 30} 个</span></div>` : ''}</div>
    <div class="m-total"><span>共 ${items.length} 个文件</span><b>${fmtSize(size)}</b></div>
    <div class="m-actions">
      <button class="btn ghost" id="m-cancel">取消</button>
      <button class="btn ${recycle ? '' : 'danger'}" id="m-ok">${recycle ? '移入回收站' : '永久删除'}</button>
    </div>`;
  openModal(html);
  $('#m-cancel').addEventListener('click', closeModal);
  $('#m-ok').addEventListener('click', async () => {
    const btn = $('#m-ok');
    const cancelBtn = $('#m-cancel');
    btn.disabled = true;
    btn.textContent = recycle ? '正在移入回收站…' : '正在删除…';
    if (cancelBtn) cancelBtn.disabled = true;
    try {
      const res = await api('/api/bigfiles/delete', { paths: items.map((i) => i.path), items: items.map((i) => ({ path: i.path, size: i.size, mtime: i.mtime })), recycle });
      const okPaths = new Set(items.slice(0, res.ok).map((i) => i.path));
      b.result.items = b.result.items.filter((i) => !b.selected.has(i.path));
      b.selected = new Set();
      closeModal();
      if (recycle) toast(`已把 ${res.ok} 个文件移到回收站${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}`, res.fail ? '' : 'ok');
      else toast(`已永久删除 ${res.ok} 个文件，释放 ${fmtSize(res.freed)}${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}`, res.fail ? '' : 'ok');
      renderBig();
    } catch (e) {
      closeModal();
      toast('删除失败：' + e.message, 'err');
    }
  });
}

/* ================================================================== 长期未用 */
const STALE_ADVICE = {
  delete: { label: '推荐删除', cls: 'rec' },
  caution: { label: '谨慎', cls: 'warn' },
  keep: { label: '建议保留', cls: 'keep' },
};

function ageText(days) {
  const d = Math.max(1, Number(days) || 0);
  if (d < 30) return `${Math.round(d)} 天`;
  if (d < 365) return `${Math.floor(d / 30)} 个月`;
  const y = Math.floor(d / 365);
  const m = Math.floor((d % 365) / 30);
  return `${y} 年${m ? ' ' + m + ' 个月' : ''}`;
}

function staleScopeLabel(scope) {
  if (scope === 'user') return '用户文件夹';
  return scope + ':\\';
}

function renderStale() {
  const root = $('#view-stale');
  const s = state.stale;
  const dayOpts = [
    [90, '3 个月'],
    [180, '6 个月'],
    [365, '1 年'],
    [730, '2 年'],
    [1095, '3 年'],
  ];
  const minOpts = [
    [1, '1 MB'],
    [10, '10 MB'],
    [50, '50 MB'],
    [100, '100 MB'],
  ];
  const scopes = ['user'].concat(((state.overview && state.overview.disks) || []).map((d) => d.letter));
  const allOn = scopes.every((sc) => s.scopes.includes(sc));

  let html = `<div class="card toolbar">
    <div class="tb-group"><span class="label">扫描位置 <span class="label-tip">可多选</span></span>
      <div class="seg" id="stale-scopes">${scopes
        .map((sc) => `<button data-scope="${esc(sc)}" class="${s.scopes.includes(sc) ? 'on' : ''}">${esc(staleScopeLabel(sc))}</button>`)
        .join('')}</div>
      <button class="link-btn" id="stale-all">${allOn ? '取消全选' : '全选'}</button>
    </div>
    <div class="tb-group"><span class="label">超过</span>
      <div class="seg" id="stale-days">${dayOpts.map(([v, t]) => `<button data-days="${v}" class="${v === s.days ? 'on' : ''}">${t}</button>`).join('')}</div>
    </div>
    <div class="tb-group"><span class="label">大于</span>
      <div class="seg" id="stale-mins">${minOpts.map(([v, t]) => `<button data-min="${v}" class="${v === s.minMb ? 'on' : ''}">${t}</button>`).join('')}</div>
    </div>
    <div class="spacer"></div>
    <button class="btn" id="stale-scan-btn" ${s.scanning || !s.scopes.length ? 'disabled' : ''} title="${s.scopes.length ? '' : '至少选一个扫描位置'}">${s.scanning ? '<span class="spinner"></span> 查找中' : '开始查找'}</button>
  </div>`;

  if (!s.scopes.length && !s.scanning) {
    html += `<div class="tip-bar" style="margin-top:12px"><span>还没有选扫描位置，点上面的「用户文件夹」或盘符按钮选一个或多个位置，再点「开始查找」。</span></div>`;
  }

  html += `<div class="tip-bar info" style="margin-top:12px">
    <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>
    <span>按「最后使用时间」（修改时间与访问时间取较晚者）筛选；文件作用与删除建议由扩展名和所在目录推断，仅供参考，删除前请再确认。</span>
  </div>`;

  if (s.scanning) {
    html += progressCard('stale-progress', s.progress, '正在查找长期未用的文件…', 'stale');
  } else if (s.result) {
    const r = s.result;
    const counts = { all: r.items.length, delete: 0, caution: 0, keep: 0 };
    r.items.forEach((i) => {
      counts[i.advice] = (counts[i.advice] || 0) + 1;
    });
    if (s.filter !== 'all' && !counts[s.filter]) s.filter = 'all';
    const shown = r.items.filter((i) => s.filter === 'all' || i.advice === s.filter);
    const selItems = r.items.filter((i) => s.selected.has(i.path));
    const selSize = selItems.reduce((sum, i) => sum + i.size, 0);

    html += `<div class="summary-row"><span class="big">${r.found}</span><span class="sub">个超过 ${esc(ageText(r.days))}没动过、大于 ${fmtSize(r.min_size)} 的文件，合计 ${fmtSize(r.total_bytes)}（扫描了 ${r.scanned} 个文件）</span></div>`;
    if (r.items.length === 0) {
      html += `<div class="card empty-state"><div class="em-ico">🕰️</div><div class="em-title">这个范围里没有长期未用的文件</div><div class="em-sub">可以换个位置，或者把时间、大小条件放宽一点试试</div></div>`;
    } else {
      const tabs = [
        ['all', '全部'],
        ['delete', '推荐删除'],
        ['caution', '谨慎'],
        ['keep', '建议保留'],
      ];
      html += `<div class="stale-tabs">
        <div class="seg stale-filter" id="stale-filter">${tabs
          .map(([k, t]) => `<button data-f="${k}" class="${s.filter === k ? 'on' : ''}">${t} ${counts[k] || 0}</button>`)
          .join('')}</div>
        <span class="stale-note">${r.found > r.items.length ? `共找到 ${r.found} 个，按大小列出前 ${r.items.length} 个` : '勾选要删除的文件，底部可以一键移到回收站或永久删除'}</span>
      </div>`;
      const allChecked = shown.length > 0 && shown.every((i) => s.selected.has(i.path));
      html += `<div class="card" style="padding:8px 4px">
        <div class="list-head stale-grid">
          <input type="checkbox" class="cb" id="stale-check-all" ${allChecked ? 'checked' : ''} title="全选当前筛选结果">
          <span>文件</span><span style="text-align:right">大小</span><span>最后使用</span><span>文件作用与建议</span><span>是否删除</span><span></span>
        </div>
        ${shown
          .map((it) => {
            const adv = STALE_ADVICE[it.advice] || STALE_ADVICE.caution;
            return `<div class="list-row stale-grid">
              <input type="checkbox" class="cb stale-check" data-path="${esc(it.path)}" ${s.selected.has(it.path) ? 'checked' : ''}>
              <div class="col-name"><div class="nm" title="${esc(it.name)}">${esc(it.name)}</div><div class="pt" title="${esc(it.path)}">${esc(it.path)}</div></div>
              <div class="col-size">${fmtSize(it.size)}</div>
              <div class="col-date"><div>${fmtDate(it.last_used).slice(0, 10)}</div><div class="age">约 ${ageText(it.age_days)}没用</div></div>
              <div class="st-purpose">
                <div class="st-line1"><span class="st-cat">${esc(it.category)}</span><span class="st-desc" title="${esc(it.purpose)}">${esc(it.purpose)}</span></div>
                <div class="st-reason" title="${esc(it.reason)}">建议理由：${esc(it.reason)}</div>
              </div>
              <div class="st-advice"><span class="badge ${adv.cls}" title="${esc(it.reason)}">${adv.label}</span></div>
              <button class="icon-btn stale-reveal" data-path="${esc(it.path)}" title="在资源管理器中显示">${REVEAL_SVG}</button>
            </div>`;
          })
          .join('')}
      </div>`;
      html += `<div class="action-bar">
        <div class="action-info">已选 <span class="sel-count">${selItems.length}</span> 个 · 共 <b>${fmtSize(selSize)}</b></div>
        <div class="action-btns">
          <button class="btn ghost" id="stale-clear" ${selItems.length ? '' : 'disabled'}>清空选择</button>
          <button class="btn soft" id="stale-recycle" ${selItems.length ? '' : 'disabled'}>移入回收站</button>
          <button class="btn danger-soft" id="stale-delete" ${selItems.length ? '' : 'disabled'}>永久删除</button>
        </div>
      </div>`;
    }
  } else {
    html += `<div class="card empty-state" style="margin-top:14px">
      <div class="em-ico">🕰️</div>
      <div class="em-title">找找很久没动过的文件</div>
      <div class="em-sub">选好位置、时间和大小，点「开始查找」；扫描只读，不会改动任何文件</div>
    </div>`;
  }
  root.innerHTML = html;

  $$('#stale-scopes button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (s.scanning) return;
      const sc = btn.dataset.scope;
      const i = s.scopes.indexOf(sc);
      if (i >= 0) s.scopes.splice(i, 1);
      else s.scopes.push(sc);
      renderStale();
    })
  );
  const staleAllBtn = $('#stale-all', root);
  if (staleAllBtn)
    staleAllBtn.addEventListener('click', () => {
      if (s.scanning) return;
      s.scopes = allOn ? [] : scopes.slice();
      renderStale();
    });
  $$('#stale-days button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (s.scanning) return;
      s.days = Number(btn.dataset.days);
      renderStale();
    })
  );
  $$('#stale-mins button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (s.scanning) return;
      s.minMb = Number(btn.dataset.min);
      renderStale();
    })
  );
  const scanBtn = $('#stale-scan-btn', root);
  if (scanBtn) scanBtn.addEventListener('click', () => startStaleScan());
  $$('#stale-filter button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      s.filter = btn.dataset.f;
      renderStale();
    })
  );
  const checkAll = $('#stale-check-all', root);
  if (checkAll) {
    const r = s.result;
    const shown = r.items.filter((i) => s.filter === 'all' || i.advice === s.filter);
    const some = shown.some((i) => s.selected.has(i.path));
    if (some && !shown.every((i) => s.selected.has(i.path))) checkAll.indeterminate = true;
    checkAll.addEventListener('change', () => {
      if (checkAll.checked) shown.forEach((i) => s.selected.add(i.path));
      else shown.forEach((i) => s.selected.delete(i.path));
      renderStale();
    });
  }
  $$('.stale-check', root).forEach((cb) =>
    cb.addEventListener('change', () => {
      if (cb.checked) s.selected.add(cb.dataset.path);
      else s.selected.delete(cb.dataset.path);
      renderStale();
    })
  );
  $$('.stale-reveal', root).forEach((btn) =>
    btn.addEventListener('click', () => api('/api/open', { path: btn.dataset.path, reveal: true }))
  );
  const clearBtn = $('#stale-clear', root);
  if (clearBtn)
    clearBtn.addEventListener('click', () => {
      s.selected = new Set();
      renderStale();
    });
  const recBtn = $('#stale-recycle', root);
  if (recBtn) recBtn.addEventListener('click', () => deleteStaleSelected(true));
  const delBtn = $('#stale-delete', root);
  if (delBtn) delBtn.addEventListener('click', () => deleteStaleSelected(false));
}

async function startStaleScan(customRoots) {
  const s = state.stale;
  if (s.scanning) return;
  let roots = customRoots;
  if (!roots) {
    roots = [];
    for (const sc of s.scopes) {
      if (sc === 'user') roots.push(...((state.overview && state.overview.user_folders) || []).map((f) => f.path));
      else roots.push(sc + ':\\');
    }
  }
  if (!roots || !roots.length) {
    toast('先选至少一个扫描位置', 'err');
    return;
  }
  s.scanning = true;
  s.result = null;
  s.selected = new Set();
  s.filter = 'all';
  s.progress = { label: '准备查找…', pct: null };
  renderStale();
  try {
    const job = await runJob(
      'stale_scan',
      { roots, days: s.days, min_mb: s.minMb },
      (jb) => {
        s.progress = jb.progress;
        renderStale();
      },
      'stale'
    );
    if (job.status !== 'done') throw new Error(job.error || '扫描被取消');
    s.result = job.result;
    // 默认勾选「推荐删除」的文件，其它由用户自己决定
    s.selected = new Set(job.result.items.filter((i) => i.advice === 'delete').map((i) => i.path));
  } catch (e) {
    toast(String(e.message).includes('取消') ? '已取消' : '查找失败：' + e.message, String(e.message).includes('取消') ? '' : 'err');
  } finally {
    s.scanning = false;
    s.progress = null;
    renderStale();
  }
}

function deleteStaleSelected(recycle) {
  const s = state.stale;
  const items = s.result.items.filter((i) => s.selected.has(i.path));
  if (!items.length) return;
  const size = items.reduce((sum, i) => sum + i.size, 0);
  const keepCount = items.filter((i) => i.advice === 'keep').length;
  const html = `
    <h3>${recycle ? '把 ' + items.length + ' 个旧文件移到回收站？' : '永久删除这 ' + items.length + ' 个旧文件？'}</h3>
    <p class="m-sub">${recycle ? '文件会进入回收站，之后还能从回收站还原；清空回收站后才真正释放空间。' : '文件会被直接删除，不进回收站，删除后无法恢复。'}</p>
    ${!recycle ? '<div class="m-warn danger">永久删除不可恢复，请确认这些文件都不再需要。</div>' : ''}
    ${keepCount ? `<div class="m-warn">所选中包含 ${keepCount} 个「建议保留」的个人文件（文档/照片/代码等），请再确认一次。</div>` : ''}
    <div class="m-list">${items
      .slice(0, 30)
      .map((i) => `<div class="ml-row"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.name)}</span><b>${fmtSize(i.size)}</b></div>`)
      .join('')}${items.length > 30 ? `<div class="ml-row"><span>… 还有 ${items.length - 30} 个</span></div>` : ''}</div>
    <div class="m-total"><span>共 ${items.length} 个文件</span><b>${fmtSize(size)}</b></div>
    <div class="m-actions">
      <button class="btn ghost" id="m-cancel">取消</button>
      <button class="btn ${recycle ? '' : 'danger'}" id="m-ok">${recycle ? '移入回收站' : '永久删除'}</button>
    </div>`;
  openModal(html);
  $('#m-cancel').addEventListener('click', closeModal);
  $('#m-ok').addEventListener('click', async () => {
    const btn = $('#m-ok');
    const cancelBtn = $('#m-cancel');
    btn.disabled = true;
    btn.textContent = recycle ? '正在移入回收站…' : '正在删除…';
    if (cancelBtn) cancelBtn.disabled = true;
    try {
      const res = await api('/api/stale/delete', { paths: items.map((i) => i.path), items: items.map((i) => ({ path: i.path, size: i.size, mtime: i.mtime })), recycle });
      s.result.items = s.result.items.filter((i) => !s.selected.has(i.path));
      s.result.found = Math.max(0, s.result.found - (res.ok || 0));
      s.result.total_bytes = Math.max(0, s.result.total_bytes - (recycle ? res.size || size : res.freed || 0));
      s.selected = new Set();
      closeModal();
      if (recycle) toast(`已把 ${res.ok} 个文件移到回收站${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}`, res.fail ? '' : 'ok');
      else toast(`已永久删除 ${res.ok} 个文件，释放 ${fmtSize(res.freed)}${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}`, res.fail ? '' : 'ok');
      renderStale();
    } catch (e) {
      closeModal();
      toast('删除失败：' + e.message, 'err');
    }
  });
}

/* ================================================================== 重复文件 */
function renderDup() {
  const root = $('#view-dup');
  const d = state.dup;
  const disks = (state.overview && state.overview.disks) || [];
  if (!d.inited) {
    d.inited = true;
    d.drives = [(disks.find((x) => x.letter === 'C') || disks[0] || { letter: 'C' }).letter];
  }
  const driveLetters = disks.length ? disks.map((x) => x.letter) : ['C'];
  const allOn = driveLetters.length > 0 && driveLetters.every((l) => d.drives.includes(l));
  const minOpts = [
    [1, '1 MB'],
    [10, '10 MB'],
    [50, '50 MB'],
  ];
  let html = `<div class="card toolbar">
    <span class="label">扫描位置 <span class="label-tip">可多选</span></span>
    <div class="seg" id="dup-drives">${driveLetters
      .map((l) => `<button data-drive="${l}" class="${d.drives.includes(l) ? 'on' : ''}">${l}:\\</button>`)
      .join('')}</div>
    <button class="link-btn" id="dup-all">${allOn ? '取消全选' : '全选磁盘'}</button>
    <span class="label" style="margin-left:2px">大于</span>
    <div class="seg" id="dup-mins">${minOpts.map(([v, t]) => `<button data-min="${v}" class="${v === d.minMb ? 'on' : ''}">${t}</button>`).join('')}</div>
    <div class="spacer"></div>
    <button class="btn" id="dup-scan-btn" ${d.scanning || !d.drives.length ? 'disabled' : ''} title="${d.drives.length ? '' : '至少选一个磁盘'}">${d.scanning ? '<span class="spinner"></span> 扫描中' : '开始扫描'}</button>
  </div>`;
  if (!d.drives.length && !d.scanning) {
    html += `<div class="tip-bar" style="margin-top:12px"><span>还没有选磁盘，点上面的盘符按钮选一个或多个磁盘，再点「开始扫描」。</span></div>`;
  }

  if (d.scanning) {
    html += progressCard('dup-progress', d.progress, '正在扫描重复文件…', 'dup');
  } else if (d.result) {
    const r = d.result;
    const allFiles = r.groups.flatMap((g) => g.files.map((f) => f.path));
    const selFiles = allFiles.filter((p) => d.selected.has(p));
    const selSize = r.groups.reduce(
      (s, g) => s + g.files.filter((f) => d.selected.has(f.path)).reduce((x, f) => x + (f.alloc || g.size), 0),
      0
    );
    html += `<div class="summary-row"><span class="big">${fmtSize(r.total_wasted)}</span><span class="sub">可节省 · 发现 ${r.group_count} 组重复文件（扫描了 ${r.scanned} 个文件）</span></div>`;
    if (!r.groups.length) {
      html += `<div class="card empty-state"><div class="em-ico">✨</div><div class="em-title">没有发现重复文件</div><div class="em-sub">这个位置很干净，换个磁盘或把阈值调小再试试</div></div>`;
    } else {
      html += r.groups
        .map((g, gi) => {
          const selInGroup = g.files.filter((f) => d.selected.has(f.path)).length;
          const saveInGroup = g.files
            .filter((f) => d.selected.has(f.path))
            .reduce((x, f) => x + (f.alloc || g.size), 0);
          return `<div class="card dup-group">
            <div class="dup-head">
              <span class="g-title">第 ${gi + 1} 组</span>
              <span class="g-meta">${g.count} 个文件 · 每个 ${fmtSize(g.size)} · 内容相同</span>
              <span class="g-save">可节省 ${fmtSize(saveInGroup)}</span>
            </div>
            ${
              g.protected_only
                ? '<div class="tip-bar" style="margin:0 0 10px"><span>这一组都是程序或系统文件，默认不勾选；删掉可能影响对应软件运行。</span></div>'
                : ''
            }
            ${g.files
              .map(
                (f, fi) => `<div class="dup-file">
                  <input type="checkbox" class="cb dup-check" data-path="${esc(f.path)}" ${d.selected.has(f.path) ? 'checked' : ''}>
                  <div class="f-main">
                    <div class="f-name">${esc(f.name)} ${f.protected ? '<span class="badge admin">程序/系统</span>' : ''} ${f.path === g.keep && !d.selected.has(f.path) ? '<span class="badge keep">保留这份</span>' : ''}</div>
                    <div class="f-path" title="${esc(f.path)}">${esc(f.path)}</div>
                  </div>
                  <div class="f-date">${fmtDate(f.mtime)}</div>
                  <button class="icon-btn dup-reveal" data-path="${esc(f.path)}" title="在资源管理器中显示">${REVEAL_SVG}</button>
                </div>`
              )
              .join('')}
          </div>`;
        })
        .join('');
      html += `<div class="action-bar">
        <div class="action-info">已选 <span class="sel-count">${selFiles.length}</span> 个 · 可节省 <b>${fmtSize(selSize)}</b></div>
        <div class="action-btns">
          <button class="btn ghost" id="dup-clear" ${selFiles.length ? '' : 'disabled'}>清空选择</button>
          <button class="btn soft" id="dup-recycle" ${selFiles.length ? '' : 'disabled'}>移入回收站</button>
          <button class="btn danger-soft" id="dup-delete" ${selFiles.length ? '' : 'disabled'}>永久删除</button>
        </div>
      </div>`;
    }
  } else {
    html += `<div class="card empty-state" style="margin-top:14px">
      <div class="em-ico">🧬</div>
      <div class="em-title">找出电脑里一模一样的文件</div>
      <div class="em-sub">先按文件大小粗筛，再比对头部哈希和完整 SHA-256，每组默认帮你勾选要删的副本</div>
    </div>`;
  }
  root.innerHTML = html;

  $$('#dup-drives button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (d.scanning) return;
      const l = btn.dataset.drive;
      const i = d.drives.indexOf(l);
      if (i >= 0) d.drives.splice(i, 1);
      else d.drives.push(l);
      renderDup();
    })
  );
  const allBtn = $('#dup-all', root);
  if (allBtn)
    allBtn.addEventListener('click', () => {
      if (d.scanning) return;
      const all = disks.length ? disks.map((x) => x.letter) : ['C'];
      d.drives = all.every((l) => d.drives.includes(l)) ? [] : all.slice();
      renderDup();
    });
  $$('#dup-mins button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      if (d.scanning) return;
      d.minMb = Number(btn.dataset.min);
      renderDup();
    })
  );
  const scanBtn = $('#dup-scan-btn', root);
  if (scanBtn) scanBtn.addEventListener('click', () => startDupScan());
  $$('.dup-check', root).forEach((cb) =>
    cb.addEventListener('change', () => {
      if (cb.checked) d.selected.add(cb.dataset.path);
      else d.selected.delete(cb.dataset.path);
      renderDup();
    })
  );
  $$('.dup-reveal', root).forEach((btn) =>
    btn.addEventListener('click', () => api('/api/open', { path: btn.dataset.path, reveal: true }))
  );
  const clearBtn = $('#dup-clear', root);
  if (clearBtn)
    clearBtn.addEventListener('click', () => {
      d.selected = new Set();
      renderDup();
    });
  const recBtn = $('#dup-recycle', root);
  if (recBtn) recBtn.addEventListener('click', () => deleteDupSelected(true));
  const delBtn = $('#dup-delete', root);
  if (delBtn) delBtn.addEventListener('click', () => deleteDupSelected(false));
}

async function startDupScan() {
  const d = state.dup;
  if (d.scanning) return;
  if (!d.drives.length) {
    toast('先选至少一个磁盘', 'err');
    return;
  }
  const roots = d.drives.slice().sort().map((l) => l + ':\\');
  d.scanning = true;
  d.result = null;
  d.selected = new Set();
  d.progress = { label: '准备扫描…', pct: null };
  renderDup();
  try {
    const job = await runJob(
      'dup_scan',
      { roots, min_mb: d.minMb },
      (jb) => {
        d.progress = jb.progress;
        renderDup();
      },
      'dup'
    );
    if (job.status !== 'done') throw new Error(job.error || '扫描被取消');
    d.result = job.result;
    // 每组保留建议的那份；程序/系统文件默认不勾选，避免删掉程序依赖
    d.selected = new Set();
    for (const g of d.result.groups) {
      g.files.forEach((f) => {
        if (!f.protected && f.path !== g.keep) d.selected.add(f.path);
      });
    }
  } catch (e) {
    toast(String(e.message).includes('取消') ? '已取消' : '扫描失败：' + e.message, String(e.message).includes('取消') ? '' : 'err');
  } finally {
    d.scanning = false;
    d.progress = null;
    renderDup();
  }
}

function deleteDupSelected(recycle) {
  const d = state.dup;
  const items = [];
  let size = 0;
  for (const g of d.result.groups) {
    for (const f of g.files) {
      if (d.selected.has(f.path)) {
        items.push({ path: f.path, size: g.size, mtime: f.mtime });
        size += g.size;
      }
    }
  }
  const paths = items.map((x) => x.path);
  if (!items.length) return;
  const html = `
    <h3>${recycle ? '把 ' + paths.length + ' 个重复文件移到回收站？' : '永久删除这 ' + paths.length + ' 个重复文件？'}</h3>
    <p class="m-sub">${recycle ? '每组至少会保留一份（没勾选的那个），移到回收站后仍可还原。' : '每组没勾选的那份会保留，勾选的这些会被直接删除且无法恢复。'}</p>
    ${!recycle ? '<div class="m-warn danger">永久删除不可恢复，请确认每组保留的那份没有问题。</div>' : ''}
    <div class="m-list">${paths.slice(0, 30).map((p) => `<div class="ml-row"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.split('\\').pop())}</span></div>`).join('')}${paths.length > 30 ? `<div class="ml-row"><span>… 还有 ${paths.length - 30} 个</span></div>` : ''}</div>
    <div class="m-total"><span>共 ${paths.length} 个文件</span><b>${fmtSize(size)}</b></div>
    <div class="m-actions">
      <button class="btn ghost" id="m-cancel">取消</button>
      <button class="btn ${recycle ? '' : 'danger'}" id="m-ok">${recycle ? '移入回收站' : '永久删除'}</button>
    </div>`;
  openModal(html);
  $('#m-cancel').addEventListener('click', closeModal);
  $('#m-ok').addEventListener('click', async () => {
    const btn = $('#m-ok');
    const cancelBtn = $('#m-cancel');
    btn.disabled = true;
    btn.textContent = recycle ? '正在移入回收站…' : '正在删除…';
    if (cancelBtn) cancelBtn.disabled = true;
    try {
      const res = await api('/api/duplicates/delete', { paths, items, recycle });
      closeModal();
      toast(recycle ? `已把 ${res.ok} 个文件移到回收站${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}` : `已删除 ${res.ok} 个文件，释放 ${fmtSize(res.freed)}${res.fail ? '，' + res.fail + ' 个失败' : ''}${res.blocked ? '，' + res.blocked + ' 个受保护已跳过' : ''}${res.changed ? '，' + res.changed + ' 个已变化已跳过' : ''}`, res.fail ? '' : 'ok');
      startDupScan();
    } catch (e) {
      closeModal();
      toast('删除失败：' + e.message, 'err');
    }
  });
}

/* ================================================================== 磁盘分析 */
const TM_COLORS = ['#4f7d68', '#6b8f7a', '#5d7f8f', '#b08a4f', '#a9714f', '#5f6f9a', '#7c6f9c', '#9c6b7a', '#6f8a5f', '#8a9a5b', '#4f8a8f', '#a8905f', '#5f8f7f', '#9a7f5f'];
function colorFor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return TM_COLORS[h % TM_COLORS.length];
}

function squarify(items, x, y, w, h) {
  const out = [];
  const list = items.filter((i) => i.size > 0).slice();
  if (!list.length) return out;
  const total = list.reduce((s, i) => s + i.size, 0);
  let rest = list.map((i) => ({ item: i, area: (i.size / total) * w * h }));
  let rect = { x, y, w, h };
  const worst = (row, side) => {
    const sum = row.reduce((s, r) => s + r.area, 0);
    const max = Math.max(...row.map((r) => r.area));
    const min = Math.min(...row.map((r) => r.area));
    return Math.max((side * side * max) / (sum * sum), (sum * sum) / (side * side * min));
  };
  while (rest.length) {
    const side = Math.min(rect.w, rect.h);
    const row = [rest[0]];
    rest = rest.slice(1);
    while (rest.length) {
      const cand = rest[0];
      const cur = worst(row, side);
      const nxt = worst(row.concat([cand]), side);
      if (nxt <= cur) {
        row.push(cand);
        rest.shift();
      } else break;
    }
    const rowArea = row.reduce((s, r) => s + r.area, 0);
    if (rect.w >= rect.h) {
      const cw = rowArea / rect.h;
      let cy = rect.y;
      for (const r of row) {
        const rh = r.area / cw;
        out.push({ item: r.item, x: rect.x, y: cy, w: cw, h: rh });
        cy += rh;
      }
      rect = { x: rect.x + cw, y: rect.y, w: rect.w - cw, h: rect.h };
    } else {
      const rh = rowArea / rect.w;
      let cx = rect.x;
      for (const r of row) {
        const cw = r.area / rh;
        out.push({ item: r.item, x: cx, y: rect.y, w: cw, h: rh });
        cx += cw;
      }
      rect = { x: rect.x, y: rect.y + rh, w: rect.w, h: rect.h - rh };
    }
  }
  return out;
}

function parentPath(p) {
  if (!p) return '';
  const norm = p.replace(/[\\/]+$/, '');
  const idx = Math.max(norm.lastIndexOf('\\'), norm.lastIndexOf('/'));
  if (idx <= 2) return norm.slice(0, 3);
  return norm.slice(0, idx);
}

function renderDisk() {
  const root = $('#view-disk');
  const dk = state.disk;
  const disks = (state.overview && state.overview.disks) || [];
  if (!dk.path) dk.path = 'C:\\';
  const quick = disks.map((d) => `${d.letter}:\\`).concat(['%USERPROFILE%', '%LOCALAPPDATA%']);
  let html = `<div class="card toolbar">
    <span class="label">分析路径</span>
    <input class="input" id="disk-path" value="${esc(dk.path)}" placeholder="例如 C:\\ 或 D:\\Games" spellcheck="false">
    <button class="btn sm" id="disk-go" ${dk.scanning ? 'disabled' : ''}>开始分析</button>
    <div class="spacer"></div>
    <div class="seg" id="disk-quick">${quick.map((q) => `<button data-p="${esc(q)}">${esc(q === '%USERPROFILE%' ? '用户目录' : q === '%LOCALAPPDATA%' ? 'AppData' : q)}</button>`).join('')}</div>
  </div>`;

  if (dk.scanning) {
    html += progressCard('disk-progress', dk.progress, '正在统计文件夹大小…', 'disk');
  } else if (dk.result && dk.result.root) {
    const r = dk.result;
    const rootNode = r.root;
    html += `<div class="crumb">
      <button id="disk-up">↑ 上一级</button>
      <button id="disk-reveal">在资源管理器中打开</button>
      <span class="path-text">${esc(rootNode.path)} · ${fmtSize(rootNode.size)} · ${r.dirs} 个文件夹 / ${r.files} 个文件</span>
    </div>`;
    html += `<div class="disk-layout">
      <div class="card" style="padding:12px">
        <div class="treemap" id="treemap"></div>
        <div style="font-size:11.5px;color:var(--muted);margin-top:8px;padding:0 4px">点击色块可进入文件夹，颜色越靠前面积越大；再次点击可继续下钻。</div>
      </div>
      <div class="card topfiles">
        <h3>最大的文件</h3>
        ${
          r.top_files.length
            ? r.top_files
                .map(
                  (f) => `<div class="tf-row" data-path="${esc(f.path)}" title="${esc(f.path)}">
                    <div class="tf-main"><div class="tf-name">${esc(f.name)}</div><div class="tf-path">${esc(f.path)}</div></div>
                    <div class="tf-size">${fmtSize(f.size)}</div>
                  </div>`
                )
                .join('')
            : '<div class="muted" style="font-size:12.5px">这个位置没有文件</div>'
        }
      </div>
    </div>`;
  } else {
    html += `<div class="card empty-state" style="margin-top:14px">
      <div class="em-ico">🗺️</div>
      <div class="em-title">输入一个路径，看看空间都被谁占了</div>
      <div class="em-sub">选个磁盘或文件夹开始分析，C 盘整盘分析大约需要几十秒</div>
    </div>`;
  }
  root.innerHTML = html;

  const pathInput = $('#disk-path', root);
  const goBtn = $('#disk-go', root);
  if (goBtn) goBtn.addEventListener('click', () => startDiskScan(pathInput.value.trim() || 'C:\\'));
  if (pathInput)
    pathInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') startDiskScan(pathInput.value.trim() || 'C:\\');
    });
  $$('#disk-quick button', root).forEach((btn) =>
    btn.addEventListener('click', () => {
      const v = btn.dataset.p;
      const real = v.startsWith('%') ? expandKnown(v) : v;
      dk.path = real;
      renderDisk();
    })
  );
  const upBtn = $('#disk-up', root);
  if (upBtn && dk.result && dk.result.root)
    upBtn.addEventListener('click', () => {
      const p = parentPath(dk.result.root.path);
      if (p && p !== dk.result.root.path) startDiskScan(p);
    });
  const revBtn = $('#disk-reveal', root);
  if (revBtn && dk.result && dk.result.root)
    revBtn.addEventListener('click', () => api('/api/open', { path: dk.result.root.path }));
  $$('.tf-row', root).forEach((row) =>
    row.addEventListener('click', () => api('/api/open', { path: row.dataset.path, reveal: true }))
  );
  if (dk.result && dk.result.root) drawTreemap(rootNode());
}

function expandKnown(v) {
  const ov = state.overview || {};
  if (v === '%USERPROFILE%') return ov.home || 'C:\\Users';
  if (v === '%LOCALAPPDATA%') return ov.localappdata || '';
  return v;
}

function rootNode() {
  return state.disk.result ? state.disk.result.root : null;
}

function drawTreemap(node) {
  const box = $('#treemap');
  if (!box || !node) return;
  const W = box.clientWidth || 700;
  const H = box.clientHeight || 480;
  const children = (node.children || []).filter((c) => c.size > 0);
  box.innerHTML = '';
  if (!children.length) {
    box.innerHTML = '<div class="empty-state" style="padding-top:180px"><div class="em-title">这个文件夹是空的</div></div>';
    return;
  }
  const rects = squarify(children, 0, 0, W, H);
  for (const r of rects) {
    const el = document.createElement('div');
    el.className = 'tm-cell';
    el.style.left = r.x + 'px';
    el.style.top = r.y + 'px';
    el.style.width = Math.max(0, r.w - 2) + 'px';
    el.style.height = Math.max(0, r.h - 2) + 'px';
    el.style.background = colorFor(r.item.name);
    const showText = r.w > 44 && r.h > 30;
    const showSize = r.w > 54 && r.h > 44;
    el.innerHTML = showText
      ? `<div class="tm-name">${esc(r.item.name)}</div>${showSize ? `<div class="tm-size">${fmtSize(r.item.size)}</div>` : ''}`
      : '';
    el.title = `${r.item.name}\n${fmtSize(r.item.size)}${r.item.is_dir ? '\n点击进入' : '\n点击在资源管理器中显示'}`;
    el.addEventListener('click', () => {
      if (r.item.is_dir) startDiskScan(r.item.path);
      else api('/api/open', { path: r.item.path, reveal: true });
    });
    box.appendChild(el);
  }
}

async function startDiskScan(path) {
  const dk = state.disk;
  if (dk.scanning) return;
  dk.path = path;
  dk.scanning = true;
  dk.result = null;
  dk.progress = { label: '准备分析…', pct: null };
  renderDisk();
  try {
    const job = await runJob(
      'disk_scan',
      { path, depth: 2 },
      (jb) => {
        dk.progress = jb.progress;
        renderDisk();
      },
      'disk'
    );
    if (job.status !== 'done') throw new Error(job.error || '分析被取消');
    if (job.result.error) throw new Error(job.result.error);
    dk.result = job.result;
  } catch (e) {
    toast(String(e.message).includes('取消') ? '已取消' : '分析失败：' + e.message, String(e.message).includes('取消') ? '' : 'err');
  } finally {
    dk.scanning = false;
    dk.progress = null;
    renderDisk();
  }
}

/* ================================================================== 启动项 */
function renderStartup() {
  const root = $('#view-startup');
  const st = state.startup;
  let html = `<div class="card toolbar" style="justify-content:space-between">
      <div><b style="font-size:14px">开机自启项目</b><span class="muted" style="font-size:12.5px;margin-left:10px">禁用的项目会备份到本工具数据目录，随时可以在这里重新启用</span></div>
      <button class="btn ghost sm" id="startup-reload">刷新</button>
    </div>`;
  if (st.loading || st.items === null) {
    html += `<div class="card empty-state" style="margin-top:14px"><span class="spinner"></span> <span style="margin-left:8px">正在读取启动项…</span></div>`;
  } else if (!st.items.length) {
    html += `<div class="card empty-state" style="margin-top:14px"><div class="em-ico">🚀</div><div class="em-title">没有找到启动项</div></div>`;
  } else {
    html += `<div class="card" style="padding:6px 4px;margin-top:14px">
      ${st.items
        .map(
          (it) => `<div class="su-row">
            <div class="su-main">
              <div class="su-name">${esc(it.name)} <span class="loc-tag">${esc(it.location)}</span>${it.enabled ? '' : '<span class="badge">已禁用</span>'}</div>
              <div class="su-cmd" title="${esc(it.command)}">${esc(it.command)}</div>
            </div>
            <label class="switch" title="${it.enabled ? '点击禁用' : '点击启用'}">
              <input type="checkbox" class="su-toggle" data-id="${it.id}" ${it.enabled ? 'checked' : ''}>
              <span class="track"></span>
            </label>
          </div>`
        )
        .join('')}
    </div>`;
  }
  root.innerHTML = html;
  const reload = $('#startup-reload', root);
  if (reload) reload.addEventListener('click', () => loadStartup(true));
  $$('.su-toggle', root).forEach((cb) =>
    cb.addEventListener('change', async () => {
      const id = cb.dataset.id;
      const enable = cb.checked;
      cb.disabled = true;
      try {
        const res = await api('/api/startup/toggle', { id, enable });
        if (!res.ok) throw new Error(res.message || '操作失败');
        toast(res.message || '已更新', 'ok');
        await loadStartup(true);
      } catch (e) {
        cb.checked = !enable;
        cb.disabled = false;
        toast('操作失败：' + e.message, 'err');
      }
    })
  );
}

async function loadStartup(force) {
  const st = state.startup;
  if (st.loading) return;
  if (st.items && !force) {
    renderStartup();
    return;
  }
  st.loading = true;
  renderStartup();
  try {
    const res = await api('/api/startup');
    st.items = res.items;
  } catch (e) {
    toast('读取启动项失败：' + e.message, 'err');
    st.items = [];
  } finally {
    st.loading = false;
    renderStartup();
  }
}

/* ================================================================== 应用卸载 */
function appColor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (name.charCodeAt(i) + ((h << 5) - h)) | 0;
  return TM_COLORS[Math.abs(h) % TM_COLORS.length];
}

function renderApps() {
  const root = $('#view-apps');
  const a = state.apps;
  let html = `<div class="card toolbar" style="justify-content:space-between">
      <div class="search-box"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><input id="apps-search" placeholder="搜索已安装的应用…" value="${esc(a.query)}"></div>
      <span class="muted" style="font-size:12.5px">${a.items ? '共 ' + a.items.length + ' 个应用' : ''}</span>
    </div>`;
  if (a.loading || a.items === null) {
    html += `<div class="card empty-state" style="margin-top:14px"><span class="spinner"></span> <span style="margin-left:8px">正在读取已安装应用…</span></div>`;
  } else {
    const q = a.query.trim().toLowerCase();
    const list = q ? a.items.filter((x) => (x.name + ' ' + x.publisher).toLowerCase().includes(q)) : a.items;
    if (!list.length) {
      html += `<div class="card empty-state" style="margin-top:14px"><div class="em-ico">🔍</div><div class="em-title">没有匹配的应用</div></div>`;
    } else {
      html += `<div class="card" style="padding:6px 4px;margin-top:14px">
        ${list
          .map(
            (app) => `<div class="app-row">
              <div class="app-ico" style="background:${appColor(app.name)}">${esc((app.name || '?').trim().charAt(0).toUpperCase())}</div>
              <div class="app-main">
                <div class="app-name">${esc(app.name)}${app.version ? ' <span class="muted" style="font-weight:400;font-size:12px">' + esc(app.version) + '</span>' : ''}</div>
                <div class="app-meta">${[app.publisher, app.install_date, app.view === 'HKLM32' ? '32 位' : ''].filter(Boolean).map(esc).join(' · ') || '未知发布者'}</div>
              </div>
              <div class="app-size">${app.size ? fmtSize(app.size) : ''}</div>
              <button class="btn ghost sm app-uninstall" data-id="${app.id}" data-name="${esc(app.name)}">卸载</button>
            </div>`
          )
          .join('')}
      </div>`;
    }
  }
  root.innerHTML = html;
  const search = $('#apps-search', root);
  if (search)
    search.addEventListener('input', () => {
      a.query = search.value;
      const pos = search.selectionStart;
      renderApps();
      const s2 = $('#apps-search');
      if (s2) {
        s2.focus();
        try {
          s2.setSelectionRange(pos, pos);
        } catch (e) {}
      }
    });
  $$('.app-uninstall', root).forEach((btn) =>
    btn.addEventListener('click', () => confirmUninstall(btn.dataset.id, btn.dataset.name))
  );
}

async function loadApps(force) {
  const a = state.apps;
  if (a.loading) return;
  if (a.items && !force) {
    renderApps();
    return;
  }
  a.loading = true;
  renderApps();
  try {
    const res = await api('/api/apps');
    a.items = res.items;
  } catch (e) {
    toast('读取应用列表失败：' + e.message, 'err');
    a.items = [];
  } finally {
    a.loading = false;
    renderApps();
  }
}

function confirmUninstall(id, name) {
  const html = `
    <h3>卸载「${esc(name)}」？</h3>
    <p class="m-sub">会启动这个应用自带的卸载程序。部分应用会弹出自己的卸载向导，按提示操作即可；有的应用卸载后需要重启电脑。</p>
    <div class="m-actions">
      <button class="btn ghost" id="m-cancel">取消</button>
      <button class="btn danger" id="m-ok">启动卸载</button>
    </div>`;
  openModal(html);
  $('#m-cancel').addEventListener('click', closeModal);
  $('#m-ok').addEventListener('click', async () => {
    closeModal();
    try {
      const res = await api('/api/apps/uninstall', { id });
      if (!res.ok) throw new Error(res.message || '启动失败');
      toast(res.message || '已启动卸载程序', 'ok');
    } catch (e) {
      toast('操作失败：' + e.message, 'err');
    }
  });
}

/* ================================================================== 内存释放 */
function renderMemory() {
  const root = $('#view-memory');
  const mem = state.overview ? state.overview.memory : { total: 0, used: 0, avail: 0, pct: 0 };
  const R = 82;
  const C = 2 * Math.PI * R;
  const pct = Math.max(0, Math.min(100, mem.pct || 0));
  const m = state.memory;
  const html = `<div class="card" style="padding:26px 30px">
    <div class="mem-wrap">
      <div class="mem-ring">
        <svg viewBox="0 0 190 190">
          <defs><linearGradient id="memGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1f7a4d"/><stop offset="1" stop-color="#3f9c6e"/></linearGradient></defs>
          <circle class="track" cx="95" cy="95" r="${R}"></circle>
          <circle class="val" cx="95" cy="95" r="${R}" stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${(C * (1 - pct / 100)).toFixed(1)}"></circle>
        </svg>
        <div class="center"><div class="pct">${pct.toFixed(0)}<small>%</small></div><div class="cap">内存占用</div></div>
      </div>
      <div class="mem-info">
        <h2>内存有点紧？整理一下</h2>
        <p>调用 Windows 的 EmptyWorkingSet 接口，让各个进程把闲置的工作集内存交还给系统。它和 LiteMonitor 里那个「清理内存」是一个原理：占用数字会降一点，但别指望变魔术，频繁点效果会越来越小。</p>
        <div class="mem-stats">
          <div class="mem-stat"><div class="k">已用</div><div class="v">${fmtSize(mem.used)}</div></div>
          <div class="mem-stat"><div class="k">可用</div><div class="v">${fmtSize(mem.avail)}</div></div>
          <div class="mem-stat"><div class="k">总计</div><div class="v">${fmtSize(mem.total)}</div></div>
        </div>
        <button class="btn lg" id="mem-clean-btn" ${m.cleaning ? 'disabled' : ''}>${m.cleaning ? '<span class="spinner"></span> 正在整理…' : '一键释放内存'}</button>
        ${m.last ? `<div class="mem-result">✅ 上次释放了 ${fmtSize(m.last.freed)}，整理了 ${m.last.ok} 个进程（${m.last.before.pct}% → ${m.last.after.pct}%）</div>` : ''}
      </div>
    </div>
  </div>
  <div class="card" style="margin-top:14px;font-size:12.5px;color:var(--muted);line-height:1.8">
    💡 说句实话：Windows 的内存管理本身很勤快，内存占用高不等于卡。真要省内存，关掉不用的常驻程序和浏览器标签页比点这个按钮管用得多。这个功能更适合跑完大程序之后顺手清一下。
  </div>`;
  root.innerHTML = html;
  const btn = $('#mem-clean-btn', root);
  if (btn)
    btn.addEventListener('click', async () => {
      if (state.memory.cleaning) return;
      state.memory.cleaning = true;
      renderMemory();
      try {
        const res = await api('/api/memory/clean', {});
        state.memory.last = res;
        if (state.overview) state.overview.memory = res.after;
        state.history.items = null;
        toast(`释放了 ${fmtSize(res.freed)}`, 'ok');
      } catch (e) {
        toast('释放失败：' + e.message, 'err');
      } finally {
        state.memory.cleaning = false;
        renderMemory();
      }
    });
}

/* ================================================================== 清理历史 */
async function loadHistory() {
  const root = $('#view-history');
  root.innerHTML = `<div class="card empty-state"><span class="spinner"></span> <span style="margin-left:8px">正在读取历史…</span></div>`;
  try {
    const res = await api('/api/history');
    state.history.items = res.items;
  } catch (e) {
    toast('读取历史失败：' + e.message, 'err');
    state.history.items = [];
  }
  renderHistory();
}
function renderHistory() {
  const root = $('#view-history');
  const items = state.history.items || [];
  if (!items.length) {
    root.innerHTML = `<div class="card empty-state"><div class="em-ico">🗂️</div><div class="em-title">还没有清理记录</div><div class="em-sub">清理垃圾、释放内存或删除大文件后，这里会记一笔</div></div>`;
    return;
  }
  const icons = { 垃圾清理: '🧹', 内存释放: '⚡', 大文件清理: '📦', 重复文件清理: '🧬' };
  root.innerHTML = `<div class="card" style="padding:6px 4px">
    ${items
      .map(
        (h) => `<div class="hist-row">
          <div class="hist-ico">${icons[h.kind] || '🧹'}</div>
          <div class="hist-main"><div class="hist-title">${esc(h.kind)}</div><div class="hist-sub">${esc(h.time)}${h.detail ? ' · ' + esc(h.detail) : ''}${h.deleted ? ' · ' + h.deleted + ' 项' : ''}</div></div>
          <div class="hist-freed">${h.freed > 0 ? '+' + fmtSize(h.freed) : '—'}</div>
        </div>`
      )
      .join('')}
  </div>`;
}

/* ================================================================== 关于与规则 */
async function loadAbout() {
  const root = $('#view-about');
  if (state.about) {
    renderAbout();
    return;
  }
  root.innerHTML = `<div class="card empty-state"><span class="spinner"></span> <span style="margin-left:8px">正在读取规则…</span></div>`;
  try {
    state.about = await api('/api/rules');
  } catch (e) {
    toast('读取规则失败：' + e.message, 'err');
    state.about = { stats: {}, filters: [], categories: [] };
  }
  renderAbout();
}
function renderAbout() {
  const root = $('#view-about');
  const info = state.about || { stats: {}, filters: [], categories: [] };
  const st = info.stats || {};
  const ov = state.overview || {};
  const html = `
  <div class="card">
    <div class="about-hero">
      <div class="logo"><svg viewBox="0 0 64 64" width="46" height="46"><defs><linearGradient id="lg-tile2" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#eefaf3"/><stop offset="1" stop-color="#cfeee0"/></linearGradient><linearGradient id="lg-spark2" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3ecb8c"/><stop offset="1" stop-color="#1c9a5f"/></linearGradient></defs><rect x="3" y="3" width="58" height="58" rx="15" fill="url(#lg-tile2)"/><path d="M29 15Q29 34 48 34Q29 34 29 53Q29 34 10 34Q29 34 29 15Z" fill="url(#lg-spark2)"/><path d="M48 8.5Q48 15.5 55 15.5Q48 15.5 48 22.5Q48 15.5 41 15.5Q48 15.5 48 8.5Z" fill="#16181b"/></svg></div>
      <div><h2>极简清理 · Windows 版</h2><p>一款本地运行的 Windows 清理工具：垃圾清理、大文件、重复文件、长期未用文件、磁盘分析、启动项管理、应用卸载与内存释放。纯 Python 标准库 + 原生前端实现。</p></div>
    </div>
    <div class="kv-grid">
      <div class="kv"><div class="k">程序版本</div><div class="v">v${esc((ov.app && ov.app.version) || '1.0.0')}</div></div>
      <div class="kv"><div class="k">规则版本</div><div class="v">${esc(st.version || '-')}</div></div>
      <div class="kv"><div class="k">规则分类 / 条目</div><div class="v">${st.categories || 0} 类 · ${st.items || 0} 项</div></div>
      <div class="kv"><div class="k">扫描路径</div><div class="v">${st.paths || 0} 条</div></div>
      <div class="kv"><div class="k">过滤器</div><div class="v">${st.filters || 0} 个</div></div>
      <div class="kv"><div class="k">数据目录</div><div class="v" style="font-size:11.5px;font-weight:500">${esc(ov.data_dir || '')}</div></div>
    </div>
  </div>

  <div class="card">
    <h3 style="margin:0 0 6px;font-size:15px">规则引擎是怎么工作的</h3>
    <p class="m-sub" style="margin-bottom:10px">规则集由「分类 → 条目 → 路径」组成：每个分类下挂若干可勾选的清理条目，每个条目指向一条或多条路径；全局过滤器用 <span class="code-inline">atom</span> 表达式组合，比如 <span class="code-inline">(1+2+3)</span> 表示三个过滤器同时生效，<span class="code-inline">|</span> 表示或，<span class="code-inline">action=exclude</span> 的过滤器取反。</p>
    <p class="m-sub" style="margin-bottom:10px"><b>level 语义</b>：<span class="code-inline">0</span> 路径本身就是清理单元；<span class="code-inline">1</span> 路径下的直接子项各为一个单元（保留目录）；<span class="code-inline">-1</span> 递归查找文件名匹配正则的项。路径支持 <span class="code-inline">%TEMP%</span> 这类环境变量和 <span class="code-inline">*</span> 通配（匹配 Chrome/Edge 的多个用户配置目录）。</p>
    <div class="rule-cat"><h3>过滤器（${info.filters.length}）</h3>
      ${info.filters
        .map(
          (f) => `<div class="rule-item"><div class="ri-head">#${esc(f.id)} ${esc(f.column)} ${esc(f.relation)} ${esc(f.value)} <span class="badge ${f.action === 'exclude' ? '' : 'rec'}">${f.action === 'exclude' ? '排除' : '包含'}</span></div>${f.note ? `<div class="ri-tips">${esc(f.note)}</div>` : ''}</div>`
        )
        .join('')}
    </div>
  </div>

  <div class="card">
    <h3 style="margin:0 0 4px;font-size:15px">当前规则集</h3>
    ${info.categories
      .map(
        (c) => `<div class="rule-cat"><h3>${esc(c.title)} <span class="muted" style="font-weight:400;font-size:12px">${esc(c.tips || '')}</span></h3>
          ${c.items
            .map(
              (it) => `<div class="rule-item">
                <div class="ri-head">${esc(it.title)} ${it.recommend ? '<span class="badge rec">默认勾选</span>' : '<span class="badge">默认不勾</span>'}</div>
                <div class="ri-tips">${esc(it.tips || '')}</div>
                <div class="ri-paths">${(it.paths || []).map(esc).join('<br>')}</div>
              </div>`
            )
            .join('')}
        </div>`
      )
      .join('')}
  </div>

  <div class="card" style="font-size:12.5px;color:var(--muted);line-height:1.9">
    <b style="color:var(--ink-2)">说明</b><br>
    · 规则集文件位于 <span class="code-inline">rules/win_rules.json</span>，可以按需增删条目；清理前请确认勾选内容，「回收站」「下载文件夹」等默认不勾选，删了不好恢复。<br>
    · 所有操作只在本机进行，不联网、不上传任何数据；扫描全程只读。
  </div>`;
  root.innerHTML = html;
}

/* ================================================================== 总览轮询 / 路由 */
function updateTopbar() {
  const ov = state.overview;
  if (!ov) return;
  $('#top-cpu').textContent = (ov.cpu || 0).toFixed(0) + '%';
  $('#top-mem').textContent = (ov.memory.pct || 0).toFixed(0) + '%';
  const chip = $('#side-admin');
  if (ov.admin) {
    chip.className = 'admin-chip';
    chip.innerHTML = '🔓 <b>管理员权限</b> · 全部清理项可用';
  } else {
    chip.className = 'admin-chip warn';
    chip.innerHTML = '🔒 普通权限，部分系统项可能清不干净<button id="btn-elevate">以管理员身份重启</button>';
    const btn = $('#btn-elevate');
    if (btn) btn.addEventListener('click', elevate);
  }
  const sub = $('#brand-sub');
  if (sub && ov.app) sub.textContent = 'Windows 版 v' + ov.app.version;
}

async function elevate() {
  try {
    await api('/api/elevate', {});
    toast('已请求管理员权限，请在弹窗中点「是」', 'ok');
  } catch (e) {
    toast('提权失败：' + e.message, 'err');
  }
}

async function refreshOverview() {
  try {
    const ov = await api('/api/overview');
    state.overview = ov;
    updateTopbar();
    if (state.view === 'memory' && !state.memory.cleaning) renderMemory();
    if (state.view === 'junk' && !state.junk.scanning && state.junk.result) {
      // 只更新顶部磁盘 chip，避免重绘打断勾选
      const chip = $$('#view-junk .hero-chips .chip')[1];
      if (chip) chip.innerHTML = diskChipText();
    }
  } catch (e) {
    /* 服务还没起来时忽略 */
  }
}

function navigate(view) {
  if (!VIEW_META[view]) view = 'junk';
  state.view = view;
  $$('.nav-item').forEach((a) => a.classList.toggle('active', a.dataset.view === view));
  $$('.view').forEach((s) => s.classList.toggle('active', s.id === 'view-' + view));
  const meta = VIEW_META[view];
  $('#page-title').textContent = meta[0];
  $('#page-sub').textContent = meta[1];
  $('#main').scrollTop = 0;

  if (view === 'junk') {
    renderJunk();
    if (!state.junk.hasScanned && !state.junk.scanning) startJunkScan();
  } else if (view === 'big') renderBig();
  else if (view === 'dup') renderDup();
  else if (view === 'stale') renderStale();
  else if (view === 'disk') renderDisk();
  else if (view === 'startup') loadStartup();
  else if (view === 'apps') loadApps();
  else if (view === 'memory') renderMemory();
  else if (view === 'history') loadHistory();
  else if (view === 'about') loadAbout();
}

async function init() {
  await refreshOverview();
  window.addEventListener('hashchange', () => navigate(location.hash.replace('#', '') || 'junk'));
  navigate(location.hash.replace('#', '') || 'junk');
  setInterval(refreshOverview, 2600);
  window.addEventListener('resize', () => {
    if (state.view === 'disk' && state.disk.result && state.disk.result.root) drawTreemap(state.disk.result.root);
  });
  const quit = document.getElementById('btn-quit');
  if (quit)
    quit.addEventListener('click', async () => {
      try {
        await api('/api/shutdown', {});
      } catch (e) {}
      try {
        window.close();
      } catch (e) {}
      document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;font-family:Microsoft YaHei UI;color:#7c8b81;font-size:14px">极简清理已退出，可以关闭这个窗口了</div>';
    });
}
init();
