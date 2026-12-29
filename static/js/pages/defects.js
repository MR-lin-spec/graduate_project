/* 缺陷记录与复核：多维筛选、证据详情、几何/位置信息、人工复核与误报回流 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('defectTableBody');
  const st = { page: 1, pageSize: 20, total: 0, items: [], filters: () => ({}) };

  async function load() {
    const params = new URLSearchParams(Object.assign({}, st.filters(), { page: st.page, page_size: st.pageSize }));
    const urlParams = new URLSearchParams(location.search);
    if (urlParams.get('q') && !params.get('q')) params.set('q', urlParams.get('q'));
    try {
      const res = await API.get(`/api/defects?${params}`);
      if (!res) return;
      st.items = res.items || []; st.total = res.total || 0; render();
    } catch (err) {
      tbody.innerHTML = UI.emptyRow(10, '缺陷记录加载失败', err.message || '请检查后端服务',
        '<button class="btn btn-outline-primary btn-sm mt-2" data-retry><i class="bi bi-arrow-clockwise me-1"></i>重试</button>');
      tbody.querySelector('[data-retry]')?.addEventListener('click', load);
      UI.pagination({ barId: 'defect', page: 1, pageSize: st.pageSize, total: 0, onChange: () => {} });
    }
  }

  function render() {
    const cols = 10;
    if (!st.items.length) {
      tbody.innerHTML = UI.emptyRow(cols, '暂无缺陷记录', '可调整筛选条件或启动检测任务生成结果');
      UI.pagination({ barId: 'defect', page: 1, pageSize: st.pageSize, total: 0, onChange: () => {} });
      return;
    }
    tbody.innerHTML = st.items.map((d) => `
      <tr data-id="${d.id}">
        <td><input class="form-check-input row-check" type="checkbox" value="${d.id}"></td>
        <td><div class="table-thumb d-grid place-items-center" style="background:linear-gradient(135deg,#0B1F3A,#1E4B82);color:#FBBF24"><i class="bi bi-exclamation-octagon"></i></div></td>
        <td class="fw-semibold">#${d.id} · ${esc(d.category_name)}</td>
        <td>${UI.badge(d.severity)}</td>
        <td>${esc(d.location.road_name)}<div class="small text-muted-2">${esc(d.location.stake)} · ${esc(d.location.lane)}</div></td>
        <td class="small tabular">${Number(d.yolo_conf * 100).toFixed(0)}% / ${d.vlm_judged ? Number(d.vlm_conf * 100).toFixed(0) + '%' : '未判断'}</td>
        <td class="small text-muted-2">${esc(d.task_name)}<div class="mono">${esc(d.model_version)}</div></td>
        <td class="small text-muted-2 nowrap">${UI.fmtTime(d.created_at)}</td>
        <td>${UI.badge(d.review_status)}${d.degraded ? '<div class="mt-1">' + UI.badge('degraded') + '</div>' : ''}</td>
        <td><div class="table-actions">
          <button class="btn btn-outline-primary btn-sm" data-act="detail">复核</button>
          <button class="btn btn-light-border btn-sm" data-act="preview">叠加</button>
          <button class="btn btn-danger-soft btn-sm" data-act="delete">删除</button>
        </div></td>
      </tr>`).join('');
    UI.pagination({ barId: 'defect', page: st.page, pageSize: st.pageSize, total: st.total,
      onChange: (p, ps) => { st.page = p; st.pageSize = ps; load(); } });
  }

  async function openDetail(d) {
    const g = d.geometry || {}, l = d.location || {}, ev = d.evidence || {};
    const catRes = await API.get('/api/categories?limit=100', { silent: true }).catch(() => null);
    const cats = (catRes && catRes.items) || [];
    const catMap = {};
    cats.forEach((c) => { catMap[c.code] = c.name; });
    if (!catMap[d.category_code]) catMap[d.category_code] = d.category_name;
    const evCard = (url, icon, hint, title, isVideo) => {
      const media = url
        ? (isVideo
          ? `<video src="${esc(url)}" muted controls playsinline></video>`
          : `<img src="${esc(url)}" alt="${esc(title)}">`)
        : `<i class="bi ${icon}"></i><span class="evidence-hint">${esc(hint)}</span>`;
      return `<div class="evidence-card"><div class="evidence-thumb">${media}</div><div class="evidence-title">${esc(title)}</div></div>`;
    };
    const body = `
      <div class="row g-3">
        <div class="col-md-6">
          <div class="evidence-grid mb-3">
            ${evCard(ev.original || ev.frame, 'bi-image', '原图 / 抽帧', '原始画面', false)}
            ${evCard(ev.crop, 'bi-crop', 'YOLO 候选裁剪', '裁剪图', false)}
            ${evCard(ev.overlay, 'bi-bounding-box', '缺陷框 + 标签', '叠加图', false)}
            ${evCard(ev.video_clip, 'bi-film', '前后约 10 秒 MP4', '证据视频', true)}
          </div>
          <div class="small text-muted-2 mb-3"><i class="bi bi-info-circle me-1"></i>证据来自 MinIO 对象存储；无对应文件时显示占位。</div>
          <div class="fw-semibold small mb-1">VLM 判定依据 / 思维链</div>
          <div class="chat-think mb-3">${esc(d.reasoning)}</div>
          <div class="small text-muted-2 mono">参数快照：${esc(d.params_snapshot)}</div>
        </div>
        <div class="col-md-6">
          <div class="fw-semibold small mb-1">基础信息</div>
          <table class="table table-sm small mb-3"><tbody>
            <tr><th style="width:100px;color:var(--text-secondary)">编号</th><td class="mono">#${d.id} · ${esc(d.track_id)}</td></tr>
            <tr><th style="color:var(--text-secondary)">缺陷类别</th><td>${esc(d.category_name)}</td></tr>
            <tr><th style="color:var(--text-secondary)">严重度</th><td>${UI.badge(d.severity)}</td></tr>
            <tr><th style="color:var(--text-secondary)">YOLO / VLM</th><td>${Number(d.yolo_conf * 100).toFixed(0)}% / ${d.vlm_judged ? Number(d.vlm_conf * 100).toFixed(0) + '%' : '未精细判断'}</td></tr>
            <tr><th style="color:var(--text-secondary)">模型版本</th><td class="mono">${esc(d.model_version)}</td></tr>
            <tr><th style="color:var(--text-secondary)">检出时间</th><td>${UI.fmtTime(d.created_at)}</td></tr>
            <tr><th style="color:var(--text-secondary)">视频时间</th><td>${esc(d.frame_time || '--')}</td></tr>
          </tbody></table>
          <div class="fw-semibold small mb-1">几何量化</div>
          <table class="table table-sm small mb-3"><tbody>
            <tr><th style="width:100px;color:var(--text-secondary)">框坐标</th><td class="mono">${(g.bbox || []).join(', ')}</td></tr>
            <tr><th style="color:var(--text-secondary)">长 × 宽</th><td>${g.length_m} m × ${g.width_m} m</td></tr>
            <tr><th style="color:var(--text-secondary)">面积 / ROI 占比</th><td>${g.area_m2} m² / ${(g.roi_ratio * 100).toFixed(1)}%</td></tr>
          </tbody></table>
          <div class="fw-semibold small mb-1">位置信息</div>
          <div class="small text-muted-2 mb-3" style="line-height:1.8">
            ${esc(l.road_name)} · ${esc(l.route_code)} · ${esc(l.stake)}<br>
            ${esc(l.lane)} / ${esc(l.direction)} · GPS ${esc(l.gps)}<br>
            采集时间：${UI.fmtTime(l.captured_at)}
          </div>
          <div class="fw-semibold small mb-1">人工复核</div>
          <form id="reviewForm"><div class="row">
            <div class="col-md-6 mb-2"><label class="form-label">修正类别</label><select class="form-select" name="category_code">
              ${Object.keys(catMap).map((c) => `<option value="${esc(c)}" ${c === d.category_code ? 'selected' : ''}>${esc(catMap[c])}</option>`).join('')}
            </select></div>
            <div class="col-md-6 mb-2"><label class="form-label">修正严重度</label><select class="form-select" name="severity">
              <option value="critical" ${d.severity === 'critical' ? 'selected' : ''}>严重</option>
              <option value="major" ${d.severity === 'major' ? 'selected' : ''}>较重</option>
              <option value="minor" ${d.severity === 'minor' ? 'selected' : ''}>轻微</option>
            </select></div>
            <div class="col-12 mb-2"><label class="form-label">复核备注</label><input class="form-control" name="remark" value="${esc(d.remark || '')}" placeholder="填写处置建议或误报原因"></div>
          </div></form>
        </div>
      </div>`;
    UI.openModal({
      title: `缺陷复核 #${d.id} · ${d.category_name}`, icon: 'bi bi-clipboard2-check', size: 'xl',
      body, submitText: '确认复核', cancelText: '取消',
      extra: `<button class="btn btn-danger-soft btn-sm" id="reviewFalsePositive"><i class="bi bi-flag"></i>标记误报并回流</button>`,
      onShown: () => {
        document.getElementById('reviewFalsePositive').addEventListener('click', async () => {
          const f = document.querySelector('#reviewForm');
          const fd = new FormData(f);
          const res = await API.put(`/api/defects/${d.id}`, {
            review_status: 'false_positive', category_code: fd.get('category_code'),
            severity: fd.get('severity'), remark: fd.get('remark'),
          });
          if (res) { UI.toast('已标记误报并回流样本库'); bootstrap.Modal.getInstance(document.getElementById('appModal'))?.hide(); load(); }
        });
      },
      onSubmit: async (c) => {
        const fd = new FormData(c.querySelector('#reviewForm'));
        const category_code = fd.get('category_code');
        const res = await API.put(`/api/defects/${d.id}`, {
          review_status: 'confirmed', category_code,
          category_name: catMap[category_code] || d.category_name,
          severity: fd.get('severity'), remark: fd.get('remark'),
        });
        if (res) { UI.toast('复核已确认并记录审计日志'); load(); }
        return !!res;
      },
    });
  }

  async function batch(action) {
    const ids = Array.from(document.querySelectorAll('#defectTableBody .row-check:checked')).map((el) => Number(el.value));
    if (!ids.length) { UI.toast('请先选择缺陷记录', 'warning'); return; }
    const label = { confirm: '批量复核确认', false_positive: '批量标记误报并回流', export_samples: '样本回流', delete: '批量删除' }[action];
    const ok = await UI.confirm({ title: label, message: `确定对选中的 ${ids.length} 条缺陷执行「${label}」吗？`, danger: action === 'delete', confirmText: '执行' });
    if (!ok) return;
    const res = await API.post('/api/defects/batch', { ids, action });
    if (res) { UI.toast(`已处理 ${res.affected} 条缺陷`); load(); }
  }

  document.getElementById('defectTable')?.querySelector('[data-select-all]')?.addEventListener('change', function () {
    document.querySelectorAll('#defectTableBody .row-check').forEach((el) => { el.checked = this.checked; });
  });
  tbody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const d = st.items.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!d) return;
    if (btn.dataset.act === 'detail') openDetail(d);
    else if (btn.dataset.act === 'preview') window.location.href = `/preview?data_id=${d.data_id}&defect_id=${d.id}`;
    else if (btn.dataset.act === 'delete') {
      const ok = await UI.confirm({ title: '删除缺陷记录', message: `确定删除缺陷 #${d.id} 吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      if (await API.del(`/api/defects/${d.id}`)) { UI.toast('缺陷记录已删除'); load(); }
    }
  });
  document.getElementById('defectRefresh').addEventListener('click', load);
  document.getElementById('defectBatchConfirm').addEventListener('click', () => batch('confirm'));
  document.getElementById('defectBatchFalse').addEventListener('click', () => batch('false_positive'));
  document.getElementById('defectExport').addEventListener('click', async () => {
    const ok = await UI.downloadFile('/api/reports/export?format=csv', '道路缺陷巡检明细.csv');
    if (ok) UI.toast('缺陷明细 CSV 已下载并记录审计日志');
  });
  window.addEventListener('app:refresh', load);
  // 定时同步其他页面/任务新产生的缺陷，弹窗复核时不打断操作
  setInterval(() => {
    if (document.hidden) return;
    if (document.getElementById('appModal')?.classList.contains('show')) return;
    load();
  }, 10000);
  st.filters = UI.filterBar('defectFilter', () => { st.page = 1; load(); }).values;
  load();
  const id = new URLSearchParams(location.search).get('id');
  if (id) API.get(`/api/defects?id=${encodeURIComponent(id)}`, { silent: true }).then((r) => {
    if (r && r.items && r.items[0]) openDetail(r.items[0]);
  });
})();
