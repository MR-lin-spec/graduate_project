/* 结果预览与叠加：双路独立画面，每路仅叠加所选单一缺陷类别，支持时间轴与全屏 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  let datasets = [], layout = 2, focusedView = 1, showRoi = true, showLabels = true;
  const views = {
    1: { dataId: '', dataset: {}, defects: [], categories: [], category: '', selectedDefectId: null },
    2: { dataId: '', dataset: {}, defects: [], categories: [], category: '', selectedDefectId: null },
  };
  const timeline = document.getElementById('previewTimeline');

  function fmtClock(seconds) {
    const m = Math.floor(Number(seconds || 0) / 60), s = Math.round(Number(seconds || 0) % 60);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function categoryKey(d) { return d.category_code || d.category_name || ''; }
  function categoryLabel(d) { return d.category_name || d.category_code || '未知类别'; }

  function visibleDefects(idx) {
    const v = views[idx];
    return (v.defects || []).filter((x) => categoryKey(x) === v.category);
  }

  function renderView(idx) {
    const v = views[idx];
    const canvas = document.querySelector(`[data-preview-canvas="${idx}"]`);
    if (!canvas) return;
    const d = v.dataset || {};
    const defects = visibleDefects(idx);
    const roi = v.roi && v.roi.length === 2 ? v.roi : [[0.05, 0.1], [0.95, 0.9]];
    const roiHtml = showRoi ? `<div class="roi-rect" style="left:${roi[0][0] * 100}%;top:${roi[0][1] * 100}%;width:${(roi[1][0] - roi[0][0]) * 100}%;height:${(roi[1][1] - roi[0][1]) * 100}%"><span>ROI 检测区域</span></div>` : '';

    const boxes = defects.map((x, i) => {
      const b = x.geometry && x.geometry.bbox ? x.geometry.bbox : [200 + i * 80, 220 + i * 40, 460 + i * 80, 420 + i * 40];
      const w = d.width || 1920, h = d.height || 1080;
      const style = `left:${(b[0] / w * 100).toFixed(2)}%;top:${(b[1] / h * 100).toFixed(2)}%;width:${((b[2] - b[0]) / w * 100).toFixed(2)}%;height:${((b[3] - b[1]) / h * 100).toFixed(2)}%`;
      const label = showLabels ? `<span class="box-label">${esc(categoryLabel(x))} · ${UI.STATUS[x.severity] ? UI.STATUS[x.severity][1] : ''} ${Number(x.yolo_conf * 100).toFixed(0)}%</span>` : '';
      return `<div class="defect-box ${esc(x.severity)} ${v.selectedDefectId === x.id ? 'selected' : ''}" data-box-id="${x.id}" data-view="${idx}" style="${style}" title="${esc(categoryLabel(x))} · ${esc(x.location.stake)}">${label}</div>`;
    }).join('');

    const mediaUrl = d.object_key ? `/api/media/${encodeURI(d.object_key)}` : '';
    const mediaHtml = mediaUrl
      ? (d.kind === 'video'
        ? `<video class="preview-photo" id="previewVideo${idx}" src="${esc(mediaUrl)}" controls muted playsinline preload="metadata"></video>`
        : `<img class="preview-photo" src="${esc(mediaUrl)}" alt="${esc(d.name || '')}">`)
      : '';
    canvas.className = 'preview-canvas has-data' + (mediaUrl ? ' has-photo' : '');
    canvas.innerHTML = mediaHtml + roiHtml + boxes;
    canvas.querySelectorAll('[data-box-id]').forEach((el) => el.addEventListener('click', () => {
      v.selectedDefectId = Number(el.dataset.boxId);
      setFocus(idx);
      jumpToDefect(idx, v.selectedDefectId);
      renderView(idx);
    }));
    const codeEl = document.getElementById(`previewCode${idx}`);
    if (codeEl) codeEl.textContent = `VIEW 0${idx} · ${v.category || '无类别'} · ${d.code || d.route_code || 'DATA'}`;
    if (idx === focusedView) renderFocusPanel();
  }

  function renderFocusPanel() {
    const v = views[focusedView];
    const defects = visibleDefects(focusedView);
    const d = v.dataset || {};
    document.querySelectorAll('.preview-card').forEach((card) => {
      card.classList.toggle('focused', Number(card.dataset.slot) === focusedView);
    });
    document.getElementById('previewFocusLabel').textContent = `画面 ${focusedView} · ${v.category || '未选择类别'}`;
    document.getElementById('previewListTitle').textContent = `画面 ${focusedView} 缺陷清单`;
    document.getElementById('previewMinor').textContent = defects.filter((x) => x.severity === 'minor').length;
    document.getElementById('previewMajor').textContent = defects.filter((x) => x.severity === 'major').length;
    document.getElementById('previewCritical').textContent = defects.filter((x) => x.severity === 'critical').length;
    document.getElementById('previewDefectCount').textContent = `${defects.length} 条`;
    document.getElementById('previewMeta').innerHTML = `
      <div>画面：${focusedView} · 类别：${esc(v.category || '--')}</div>
      <div>ROI 来源：${v.roi_source === 'task' ? '巡检任务设定' : '默认区域'}${v.task_id ? `（任务 #${v.task_id}）` : ''}</div>
      <div>文件：${esc(d.name || '--')}</div>
      <div>道路：${esc(d.road_name || '--')}</div>
      <div>桩号：${esc(d.stake || '--')} · ${esc(d.lane || '--')}</div>
      <div>GPS：${esc(d.gps || '--')}</div>
      <div>分辨率：${d.width || '--'} × ${d.height || '--'} · 时长 ${d.duration || 0} 秒</div>`;
    const defectSelect = document.getElementById('previewDefectSelect');
    defectSelect.innerHTML = '<option value="">定位缺陷</option>' + defects.map((x) =>
      `<option value="${x.id}" ${v.selectedDefectId === x.id ? 'selected' : ''}>#${x.id} ${esc(categoryLabel(x))} · ${esc(x.location.stake)}</option>`).join('');
    document.getElementById('previewDefectList').innerHTML = defects.length ? defects.map((x) => `
      <div class="defect-mini-card" data-list-id="${x.id}" style="background:rgba(9,24,39,.5);border-color:rgba(120,170,235,.2);color:#C7DDF7">
        <div class="defect-mini-thumb"><i class="bi bi-exclamation-octagon"></i></div>
        <div class="min-w-0 flex-grow-1">
          <div class="d-flex justify-content-between align-items-center gap-1">
            <span class="fw-semibold small">#${x.id} ${esc(categoryLabel(x))}</span>
            ${UI.badge(x.severity)}
          </div>
          <div style="font-size:11px;color:#86A9D4">${esc(x.location.road_name)} · ${esc(x.location.stake)}</div>
          <div style="font-size:10px;color:#6E95C2">${x.frame_time ? '视频 ' + esc(x.frame_time) : '图片'} · YOLO ${Number(x.yolo_conf * 100).toFixed(0)}%</div>
        </div>
      </div>`).join('') : '<div class="text-center small py-4" style="color:#86A9D4">当前类别下暂无缺陷记录</div>';
    document.querySelectorAll('[data-list-id]').forEach((el) => el.addEventListener('click', () => {
      v.selectedDefectId = Number(el.dataset.listId);
      jumpToDefect(focusedView, v.selectedDefectId);
      renderView(focusedView);
    }));
    const duration = d.duration || 96;
    timeline.max = duration;
    timeline.value = 0;
    document.getElementById('previewDurationLabel').textContent = fmtClock(duration);
    document.getElementById('previewTimeLabel').textContent = '00:00';
    document.getElementById('previewFrameHint').textContent = '定位到缺陷出现时间';
  }

  function jumpToDefect(idx, id) {
    const d = (views[idx].defects || []).find((x) => x.id === id);
    if (!d) return;
    if (idx === focusedView) document.getElementById('previewDefectSelect').value = String(id);
    if (d.frame_time) {
      const parts = d.frame_time.split(':').map(Number);
      const sec = (parts[0] || 0) * 60 + (parts[1] || 0);
      timeline.value = Math.min(Number(timeline.max), sec);
      document.getElementById('previewTimeLabel').textContent = fmtClock(Number(timeline.value));
      document.getElementById('previewFrameHint').textContent = `已定位到缺陷 #${id} 出现时间`;
      const video = document.getElementById(`previewVideo${idx}`);
      if (video) video.currentTime = Number(timeline.value);
    }
  }

  function setFocus(idx) {
    focusedView = idx;
    renderFocusPanel();
  }

  function populateCategories(idx, preferred) {
    const v = views[idx];
    const seen = new Map();
    (v.defects || []).forEach((x) => {
      const key = categoryKey(x);
      if (key && !seen.has(key)) seen.set(key, categoryLabel(x));
    });
    v.categories = Array.from(seen, ([value, label]) => ({ value, label }));
    const sel = document.getElementById(`previewCategorySelect${idx}`);
    sel.innerHTML = v.categories.length
      ? v.categories.map((c) => `<option value="${esc(c.value)}">${esc(c.label)}</option>`).join('')
      : '<option value="">无缺陷类别</option>';
    if (preferred && v.categories.some((c) => c.value === preferred)) v.category = preferred;
    else if (!v.categories.some((c) => c.value === v.category)) {
      // 双路默认各显示不同类别，避免同一画面叠加多个类别
      const defaultIdx = idx === 2 && v.categories.length > 1 ? 1 : 0;
      v.category = v.categories.length ? v.categories[defaultIdx].value : '';
    }
    sel.value = v.category;
  }

  async function loadView(idx) {
    const v = views[idx];
    const params = new URLSearchParams();
    if (v.dataId) params.set('data_id', v.dataId);
    const taskId = new URLSearchParams(location.search).get('task_id');
    if (taskId) params.set('task_id', taskId);
    const res = await API.get(`/api/preview?${params}`);
    if (!res) return;
    v.dataset = res.dataset || {};
    v.defects = res.defects || [];
    v.roi = res.roi || [];
    v.roi_source = res.roi_source || 'default';
    v.task_id = res.task_id || null;
    v.selectedDefectId = null;
    populateCategories(idx);
    renderView(idx);
  }

  function populateDataSelects() {
    const opts = datasets.map((d) => `<option value="${d.id}">${esc(d.road_name || d.kind)} · ${esc(d.stake || d.name)}</option>`).join('');
    [1, 2].forEach((idx) => {
      const sel = document.getElementById(`previewDataSelect${idx}`);
      sel.innerHTML = opts;
      sel.value = String(views[idx].dataId || '');
    });
  }

  API.get('/api/datasets?limit=100', { silent: true }).then((res) => {
    datasets = (res && res.items) || [];
    const first = datasets[0] ? String(datasets[0].id) : '';
    const second = datasets[1] ? String(datasets[1].id) : first;
    const requested = new URLSearchParams(location.search).get('data_id');
    views[1].dataId = requested || first;
    views[2].dataId = second;
    populateDataSelects();
    loadView(1);
    loadView(2);
  });

  [1, 2].forEach((idx) => {
    document.getElementById(`previewDataSelect${idx}`).addEventListener('change', (e) => {
      views[idx].dataId = e.target.value;
      setFocus(idx);
      loadView(idx);
    });
    document.getElementById(`previewCategorySelect${idx}`).addEventListener('change', (e) => {
      views[idx].category = e.target.value;
      views[idx].selectedDefectId = null;
      setFocus(idx);
      renderView(idx);
    });
    document.querySelector(`.preview-view-bar[data-focus="${idx}"]`).addEventListener('click', (e) => {
      if (e.target.closest('select, button')) return;
      setFocus(idx);
    });
    document.querySelector(`[data-preview-canvas="${idx}"]`).addEventListener('click', (e) => {
      if (e.target.closest('[data-box-id]')) return;
      setFocus(idx);
    });
  });

  document.getElementById('previewDefectSelect').addEventListener('change', (e) => {
    const v = views[focusedView];
    v.selectedDefectId = Number(e.target.value) || null;
    jumpToDefect(focusedView, v.selectedDefectId);
    renderView(focusedView);
  });
  timeline.addEventListener('input', () => {
    const sec = Number(timeline.value);
    const video = document.getElementById(`previewVideo${focusedView}`);
    if (video && Number.isFinite(sec)) video.currentTime = sec;
    document.getElementById('previewTimeLabel').textContent = fmtClock(sec);
    document.getElementById('previewFrameHint').textContent = '按时间轴回放';
  });
  document.getElementById('previewToggleRoi').addEventListener('click', () => {
    showRoi = !showRoi; renderView(1); renderView(2);
  });
  document.getElementById('previewToggleLabels').addEventListener('click', () => {
    showLabels = !showLabels; renderView(1); renderView(2);
  });
  document.getElementById('previewRefresh').addEventListener('click', () => { loadView(1); loadView(2); });
  document.querySelectorAll('.layout-btn').forEach((btn) => btn.addEventListener('click', () => {
    layout = Number(btn.dataset.layout);
    document.querySelectorAll('.layout-btn').forEach((b) => b.classList.toggle('active', b === btn));
    document.getElementById('previewGrid').className = 'preview-grid' + (layout === 1 ? ' layout-1' : '');
    document.querySelector('.preview-card[data-slot="2"]').style.display = layout === 1 ? 'none' : '';
    if (layout === 1) setFocus(1);
  }));
  document.querySelectorAll('[data-action="fullscreen"]').forEach((btn) => btn.addEventListener('click', () => {
    const card = btn.closest('.preview-card');
    if (document.fullscreenElement) document.exitFullscreen();
    else card?.requestFullscreen?.();
  }));
})();
