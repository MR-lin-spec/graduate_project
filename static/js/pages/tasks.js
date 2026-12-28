/* 巡检检测任务：新建/复制/编辑/启停/取消/重试、阶段进度 SSE 与参数校验 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('taskTableBody');
  const MODES = ['yolo_only', 'yolo_crop_vlm', 'yolo_full_vlm', 'temporal_vlm'];
  const st = {
    page: 1, pageSize: 20, total: 0, items: [], filters: () => ({}),
    refresh() {
      const params = new URLSearchParams(Object.assign({}, st.filters(), { page: st.page, page_size: st.pageSize }));
      return API.get(`/api/tasks?${params}`).then((res) => {
        if (!res) return;
        st.items = res.items || []; st.total = res.total || 0; st.render();
      }).catch(() => {});
    },
    render() {
      if (!st.items.length) {
        tbody.innerHTML = UI.emptyRow(9, '暂无巡检检测任务', '选择已上传的图片/视频与 YOLO 模型创建任务');
        UI.pagination({ barId: 'task', page: 1, pageSize: st.pageSize, total: 0, onChange: () => {} });
        return;
      }
      tbody.innerHTML = st.items.map((t) => `
        <tr data-id="${t.id}">
          <td class="fw-semibold">${esc(t.name)}<div class="small text-muted-2">${esc(t.data_names)}</div></td>
          <td class="small">${esc(t.data_names)}</td>
          <td class="mono small">${esc(t.model_version)}</td>
          <td><span class="status-badge info">${esc(t.mode)}</span><div class="small text-muted-2">${t.vlm_enabled ? 'VLM 开启' : '仅 YOLO'}</div></td>
          <td><div class="d-flex align-items-center gap-2"><div class="progress" style="height:6px;width:90px"><div class="progress-bar ${t.status === 'failed' ? 'bg-danger' : 'bg-primary'}" style="width:${t.progress}%"></div></div><span class="small tabular">${t.progress}%</span></div>
            <div class="text-muted-2" style="font-size:10px">阶段 ${t.stage_index}/6</div></td>
          <td class="tabular fw-semibold">${t.defect_count}</td>
          <td>${t.degraded ? UI.badge('degraded') : UI.badge('done', '已精细判断')}</td>
          <td>${UI.badge(t.status)}</td>
          <td><div class="table-actions">
            <button class="btn btn-outline-primary btn-sm" data-act="progress">进度</button>
            ${['waiting', 'done', 'failed', 'canceled', 'paused'].includes(t.status)
              ? `<button class="btn btn-success-soft btn-sm" data-act="${t.status === 'failed' ? 'retry' : 'start'}">${t.status === 'failed' ? '重试' : '启动'}</button>`
              : `<button class="btn btn-light-border btn-sm" data-act="pause">暂停</button>
                 <button class="btn btn-light-border btn-sm" data-act="cancel">取消</button>`}
            <button class="btn btn-light-border btn-sm" data-act="edit">编辑</button>
            <button class="btn btn-danger-soft btn-sm" data-act="delete">删除</button>
          </div></td>
        </tr>`).join('');
      UI.pagination({ barId: 'task', page: st.page, pageSize: st.pageSize, total: st.total,
        onChange: (p, ps) => { st.page = p; st.pageSize = ps; st.refresh(); } });
    },
  };
  st.filters = UI.filterBar('taskFilter', () => { st.page = 1; st.refresh(); }).values;

  let datasets = [], models = [], categories = [];
  let roiDrag = null, roiPickerEl = null, roiSyncFn = null;
  document.addEventListener('mousemove', (e) => {
    if (!roiDrag || !roiPickerEl) return;
    const rect = roiPickerEl.getBoundingClientRect();
    const cur = [Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
                 Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))];
    const s = roiDrag.start;
    roiDrag.roi = [[Math.min(s[0], cur[0]), Math.min(s[1], cur[1])],
                   [Math.max(s[0], cur[0]), Math.max(s[1], cur[1])]];
    if (roiSyncFn) roiSyncFn(roiDrag.roi);
  });
  document.addEventListener('mouseup', () => {
    if (!roiDrag) return;
    let roi = roiDrag.roi;
    roiDrag = null;
    if (roi[1][0] - roi[0][0] < 0.02 || roi[1][1] - roi[0][1] < 0.02) roi = [];
    if (roiSyncFn) roiSyncFn(roi);
  });
  function form(item, copyMode) {
    const isEdit = !!item && !copyMode;
    const checked = (arr, val) => (arr || []).map(String).includes(String(val)) ? 'checked' : '';
    let currentRoi = (isEdit || copyMode) && item.roi && item.roi.length === 2
      ? item.roi.map((pt) => pt.map((v) => Number(v) || 0)) : [];
    const body = `<form id="taskForm"><div class="row">
      <div class="col-12 mb-3"><label class="form-label">任务名称<span class="req">*</span></label>
        <input class="form-control" name="name" required value="${esc(isEdit ? item.name : copyMode ? item.name + ' 副本' : '')}"></div>
      <div class="col-12 mb-3"><label class="form-label">检测数据范围<span class="req">*</span></label>
        <div class="border rounded p-2" style="max-height:120px;overflow-y:auto">
          ${datasets.map((d) => `<div class="form-check form-check-inline me-3">
            <input class="form-check-input" type="checkbox" name="data_ids" value="${d.id}" ${checked(isEdit || copyMode ? item.data_ids : [], d.id)}>
            <label class="form-check-label small">${esc(d.name)} <span class="text-muted-2">(${esc(d.stake || d.kind)})</span></label></div>`).join('')}
        </div></div>
      <div class="col-md-6 mb-3"><label class="form-label">YOLO 模型版本<span class="req">*</span></label>
        <select class="form-select" name="model_id" required>
          ${models.map((m) => `<option value="${m.id}" ${String(isEdit || copyMode ? item.model_id : '') === String(m.id) ? 'selected' : ''}>${esc(m.name)} ${esc(m.version)}${m.enabled ? '（主版本）' : ''}</option>`).join('')}
        </select></div>
      <div class="col-md-6 mb-3"><label class="form-label">分析模式</label>
        <select class="form-select" name="mode">${MODES.map((m) => `<option value="${m}" ${(isEdit || copyMode ? item.mode : 'yolo_crop_vlm') === m ? 'selected' : ''}>${m}</option>`).join('')}</select></div>
      <div class="col-12 mb-3"><label class="form-label">缺陷类别</label>
        <div>${categories.map((c) => `<div class="form-check form-check-inline me-3">
          <input class="form-check-input" type="checkbox" name="category_ids" value="${c.id}" ${checked(isEdit || copyMode ? item.category_ids : [1, 2], c.id)}>
          <label class="form-check-label small">${esc(c.name)}</label></div>`).join('')}</div></div>
      <div class="col-md-4 mb-3"><label class="form-label">YOLO 粗筛阈值</label>
        <input class="form-control" type="number" step="0.05" name="yolo_threshold" value="${isEdit || copyMode ? item.yolo_threshold : 0.35}"></div>
      <div class="col-md-4 mb-3"><label class="form-label">VLM 置信度阈值</label>
        <input class="form-control" type="number" step="0.05" name="vlm_threshold" value="${isEdit || copyMode ? item.vlm_threshold : 0.65}"></div>
      <div class="col-md-4 mb-3"><label class="form-label">抽帧间隔（帧）</label>
        <input class="form-control" type="number" step="1" name="frame_interval" value="${isEdit || copyMode ? item.frame_interval : 10}"></div>
      <div class="col-md-4 mb-3"><label class="form-label">时序窗口（秒）</label>
        <input class="form-control" type="number" step="1" name="temporal_window" value="${isEdit || copyMode ? item.temporal_window : 5}"></div>
      <div class="col-12 mb-3">
        <label class="form-label d-flex align-items-center gap-2 flex-wrap">ROI 检测区域
          <span class="small text-muted-2 fw-normal">在下方预览图上按住鼠标拖拽框选；留空表示全画面</span>
          <button type="button" class="btn btn-light-border btn-sm ms-auto" id="roiFullBtn">全画面</button>
          <button type="button" class="btn btn-light-border btn-sm" id="roiClearBtn">清除框选</button>
        </label>
        <div class="roi-picker" id="roiPicker">
          <div class="roi-picker-box" id="roiPickerBox" style="display:none"><span>ROI</span></div>
          <div class="roi-picker-hint" id="roiPickerHint">选择检测数据后显示预览图，可直接拖拽框选区域</div>
        </div>
        <div class="row g-2 align-items-center mt-1">
          <div class="col-auto small text-muted-2">归一化坐标</div>
          <div class="col-auto"><input class="form-control form-control-sm" type="number" step="0.01" min="0" max="1" id="roiX1" style="width:84px" title="左"></div>
          <div class="col-auto"><input class="form-control form-control-sm" type="number" step="0.01" min="0" max="1" id="roiY1" style="width:84px" title="上"></div>
          <div class="col-auto"><input class="form-control form-control-sm" type="number" step="0.01" min="0" max="1" id="roiX2" style="width:84px" title="右"></div>
          <div class="col-auto"><input class="form-control form-control-sm" type="number" step="0.01" min="0" max="1" id="roiY2" style="width:84px" title="下"></div>
          <div class="col small text-muted-2" id="roiSummary"></div>
        </div>
      </div>
      <div class="col-md-4 mb-3"><label class="form-label">分析方式</label>
        <div class="form-check"><input class="form-check-input" type="checkbox" name="vlm_enabled" ${isEdit || copyMode ? (item.vlm_enabled ? 'checked' : '') : 'checked'}>
          <label class="form-check-label small">启用 VLM 精细判断（关闭则仅 YOLO 粗筛）</label></div></div>
      <div class="col-md-4 mb-3"><label class="form-label">复核与规范</label>
        <div class="form-check"><input class="form-check-input" type="checkbox" name="low_conf_review" ${isEdit || copyMode ? (item.low_conf_review ? 'checked' : '') : 'checked'}>
          <label class="form-check-label small">低置信度转人工</label></div>
        <div class="form-check"><input class="form-check-input" type="checkbox" name="rag_enabled" ${isEdit || copyMode ? (item.rag_enabled ? 'checked' : '') : ''}>
          <label class="form-check-label small">启用规范 RAG</label></div></div>
      <div class="col-md-4 mb-3"><label class="form-label">证据留存</label>
        <div class="form-check"><input class="form-check-input" type="checkbox" name="evidence_video" ${isEdit || copyMode ? (item.evidence_video ? 'checked' : '') : ''}>
          <label class="form-check-label small">开启缺陷证据视频（前后约 10 秒）</label></div></div>
    </div></form>`;
    UI.openModal({
      title: isEdit ? '编辑巡检任务' : (copyMode ? '复制巡检任务' : '新建巡检任务'), icon: 'bi bi-list-check', size: 'xl',
      body,
      onShown: () => setupRoiPicker(),
      onSubmit: async (c) => {
        const f = c.querySelector('#taskForm');
        if (!f.reportValidity()) return false;
        const fd = new FormData(f);
        const dataIds = fd.getAll('data_ids').map(Number);
        if (!dataIds.length) { UI.toast('请至少选择一项检测数据', 'warning'); return false; }
        const payload = {
          name: fd.get('name'), data_ids: dataIds, model_id: fd.get('model_id'), mode: fd.get('mode'),
          category_ids: fd.getAll('category_ids').map(Number),
          yolo_threshold: Number(fd.get('yolo_threshold')), vlm_threshold: Number(fd.get('vlm_threshold')),
          frame_interval: Number(fd.get('frame_interval')), temporal_window: Number(fd.get('temporal_window')),
          vlm_enabled: fd.get('vlm_enabled') === 'on', low_conf_review: fd.get('low_conf_review') === 'on',
          rag_enabled: fd.get('rag_enabled') === 'on', evidence_video: fd.get('evidence_video') === 'on',
          roi: currentRoi,
        };
        const res = isEdit ? await API.put(`/api/tasks/${item.id}`, payload) : await API.post('/api/tasks', payload);
        if (res) { UI.toast(isEdit ? '任务配置已更新并下发' : '检测任务已创建（等待启动）'); st.refresh(); }
        return !!res;
      },
    });

    function setupRoiPicker() {
      const picker = document.getElementById('roiPicker');
      const box = document.getElementById('roiPickerBox');
      const hint = document.getElementById('roiPickerHint');
      const inputs = ['roiX1', 'roiY1', 'roiX2', 'roiY2'].map((id) => document.getElementById(id));
      const summary = document.getElementById('roiSummary');
      if (!picker) return;

      function syncRoi() {
        const has = currentRoi && currentRoi.length === 2;
        if (has) inputs.forEach((el, i) => { el.value = currentRoi[Math.floor(i / 2)][i % 2].toFixed(2); });
        else inputs.forEach((el) => { el.value = ''; });
        if (has) {
          const [x1, y1] = currentRoi[0], [x2, y2] = currentRoi[1];
          box.style.display = 'block';
          box.style.left = `${x1 * 100}%`; box.style.top = `${y1 * 100}%`;
          box.style.width = `${(x2 - x1) * 100}%`; box.style.height = `${(y2 - y1) * 100}%`;
          summary.textContent = `ROI：${(x1 * 100).toFixed(0)}%, ${(y1 * 100).toFixed(0)}% → ${(x2 * 100).toFixed(0)}%, ${(y2 * 100).toFixed(0)}%`;
        } else {
          box.style.display = 'none';
          summary.textContent = '未框选：使用全画面';
        }
      }
      function updateImage() {
        const chosen = document.querySelector('#taskForm input[name="data_ids"]:checked');
        const ds = chosen && datasets.find((d) => String(d.id) === chosen.value);
        if (ds && ds.object_key) {
          picker.style.backgroundImage = `url("/api/media/${encodeURI(ds.object_key)}")`;
          hint.style.display = 'none';
        } else {
          picker.style.backgroundImage = '';
          hint.style.display = '';
        }
      }
      document.querySelectorAll('#taskForm input[name="data_ids"]').forEach((el) => el.addEventListener('change', updateImage));
      document.getElementById('roiFullBtn').addEventListener('click', () => { currentRoi = [[0, 0], [1, 1]]; syncRoi(); });
      document.getElementById('roiClearBtn').addEventListener('click', () => { currentRoi = []; syncRoi(); });
      inputs.forEach((el) => el.addEventListener('change', () => {
        const vals = inputs.map((x) => Math.max(0, Math.min(1, Number(x.value) || 0)));
        currentRoi = vals[2] > vals[0] && vals[3] > vals[1] ? [[vals[0], vals[1]], [vals[2], vals[3]]] : [];
        syncRoi();
      }));
      roiPickerEl = picker;
      roiSyncFn = (roi) => { currentRoi = roi; syncRoi(); };
      picker.addEventListener('mousedown', (e) => {
        if (e.target.closest('button, input')) return;
        e.preventDefault();
        const rect = picker.getBoundingClientRect();
        const start = [Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
                       Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))];
        roiDrag = { start, roi: [start, start] };
        currentRoi = [start, start];
        syncRoi();
      });
      updateImage(); syncRoi();
    }
  }

  function showProgress(t) {
    UI.openModal({
      title: `任务处理阶段 · ${t.name}`, icon: 'bi bi-diagram-3', size: 'lg', submitText: '关闭',
      body: `<div id="taskStageBox" class="mb-3"><div class="progress mb-3"><div class="progress-bar" id="taskProgressLive" style="width:${t.progress}%"></div></div><div id="taskStageList" class="small">加载中...</div></div>`,
      onSubmit: () => true,
    });
    const stream = API.sse(`/api/stream/tasks/${t.id}`, {
      onMessage: (data) => {
        const box = document.getElementById('taskStageList');
        if (!box) { stream.close(); return; }
        if (data.type === 'stage') {
          const icon = data.done ? 'bi-check-circle-fill text-success' : 'bi-circle text-muted-2';
          const row = box.querySelector(`[data-stage="${data.index}"]`) || (() => {
            const div = document.createElement('div'); div.className = 'py-1'; div.dataset.stage = data.index; box.appendChild(div); return div;
          })();
          row.innerHTML = `<i class="bi ${icon} me-2"></i>阶段 ${data.index + 1}：${esc(data.label)}`;
          document.getElementById('taskProgressLive').style.width = data.done ? data.progress + '%' : t.progress + '%';
        } else if (data.type === 'done') {
          box.innerHTML += `<div class="mt-2 text-success small"><i class="bi bi-check2-circle me-1"></i>阶段进度加载完成</div>`;
          stream.close();
        }
      },
    });
  }

  tbody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const t = st.items.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!t) return;
    const act = btn.dataset.act;
    if (act === 'edit') form(t, false);
    else if (act === 'progress') showProgress(t);
    else if (['start', 'pause', 'cancel', 'retry'].includes(act)) {
      await UI.withLoading(btn, async () => {
        const res = await API.post(`/api/tasks/${t.id}/action`, { action: act });
        if (res) UI.toast(`任务已${ { start: '启动', retry: '重试', pause: '暂停', cancel: '取消' }[act] }`);
      });
      st.refresh();
    } else if (act === 'delete') {
      const ok = await UI.confirm({ title: '删除巡检任务', message: `确定删除「${t.name}」吗？`, danger: true, confirmText: '删除' });
      if (!ok) return;
      if (await API.del(`/api/tasks/${t.id}`)) { UI.toast('任务已删除'); st.refresh(); }
    }
  });
  document.getElementById('taskCreate').addEventListener('click', () => form(null, false));
  document.getElementById('taskRefresh').addEventListener('click', () => st.refresh());
  window.addEventListener('app:refresh', () => st.refresh());

  Promise.all([
    API.get('/api/datasets?limit=100', { silent: true }),
    API.get('/api/models?limit=100', { silent: true }),
    API.get('/api/categories?limit=100', { silent: true }),
  ]).then(([d, m, c]) => {
    datasets = (d && d.items) || []; models = (m && m.items) || []; categories = (c && c.items) || [];
  }).finally(() => st.refresh());
})();
