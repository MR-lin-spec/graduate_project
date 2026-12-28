/* 通用 UI 组件：Toast、确认弹窗、表单弹窗、状态标签、分页、筛选、CSV 导出 */
(function (global) {
  'use strict';

  const STATUS = {
    // 通用与任务阶段
    running: ['info', '运行中', true], done: ['success', '完成', false], parsed: ['success', '解析完成', false],
    success: ['success', '成功', false], enabled: ['success', '已启用', false], normal: ['success', '正常', false],
    waiting: ['warning', '等待调度', false], parsing: ['info', '文件解析', true], extracting: ['info', '视频抽帧', true],
    yolo: ['info', 'YOLO 粗筛', true], vlm: ['info', 'VLM 精细判断', true],
    review_pending: ['warning', '待复核', false], processing: ['info', '处理中', true],
    paused: ['neutral', '已暂停', false], canceled: ['neutral', '已取消', false], offline: ['neutral', '离线', false],
    disabled: ['neutral', '未启用', false], failed: ['danger', '失败', false], degraded: ['warning', '未精细判断', false],
    // 复核状态
    pending: ['warning', '待复核', false], confirmed: ['success', '已确认', false],
    corrected: ['info', '已修正', false], false_positive: ['neutral', '误报', false],
    // 严重度
    critical: ['danger', '严重', false], major: ['warning', '较重', false], minor: ['info', '轻微', false],
    unknown: ['neutral', '未知', false],
  };

  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  function toast(message, type) {
    const tone = type || 'success';
    const iconMap = { success: 'bi-check-circle-fill', danger: 'bi-exclamation-circle-fill', warning: 'bi-exclamation-triangle-fill', info: 'bi-info-circle-fill' };
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast app-toast ${tone}`;
    el.setAttribute('role', 'alert');
    el.innerHTML = `<div class="toast-body"><i class="bi ${iconMap[tone] || iconMap.info}"></i><span>${esc(message)}</span></div>`;
    container.appendChild(el);
    const bsToast = new bootstrap.Toast(el, { delay: 3200 });
    bsToast.show();
    el.addEventListener('hidden.bs.toast', () => el.remove());
  }

  function badge(status, text, pulse) {
    const conf = STATUS[status] || ['neutral', status || '未知', false];
    const tone = conf[0];
    const label = text != null ? text : conf[1];
    const isPulse = pulse == null ? conf[2] : pulse;
    return `<span class="status-badge ${tone} ${isPulse ? 'pulse' : ''}"><span class="dot"></span>${esc(label)}</span>`;
  }

  function confirm(options) {
    const opts = Object.assign({ title: '操作确认', message: '确认执行该操作吗？', danger: false, confirmText: '确认' }, options || {});
    return new Promise((resolve) => {
      const id = 'confirmModal_' + Date.now();
      const wrap = document.createElement('div');
      wrap.className = 'modal fade';
      wrap.id = id;
      wrap.tabIndex = -1;
      wrap.innerHTML = `
        <div class="modal-dialog modal-sm modal-dialog-centered">
          <div class="modal-content">
            <div class="modal-header"><h5 class="modal-title"><i class="bi ${opts.danger ? 'bi-exclamation-triangle text-danger' : 'bi-question-circle text-primary'}"></i>${esc(opts.title)}</h5>
              <button type="button" class="btn-close" data-bs-dismiss="modal"></button></div>
            <div class="modal-body" style="font-size:13px;line-height:1.6">${esc(opts.message)}</div>
            <div class="modal-footer justify-content-end">
              <button type="button" class="btn btn-light-border btn-sm" data-bs-dismiss="modal">取消</button>
              <button type="button" class="btn ${opts.danger ? 'btn-danger' : 'btn-primary'} btn-sm" data-confirm>${esc(opts.confirmText)}</button>
            </div>
          </div>
        </div>`;
      document.body.appendChild(wrap);
      const modal = new bootstrap.Modal(wrap);
      let settled = false;
      function finish(val) {
        if (settled) return;
        settled = true;
        resolve(val);
        modal.hide();
      }
      wrap.querySelector('[data-confirm]').addEventListener('click', () => finish(true));
      wrap.addEventListener('hidden.bs.modal', () => { if (!settled) finish(false); wrap.remove(); });
      modal.show();
    });
  }

  /** 通用配置弹窗， onSubmit 可异步；返回 false 可阻止关闭 */
  function openModal(options) {
    const opts = Object.assign({
      title: '编辑', icon: 'bi-sliders', size: 'lg', body: '', submitText: '保存',
      cancelText: '取消', extra: '', dark: false, onSubmit: null, onShown: null,
    }, options || {});
    const modalEl = document.getElementById('appModal');
    const dialog = modalEl.querySelector('.modal-dialog');
    dialog.className = `modal-dialog modal-${opts.size} modal-dialog-centered` + (opts.dark ? ' modal-dialog-scrollable' : '');
    modalEl.classList.toggle('modal-dark', !!opts.dark);
    document.getElementById('appModalTitle').innerHTML = `<i class="bi ${opts.icon}"></i><span>${esc(opts.title)}</span>`;
    document.getElementById('appModalBody').innerHTML = opts.body;
    document.getElementById('appModalExtra').innerHTML = opts.extra || '';
    document.getElementById('appModalCancel').textContent = opts.cancelText;
    const submitBtn = document.getElementById('appModalSubmit');
    submitBtn.textContent = opts.submitText;
    submitBtn.style.display = opts.onSubmit ? '' : 'none';
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    const newSubmit = submitBtn.cloneNode(true);
    submitBtn.parentNode.replaceChild(newSubmit, submitBtn);
    newSubmit.addEventListener('click', async () => {
      if (!opts.onSubmit) return;
      const original = newSubmit.innerHTML;
      newSubmit.disabled = true;
      newSubmit.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>处理中...';
      try {
        const result = await opts.onSubmit(document.getElementById('appModalBody'));
        if (result !== false) modal.hide();
      } finally {
        newSubmit.disabled = false;
        newSubmit.innerHTML = original;
      }
    });
    modalEl.addEventListener('shown.bs.modal', () => { if (opts.onShown) opts.onShown(modalEl); }, { once: true });
    modal.show();
    return modal;
  }

  function fmtTime(value) {
    if (!value) return '--';
    const d = new Date(value);
    if (isNaN(d.getTime())) return String(value);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  function relTime(value) {
    if (!value) return '--';
    const diff = Math.max(0, Date.now() - new Date(value).getTime());
    const m = Math.floor(diff / 60000);
    if (m < 1) return '刚刚';
    if (m < 60) return `${m} 分钟前`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h} 小时前`;
    return `${Math.floor(h / 24)} 天前`;
  }

  function tableLoading(tbody, colspan) {
    tbody.innerHTML = `<tr><td colspan="${colspan}" class="table-empty-cell"><div class="skeleton mx-auto" style="height:14px;width:55%"></div></td></tr>`;
  }

  function emptyRow(colspan, title, text, actionHtml) {
    return `<tr><td colspan="${colspan}" class="table-empty-cell"><div class="empty-state">
      <div class="empty-icon"><i class="bi bi-inbox"></i></div>
      <h6>${esc(title || '暂无数据')}</h6>
      ${text ? `<p>${esc(text)}</p>` : ''}
      ${actionHtml || ''}
    </div></td></tr>`;
  }

  function pagination(opts) {
    const { barId, page, pageSize, total, onChange } = opts;
    const container = document.getElementById(barId + 'Pagination');
    const info = document.getElementById(barId + 'PageInfo');
    const pager = document.getElementById(barId + 'Pager');
    if (!container || !pager) return;
    if (!total) { container.style.display = 'none'; return; }
    container.style.display = 'flex';
    const pages = Math.max(1, Math.ceil(total / pageSize));
    info.textContent = `共 ${total} 条，第 ${page} / ${pages} 页`;
    let html = `<li class="page-item ${page <= 1 ? 'disabled' : ''}"><a class="page-link" href="#" data-page="${page - 1}">上一页</a></li>`;
    const start = Math.max(1, page - 2);
    const end = Math.min(pages, start + 4);
    for (let i = start; i <= end; i++) {
      html += `<li class="page-item ${i === page ? 'active' : ''}"><a class="page-link" href="#" data-page="${i}">${i}</a></li>`;
    }
    html += `<li class="page-item ${page >= pages ? 'disabled' : ''}"><a class="page-link" href="#" data-page="${page + 1}">下一页</a></li>`;
    pager.innerHTML = html;
    pager.querySelectorAll('a[data-page]').forEach((a) => {
      a.addEventListener('click', (e) => {
        e.preventDefault();
        const next = Number(a.dataset.page);
        if (next >= 1 && next <= pages && next !== page) onChange(next, pageSize);
      });
    });
  }

  function filterBar(barId, onFilter) {
    const bar = document.getElementById(barId);
    if (!bar) return { values: () => ({}) };
    const search = document.getElementById(barId + 'Search');
    const selects = Array.from(bar.querySelectorAll('select.form-select'));
    const reset = document.getElementById(barId + 'Reset');
    function values() {
      const out = { q: search ? search.value.trim() : '' };
      selects.forEach((s) => { out[s.id.replace(barId, '').replace(/^([A-Z])/, (m) => m.toLowerCase())] = s.value; });
      return out;
    }
    if (search) search.addEventListener('input', () => onFilter(values()));
    selects.forEach((s) => s.addEventListener('change', () => onFilter(values())));
    if (reset) reset.addEventListener('click', () => {
      if (search) search.value = '';
      selects.forEach((s) => { s.value = ''; });
      onFilter(values());
    });
    return { values };
  }

  function blobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename || 'download';
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 10000);
    return true;
  }

  function exportCsv(filename, columns, rows) {
    const head = columns.map((c) => `"${String(c.label).replace(/"/g, '""')}"`).join(',');
    const lines = rows.map((r) => columns.map((c) => `"${String(r[c.key] == null ? '' : r[c.key]).replace(/"/g, '""')}"`).join(','));
    const blob = new Blob(['\ufeff' + [head].concat(lines).join('\r\n')], { type: 'text/csv;charset=utf-8' });
    blobDownload(blob, filename);
    toast(`已导出 ${rows.length} 条记录`, 'success');
  }

  /** 通过 fetch 获取文件并触发真实浏览器下载；仅在成功拿到文件时提示成功 */
  async function downloadFile(url, fallbackName) {
    try {
      const resp = await fetch(url, { credentials: 'same-origin' });
      if (!resp.ok) {
        let msg = `HTTP ${resp.status}`;
        try { const j = await resp.json(); msg = j.message || msg; } catch (_) {}
        toast(`下载失败：${msg}`, 'danger');
        return false;
      }
      const blob = await resp.blob();
      if (!blob || blob.size === 0) { toast('下载失败：文件内容为空', 'danger'); return false; }
      const cd = resp.headers.get('Content-Disposition') || '';
      let name = fallbackName || '';
      const match = cd.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
      if (match) { try { name = decodeURIComponent(match[1]); } catch (_) { name = match[1]; } }
      blobDownload(blob, name || fallbackName || 'download');
      return true;
    } catch (err) {
      toast(`下载失败：${err.message || '网络异常'}`, 'danger');
      return false;
    }
  }

  let ctxMenuEl = null;
  function closeContextMenu() {
    if (ctxMenuEl) { ctxMenuEl.remove(); ctxMenuEl = null; }
    document.querySelectorAll('.app-context-menu').forEach((el) => el.remove());
    document.removeEventListener('mousedown', onCtxOutside, true);
    document.removeEventListener('keydown', onCtxEsc, true);
    window.removeEventListener('scroll', closeContextMenu, true);
  }
  function onCtxOutside(e) { if (ctxMenuEl && !ctxMenuEl.contains(e.target)) closeContextMenu(); }
  function onCtxEsc(e) { if (e.key === 'Escape') closeContextMenu(); }
  // 在任何位置重新右键时先关闭已打开的菜单，避免残留
  document.addEventListener('contextmenu', (e) => {
    if (ctxMenuEl && !ctxMenuEl.contains(e.target)) closeContextMenu();
  }, true);

  function contextMenu(evt, options) {
    evt.preventDefault();
    closeContextMenu();
    const items = (options && options.items) || [];
    if (!items.length) return;
    const menu = document.createElement('div');
    menu.className = 'app-context-menu';
    menu.innerHTML = items.map((it, i) => `<button type="button" class="ctx-item ${it.danger ? 'danger' : ''}" data-idx="${i}">
      <i class="bi ${it.icon || 'bi-trash3'}"></i><span>${esc(it.label)}</span>
      ${it.hint ? `<small class="text-muted-3 ms-auto">${esc(it.hint)}</small>` : ''}
    </button>`).join('');
    document.body.appendChild(menu);
    ctxMenuEl = menu;
    const x = Math.min(evt.clientX || 0, Math.max(8, window.innerWidth - menu.offsetWidth - 8));
    const y = Math.min(evt.clientY || 0, Math.max(8, window.innerHeight - menu.offsetHeight - 8));
    menu.style.left = Math.max(8, x) + 'px';
    menu.style.top = Math.max(8, y) + 'px';
    // 用 mousedown 同步执行动作并立即关闭菜单，避免 click 未触发或菜单残留
    menu.querySelectorAll('[data-idx]').forEach((btn) => btn.addEventListener('mousedown', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const item = items[Number(btn.dataset.idx)];
      closeContextMenu();
      if (item && item.onClick) item.onClick();
    }));
    document.addEventListener('mousedown', onCtxOutside, true);
    document.addEventListener('keydown', onCtxEsc, true);
    window.addEventListener('scroll', closeContextMenu, true);
  }

  /** 右键列表行：单选删除 / 全选删除当前列表 */
  function deleteContextMenu(evt, opts) {
    const o = Object.assign({ entity: '记录', rows: [], getId: null, getLabel: null, deleteIds: null, target: null }, opts || {});
    const target = o.target || evt.target.closest('tr, .chat-history-item');
    if (!target || !o.getId) return;
    const id = o.getId(target);
    if (id == null || (typeof id === 'number' && Number.isNaN(id))) return;
    document.querySelectorAll('.ctx-active').forEach((el) => el.classList.remove('ctx-active'));
    target.classList.add('ctx-active');
    const label = o.getLabel ? o.getLabel(target) : `#${id}`;
    // 全选必须从同级 DOM 行提取 ID（getId 接收元素而非数据对象）
    const container = target.parentElement;
    const rowEls = container ? Array.from(container.children).filter((el) => el.tagName === target.tagName) : [target];
    const allIds = rowEls.map((el) => o.getId(el)).filter((x) => x != null && !(typeof x === 'number' && Number.isNaN(x)));
    function run(ids, scopeText) {
      closeContextMenu();
      document.querySelectorAll('.ctx-active').forEach((el) => el.classList.remove('ctx-active'));
      const cleanIds = (ids || []).filter((x) => x != null && !(typeof x === 'number' && Number.isNaN(x)));
      if (!cleanIds.length) { toast('没有可删除的记录', 'warning'); return; }
      confirm({
        title: `删除${o.entity}`,
        message: `确定删除${scopeText}吗？该操作不可撤销。`,
        danger: true, confirmText: '删除',
      }).then((ok) => {
        if (!ok) return;
        Promise.resolve(o.deleteIds(cleanIds)).then((res) => {
          closeContextMenu();
          if (res !== false) toast(`已删除 ${cleanIds.length} 条${o.entity}`);
        });
      });
    }
    contextMenu(evt, {
      items: [
        { label: `删除此条 ${label}`, icon: 'bi-trash3', danger: true,
          onClick: () => run([id], `当前${o.entity}「${label}」`) },
        { label: `全选删除当前列表（${allIds.length} 条）`, icon: 'bi-check2-square', danger: true,
          hint: '右键快捷操作', onClick: () => run(allIds, `当前列表全部 ${allIds.length} 条${o.entity}`) },
      ],
    });
  }

  function withLoading(btn, fn) {
    if (!btn) return fn();
    const html = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>处理中';
    return Promise.resolve().then(fn).finally(() => {
      btn.disabled = false;
      btn.innerHTML = html;
    });
  }

  global.UI = {
    STATUS, esc, toast, badge, confirm, openModal, fmtTime, relTime,
    tableLoading, emptyRow, pagination, filterBar, exportCsv, withLoading,
    blobDownload, downloadFile, contextMenu, closeContextMenu, deleteContextMenu,
  };
})(window);
