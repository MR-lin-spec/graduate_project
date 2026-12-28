/* 规范与 RAG：PDF 上传、SSE 解析进度、规则检索与检测任务绑定 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const docsBody = document.getElementById('standardsBody');
  const ruleBody = document.getElementById('ruleTableBody');
  let docs = [], rules = [], state = { page: 1, pageSize: 20, total: 0, filters: () => ({}) };

  async function loadDocs() {
    const res = await API.get('/api/standards');
    if (!res) return;
    docs = res.items || [];
    docsBody.innerHTML = docs.length ? docs.map((d) => `
      <tr data-id="${d.id}">
        <td class="fw-semibold"><i class="bi bi-file-earmark-pdf text-danger me-1"></i>${esc(d.name)}
          ${d.error ? `<div class="small text-danger">${esc(d.error)}</div>` : ''}</td>
        <td class="small">${esc(d.size)}</td>
        <td class="tabular">${d.chunks}</td>
        <td class="tabular">${d.rules}</td>
        <td class="small text-muted-2">${esc(d.bound_tasks || '未绑定')}</td>
        <td>${UI.badge(d.status === 'done' ? 'success' : d.status === 'failed' ? 'failed' : 'processing',
          d.status === 'done' ? '解析完成' : d.status === 'failed' ? '解析失败' : '解析中')}</td>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(d.updated_at)}</td>
        <td><div class="table-actions">
          <button class="btn btn-outline-primary btn-sm" data-act="parse">进度</button>
          <button class="btn btn-light-border btn-sm" data-act="bind">绑定任务</button>
          <button class="btn btn-danger-soft btn-sm" data-act="delete">删除</button>
        </div></td>
      </tr>`).join('') : UI.emptyRow(8, '暂无评定规范', '上传公路技术状况评定标准或巡检规范 PDF');
  }

  async function loadRules() {
    const params = new URLSearchParams(Object.assign({}, state.filters(), { page: state.page, page_size: state.pageSize }));
    const res = await API.get(`/api/standards/rules?${params}`);
    if (!res) return;
    rules = res.items || []; state.total = res.total || 0;
    ruleBody.innerHTML = rules.length ? rules.map((r) => `
      <tr data-id="${r.id}" title="右键可单选或全选删除">
        <td class="mono small">${esc(r.code)}</td><td class="fw-semibold">${esc(r.title)}</td>
        <td class="small text-muted-2">${esc(r.content)}</td><td class="small">${esc(r.severity_basis)}</td>
        <td>${UI.badge(r.status === 'enabled' ? 'enabled' : 'pending')}</td></tr>`).join('')
      : UI.emptyRow(5, '暂无规则', '规范解析完成后自动生成结构化规则');
    UI.pagination({ barId: 'rule', page: state.page, pageSize: state.pageSize, total: state.total,
      onChange: (p, ps) => { state.page = p; state.pageSize = ps; loadRules(); } });
  }

  docsBody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const d = docs.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!d) return;
    if (btn.dataset.act === 'parse') {
      UI.openModal({
        title: `解析进度 · ${d.name}`, icon: 'bi bi-arrow-repeat', size: 'md', submitText: '关闭',
        body: `<div class="small text-muted-2 mb-2">${d.status === 'failed' ? esc(d.error || '解析失败') : '文本提取 → 分块 → 规则提取 → 向量化'}</div>
          <div class="progress mb-3" style="height:8px"><div class="progress-bar ${d.status === 'failed' ? 'bg-danger' : 'bg-success'}" style="width:${d.status === 'done' ? 100 : d.status === 'failed' ? 40 : 20}%"></div></div>
          <div id="parseSteps" class="small">${d.status === 'done' ? '解析完成，规则已入库' : '等待执行解析'}</div>`,
        onSubmit: () => true,
      });
      if (d.status !== 'done') {
        const stream = API.sse(`/api/stream/standards/${d.id}`, {
          onMessage: (data) => {
            const box = document.getElementById('parseSteps');
            if (!box) { stream.close(); return; }
            if (data.type === 'progress') box.innerHTML = `<i class="bi bi-check2-circle text-success me-1"></i>${esc(data.step)}（${data.percent}%）`;
            else if (data.type === 'done') box.innerHTML = `<i class="bi bi-check2-circle text-success me-1"></i>${esc(data.message)}`;
          },
        });
      }
    } else if (btn.dataset.act === 'bind') {
      const res = await API.get('/api/tasks?limit=100', { silent: true });
      const tasks = (res && res.items) || [];
      UI.openModal({
        title: `绑定检测任务 · ${d.name}`, icon: 'bi bi-link-45deg', size: 'md',
        body: `<div class="small text-muted-2 mb-3">已绑定：${esc(d.bound_tasks || '无')}</div>
          ${tasks.map((t) => `<div class="form-check mb-2"><input class="form-check-input" type="checkbox" name="task" value="${esc(t.name)}" ${(d.bound_tasks || '').includes(t.name) ? 'checked' : ''}>
            <label class="form-check-label">${esc(t.name)} <span class="small text-muted-2">(${esc(t.model_version)})</span></label></div>`).join('')}`,
        onSubmit: async (c) => {
          const tasksChosen = Array.from(c.querySelectorAll('input[name=task]:checked')).map((x) => x.value);
          const r = await API.post(`/api/standards/${d.id}/bind`, { tasks: tasksChosen });
          if (r) { UI.toast('任务绑定已更新'); loadDocs(); }
        },
      });
    } else if (btn.dataset.act === 'delete') {
      const ok = await UI.confirm({ title: '删除规范文档', message: `确定删除「${d.name}」吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      if (await API.del(`/api/standards/${d.id}`)) { UI.toast('文档已删除'); loadDocs(); }
    }
  });

  ruleBody.addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '评定规则', rows: rules,
      getId: (el) => Number(el.dataset.id),
      getLabel: (el) => `#${el.dataset.id}`,
      deleteIds: async (ids) => {
        const res = await API.post('/api/standards/rules/batch', { ids });
        if (res) loadRules();
        return !!res;
      },
    });
  });
  docsBody.addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '规范文档', rows: docs,
      getId: (el) => Number(el.dataset.id),
      getLabel: (el) => `#${el.dataset.id}`,
      deleteIds: async (ids) => {
        const results = await Promise.all(ids.map((id) => API.del(`/api/standards/${id}`).catch(() => null)));
        if (results.some(Boolean)) loadDocs();
        return results.some(Boolean);
      },
    });
  });
  document.getElementById('standardUpload').addEventListener('click', () => UI.openModal({
    title: '上传评定规范 PDF', icon: 'bi bi-upload', size: 'md', submitText: '上传并解析',
    body: `<form id="stdForm"><label class="form-label">PDF 文件<span class="req">*</span></label>
      <input class="form-control" type="file" name="file" accept=".pdf" required>
      <div class="form-text-help mt-2">支持文本层 PDF；扫描件需先 OCR。上传后可通过 SSE 查看解析进度。</div></form>`,
    onSubmit: async (c) => {
      const file = c.querySelector('input[type=file]').files[0];
      if (!file) { UI.toast('请选择 PDF 文件', 'warning'); return false; }
      const fd = new FormData(); fd.append('file', file);
      const res = await API.request('/api/standards', { method: 'POST', body: fd });
      if (res) { UI.toast(res.notice || '规范文档已上传'); loadDocs(); }
      return !!res;
    },
  }));
  document.getElementById('standardsRefresh').addEventListener('click', () => { loadDocs(); loadRules(); });
  state.filters = UI.filterBar('ruleFilter', () => { state.page = 1; loadRules(); }).values;
  loadDocs(); loadRules();
})();
