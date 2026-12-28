/* 数据集与模型评估：样本回流统计、版本指标对比、评估生成与灰度切换入口 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('evalTableBody');
  let rows = [], models = [];

  async function load() {
    const [res, m] = await Promise.all([API.get('/api/evaluation'), API.get('/api/models?limit=100', { silent: true })]);
    if (!res) return;
    rows = res.items || []; models = (m && m.items) || [];
    const samples = res.samples || {};
    document.getElementById('evalSamples').innerHTML = `
      <div class="col-12 col-sm-4"><div class="stat-card"><div class="stat-icon green"><i class="bi bi-check2-square"></i></div>
        <div><div class="stat-label">复核确认样本</div><div class="stat-value tabular">${samples.confirmed || 0}</div><div class="stat-foot">可回流至训练集</div></div></div></div>
      <div class="col-12 col-sm-4"><div class="stat-card"><div class="stat-icon orange"><i class="bi bi-flag"></i></div>
        <div><div class="stat-label">误报样本</div><div class="stat-value tabular">${samples.false_positive || 0}</div><div class="stat-foot">可回流负样本库</div></div></div></div>
      <div class="col-12 col-sm-4"><div class="stat-card"><div class="stat-icon blue"><i class="bi bi-hourglass-split"></i></div>
        <div><div class="stat-label">待复核样本</div><div class="stat-value tabular">${samples.pending || 0}</div><div class="stat-foot">复核后进入样本库</div></div></div></div>`;

    document.getElementById('evalVersionCards').innerHTML = rows.slice(0, 3).map((r) => `
      <div class="col-12 col-lg-4"><div class="model-version-card ${r.status.includes('灰度') ? 'gray' : ''}">
        <div class="d-flex justify-content-between align-items-center">
          <div class="fw-bold">${esc(r.version)}</div><span class="status-badge ${r.status.includes('生产') ? 'success' : r.status.includes('灰度') ? 'warning' : 'neutral'}">${esc(r.status)}</span>
        </div>
        <div class="small text-muted-2 mt-1">${esc(r.dataset)}</div>
        <div class="mt-3 small">mAP50</div><div class="compare-bar"><div style="width:${(r.map50 * 100).toFixed(1)}%"></div></div>
        <div class="metric-grid">
          <div class="metric-tile"><div class="metric-tile-label">Precision</div><div class="metric-tile-value">${Number(r.precision).toFixed(3)}</div></div>
          <div class="metric-tile"><div class="metric-tile-label">Recall</div><div class="metric-tile-value">${Number(r.recall).toFixed(3)}</div></div>
          <div class="metric-tile"><div class="metric-tile-label">VLM 一致率</div><div class="metric-tile-value">${Number(r.vlm_agreement * 100).toFixed(1)}%</div></div>
          <div class="metric-tile"><div class="metric-tile-label">FPS / 时延</div><div class="metric-tile-value">${r.fps} / ${r.latency_ms}ms</div></div>
        </div>
      </div></div>`).join('');

    tbody.innerHTML = rows.length ? rows.map((r) => `
      <tr data-id="${r.id != null ? r.id : r.model_id}" title="右键可单选或全选删除">
        <td class="fw-semibold mono">${esc(r.version)}</td>
        <td class="small text-muted-2">${esc(r.dataset)}</td>
        <td class="tabular">${Number(r.precision).toFixed(3)}</td>
        <td class="tabular">${Number(r.recall).toFixed(3)}</td>
        <td class="tabular fw-bold">${Number(r.map50).toFixed(3)}</td>
        <td class="tabular">${Number(r.vlm_agreement * 100).toFixed(1)}%</td>
        <td class="tabular small">${r.latency_ms}ms / ${r.fps}</td>
        <td class="tabular small">${r.size_mb}MB / ${esc(r.params)}</td>
        <td class="tabular small">${r.gpu_mem_mb}MB</td>
        <td>${UI.badge(r.status.includes('生产') ? 'enabled' : r.status.includes('灰度') ? 'waiting' : 'neutral', r.status)}</td>
      </tr>`).join('') : UI.emptyRow(10, '暂无评估记录', '点击「生成版本评估」基于选定数据集与模型生成指标');
  }

  document.getElementById('evalRun').addEventListener('click', () => UI.openModal({
    title: '生成模型版本评估', icon: 'bi bi-graph-up-arrow', size: 'md', submitText: '生成评估',
    body: `<form id="evalForm"><div class="row">
      <div class="col-12 mb-3"><label class="form-label">模型版本<span class="req">*</span></label>
        <select class="form-select" name="model_id" required>${models.map((m) => `<option value="${m.id}">${esc(m.name)} ${esc(m.version)}</option>`).join('')}</select></div>
      <div class="col-12 mb-3"><label class="form-label">评估数据集</label>
        <select class="form-select" name="dataset">
          <option>复核确认集-2026Q4（428 张）</option>
          <option>误报回流样本集（55 张）</option>
          <option>G320 + S103 全量巡检集（1,240 张）</option>
        </select></div>
      <div class="col-12"><div class="form-text-help">指标包含 Precision、Recall、mAP、VLM 一致率、推理时延、FPS、模型大小、参数量与显存占用。</div></div>
    </div></form>`,
    onSubmit: async (c) => {
      const fd = new FormData(c.querySelector('#evalForm'));
      const res = await API.post('/api/evaluation/run', { model_id: fd.get('model_id'), dataset: fd.get('dataset') });
      if (res) { UI.toast('版本评估已生成'); load(); }
      return !!res;
    },
  }));
  tbody.addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '评估记录', rows: rows,
      getId: (el) => Number(el.dataset.id),
      getLabel: (el) => `#${el.dataset.id}`,
      deleteIds: async (ids) => {
        const res = await API.post('/api/evaluation/batch', { ids });
        if (res) load();
        return !!res;
      },
    });
  });
  document.getElementById('evalRefresh').addEventListener('click', load);
  load();
})();
