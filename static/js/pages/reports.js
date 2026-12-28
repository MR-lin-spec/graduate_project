/* 巡检报告与导出：按任务/路段/时间生成 PDF/Excel/JSON 报告，真实浏览器下载与右键删除 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('reportTableBody');
  let items = [];

  async function load() {
    const res = await API.get('/api/reports');
    if (!res) return;
    items = res.items || [];
    tbody.innerHTML = items.length ? items.map((r) => `
      <tr data-id="${r.id}" title="右键可单选或全选删除">
        <td class="fw-semibold"><i class="bi bi-file-earmark-bar-graph text-primary me-1"></i>${esc(r.name)}</td>
        <td class="small text-muted-2">${esc(r.scope)}</td>
        <td><span class="status-badge info">${esc(r.format)}</span></td>
        <td class="tabular fw-semibold">${r.defect_count}</td>
        <td class="tabular text-danger">${r.severe_count}</td>
        <td class="mono small">${esc(r.model_version)}</td>
        <td class="small">${esc(r.created_by)}</td>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(r.created_at)}</td>
      </tr>`).join('') : UI.emptyRow(8, '暂无巡检报告', '点击「生成巡检报告」或使用快速导出');
  }

  function createReport(format) {
    UI.openModal({
      title: '生成巡检报告', icon: 'bi bi-file-earmark-plus', size: 'md', submitText: '生成并下载',
      body: `<form id="reportForm"><div class="row">
        <div class="col-12 mb-3"><label class="form-label">报告名称<span class="req">*</span></label>
          <input class="form-control" name="name" required value="道路缺陷巡检报告 · ${new Date().toISOString().slice(0, 10)}"></div>
        <div class="col-12 mb-3"><label class="form-label">统计范围</label>
          <select class="form-select" name="scope">
            <option>全部路段 · 按时间范围</option>
            <option>任务 #1 · G320 沪闵路</option>
            <option>仅严重缺陷</option>
            <option>待复核缺陷</option>
            <option>误报样本汇总</option>
          </select></div>
        <div class="col-12 mb-3"><label class="form-label">导出格式</label>
          <select class="form-select" name="format">
            <option value="PDF" ${format === 'PDF' ? 'selected' : ''}>PDF（含缺陷清单、统计图与证据链接）</option>
            <option value="Excel" ${format === 'Excel' ? 'selected' : ''}>Excel（缺陷明细表）</option>
            <option value="JSON" ${format === 'JSON' ? 'selected' : ''}>JSON（结构化明细）</option>
          </select></div>
      </div></form>`,
      onSubmit: async (c) => {
        const f = c.querySelector('#reportForm');
        if (!f.reportValidity()) return false;
        const fd = new FormData(f);
        const payload = { name: fd.get('name'), scope: fd.get('scope'), format: fd.get('format') };
        const res = await API.post('/api/reports', payload);
        if (!res) return false;
        load();
        const url = res.item && res.item.download_url;
        if (url) {
          const ext = String(payload.format).toLowerCase() === 'excel' ? 'xlsx' : String(payload.format).toLowerCase();
          const ok = await UI.downloadFile(url, `${payload.name}.${ext}`);
          if (ok) UI.toast('巡检报告已生成并开始下载');
          return ok;
        }
        UI.toast('巡检报告已生成并记录审计日志（演示模式无文件下载）');
        return true;
      },
    });
  }

  document.querySelectorAll('[data-export]').forEach((btn) => btn.addEventListener('click', async () => {
    const fmt = btn.dataset.export;
    if (fmt === 'pdf') { createReport('PDF'); return; }
    if (fmt === 'excel') {
      const ok = await UI.downloadFile('/api/reports/export?format=xlsx', '道路缺陷巡检明细.xlsx');
      if (ok) UI.toast('Excel 报告已下载并记录审计日志');
      if (ok) setTimeout(load, 400);
    } else if (fmt === 'json') {
      const ok = await UI.downloadFile('/api/reports/export?format=json', '道路缺陷巡检明细.json');
      if (ok) UI.toast('JSON 报告已下载并记录审计日志');
      if (ok) setTimeout(load, 400);
    }
  }));
  tbody.addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '报告记录', rows: items,
      getId: (el) => Number(el.dataset.id),
      getLabel: (el) => `#${el.dataset.id}`,
      deleteIds: async (ids) => {
        const res = await API.post('/api/reports/batch', { ids });
        if (res) load();
        return !!res;
      },
    });
  });
  document.getElementById('reportCreate').addEventListener('click', () => createReport('PDF'));
  document.getElementById('reportRefresh').addEventListener('click', load);
  load();
})();
