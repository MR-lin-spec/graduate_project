/* 结果预览与叠加：双路独立画面，单一类别，视频缺陷框随播放帧同步 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  let datasets = [], layout = 2, focusedView = 1, showRoi = true, showLabels = true;
  const views = {
    1: { dataId: '', dataset: {}, defects: [], categories: [], category: '', selectedDefectId: null, currentTime: 0 },
    2: { dataId: '', dataset: {}, defects: [], categories: [], category: '', selectedDefectId: null, currentTime: 0 },
  };
  const BOX_TIME_TOLERANCE = 0.75; // 视频抽帧时间精度为秒，±0.75s 覆盖相邻采样帧

  function fmtClock(seconds) {
    const m = Math.floor(Number(seconds || 0) / 60), s = Math.floor(Number(seconds || 0) % 60);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function categoryKey(d) { return d.category_code || d.category_name || ''; }
  function categoryLabel(d) { return d.category_name || d.category_code || '未知类别'; }

  function defectSeconds(x) {
    if (!x.frame_time) return 0;
    const parts = String(x.frame_time).split(':').map(Number);
    return (parts[0] || 0) * 60 + (parts[1] || 0);
  }

  function categoryDefects(idx) {
    const v = views[idx];
    return (v.defects || []).filter((x) => categoryKey(x) === v.category);
  }

  function bboxAtTime(trajectory, t) {
    if (!trajectory || !trajectory.length) return null;
    if (t < trajectory[0].frame_sec - BOX_TIME_TOLERANCE) return null;
    if (t > trajectory[trajectory.length - 1].frame_sec + BOX_TIME_TOLERANCE) return null;
    if (t <= trajectory[0].frame_sec) return trajectory[0].bbox;
    for (let i = 0; i < trajectory.length - 1; i++) {
      const a = trajectory[i], b = trajectory[i + 1];
      if (t >= a.frame_sec && t <= b.frame_sec) {
        const ratio = b.frame_sec > a.frame_sec ? (t - a.frame_sec) / (b.frame_sec - a.frame_sec) : 0;
        return a.bbox.map((v, k) => v + (b.bbox[k] - v) * ratio);
      }
    }
    return trajectory[trajectory.length - 1].bbox;
  }

  // 视频按逐帧轨迹插值显示缺陷框（框随帧动）；图片显示全部
  function visibleDefects(idx) {
    const list = categoryDefects(idx);
    const d = views[idx].dataset || {};
    if (d.kind !== 'video') return list;
    const t = Number(views[idx].currentTime) || 0;
    const out = [];
    list.forEach((x) => {
      const traj = x.evidence && x.evidence.trajectory;
      if (traj && traj.length) {
        const bbox = bboxAtTime(traj, t);
        if (bbox) out.push(Object.assign({}, x, { displayBbox: bbox }));
      } else if (Math.abs(defectSeconds(x) - t) <= BOX_TIME_TOLERANCE) {
        out.push(x);
      }
    });
    return out;
  }

  function renderRoi(idx) {
    const v = views[idx];
    const canvas = document.querySelector(`[data-preview-canvas="${idx}"]`);
    if (!canvas) return;
    const old = canvas.querySelector('.roi-rect');
    if (old) old.remove();
    if (!showRoi) return;
    const roi = v.roi && v.roi.length === 2 ? v.roi : [[0.05, 0.1], [0.95, 0.9]];
    const el = document.createElement('div');
    el.className = 'roi-rect';
    el.style.left = `${roi[0][0] * 100}%`;
    el.style.top = `${roi[0][1] * 100}%`;
    el.style.width = `${(roi[1][0] - roi[0][0]) * 100}%`;
    el.style.height = `${(roi[1][1] - roi[0][1]) * 100}%`;
    el.innerHTML = '<span>ROI 检测区域</span>';
    canvas.appendChild(el);
  }

  function renderBoxes(idx) {
    const v = views[idx];
    const canvas = document.querySelector(`[data-preview-canvas="${idx}"]`);
    if (!canvas) return;
    const layer = canvas.querySelector('.defect-boxes');
    if (!layer) return;
    const d = v.dataset || {};
    const w = d.width || 1920, h = d.height || 1080;
    layer.innerHTML = visibleDefects(idx).map((x, i) => {
      const b = x.displayBbox || (x.geometry && x.geometry.bbox) || [200 + i * 80, 220 + i * 40, 460 + i * 80, 420 + i * 40];
      const style = `left:${(b[0] / w * 100).toFixed(2)}%;top:${(b[1] / h * 100).toFixed(2)}%;width:${((b[2] - b[0]) / w * 100).toFixed(2)}%;height:${((b[3] - b[1]) / h * 100).toFixed(2)}%`;
      const label = showLabels ? `<span class="box-label">${esc(categoryLabel(x))} · ${UI.STATUS[x.severity] ? UI.STATUS[x.severity][1] : ''} ${Number(x.yolo_conf * 100).toFixed(0)}%</span>` : '';
      return `<div class="defect-box ${esc(x.severity)} ${v.selectedDefectId === x.id ? 'selected' : ''}" data-box-id="${x.id}" data-view="${idx}" style="${style}" title="${esc(categoryLabel(x))} · ${esc(x.location.stake)}">${label}</div>`;
    }).join('');
    if (idx === focusedView) updateActiveDefects();
  }

  function updateActiveDefects() {
    const v = views[focusedView];
    const d = v.dataset || {};
    const active = visibleDefects(focusedView);
    const activeIds = new Set(active.map((x) => x.id));
    document.querySelectorAll('#previewDefectList [data-list-id]').forEach((el) => {
      el.classList.toggle('defect-active', activeIds.has(Number(el.dataset.listId)));
    });
    document.getElementById('previewDefectCount').textContent = d.kind === 'video'
      ? `当前帧 ${active.length} / 共 ${categoryDefects(focusedView).length} 条`
      : `${categoryDefects(focusedView).length} 条`;
  }

  function renderView(idx) {
    const v = views[idx];
    const canvas = document.querySelector(`[data-preview-canvas="${idx}"]`);
    if (!canvas) return;
    const d = v.dataset || {};
    const mediaUrl = d.object_key ? `/api/media/${encodeURI(d.object_key)}` : '';
    const mediaHtml = mediaUrl
      ? (d.kind === 'video'
        ? `<video class="preview-photo" id="previewVideo${idx}" src="${esc(mediaUrl)}" controls muted playsinline preload="metadata"></video>`
        : `<img class="preview-photo" src="${esc(mediaUrl)}" alt="${esc(d.name || '')}">`)
      : '';
    canvas.className = 'preview-canvas has-data' + (mediaUrl ? ' has-photo' : '');
    canvas.innerHTML = mediaHtml + '<div class="defect-boxes"></div>';
    canvas.querySelectorAll('[data-box-id]').forEach((el) => el.addEventListener('click', () => {
      v.selectedDefectId = Number(el.dataset.boxId);
      setFocus(idx);
      jumpToDefect(idx, v.selectedDefectId);
    }));
    const video = document.getElementById(`previewVideo${idx}`);
    if (video) {
      const stage = canvas.closest('.preview-stage');
      const timeEl = stage && stage.querySelector('.preview-time');
      const onTime = () => {
        v.currentTime = Number(video.currentTime) || 0;
        if (timeEl) timeEl.textContent = `${fmtClock(v.currentTime)} / ${fmtClock(video.duration || d.duration || 0)}`;
        renderBoxes(idx);
      };
      video.addEventListener('timeupdate', onTime);
      video.addEventListener('seeked', onTime);
      video.addEventListener('loadedmetadata', onTime);
      if (timeEl) timeEl.textContent = `00:00 / ${fmtClock(d.duration || 0)}`;
    }
    renderRoi(idx);
    renderBoxes(idx);
    const codeEl = document.getElementById(`previewCode${idx}`);
    if (codeEl) codeEl.textContent = `VIEW 0${idx} · ${v.category || '无类别'} · ${d.code || d.route_code || 'DATA'}`;
    if (idx === focusedView) renderFocusPanel();
  }

  function renderFocusPanel() {
    const v = views[focusedView];
    const defects = categoryDefects(focusedView);
    const active = visibleDefects(focusedView);
    const d = v.dataset || {};
    document.querySelectorAll('.preview-card').forEach((card) => {
      card.classList.toggle('focused', Number(card.dataset.slot) === focusedView);
    });
    document.getElementById('previewFocusLabel').textContent = `画面 ${focusedView} · ${v.category || '未选择类别'}`;
    document.getElementById('previewListTitle').textContent = `画面 ${focusedView} 缺陷清单`;
    document.getElementById('previewMinor').textContent = defects.filter((x) => x.severity === 'minor').length;
    document.getElementById('previewMajor').textContent = defects.filter((x) => x.severity === 'major').length;
    document.getElementById('previewCritical').textContent = defects.filter((x) => x.severity === 'critical').length;
    document.getElementById('previewDefectCount').textContent = d.kind === 'video'
      ? `当前帧 ${active.length} / 共 ${defects.length} 条`
      : `${defects.length} 条`;
    document.getElementById('previewMeta').innerHTML = `
      <div>画面：${focusedView} · 类别：${esc(v.category || '--')}</div>
      <div>ROI 来源：${v.roi_source === 'task' ? '巡检任务设定' : '默认区域'}${v.task_id ? `（任务 #${v.task_id}）` : ''}</div>
      <div>文件：${esc(d.name || '--')}</div>
      <div>道路：${esc(d.road_name || '--')}</div>
      <div>桩号：${esc(d.stake || '--')} · ${esc(d.lane || '--')}</div>
      <div>GPS：${esc(d.gps || '--')}</div>
      <div>分辨率：${d.width || '--'} × ${d.height || '--'} · 时长 ${d.duration || 0} 秒</div>`;
    document.getElementById('previewDefectList').innerHTML = defects.length ? defects.map((x) => `
      <div class="defect-mini-card ${active.some((a) => a.id === x.id) ? 'defect-active' : ''}" data-list-id="${x.id}" style="background:rgba(9,24,39,.5);border-color:rgba(120,170,235,.2);color:#C7DDF7">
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
  }

  function jumpToDefect(idx, id) {
    const v = views[idx];
    const d = (v.defects || []).find((x) => x.id === id);
    if (!d) return;
    v.selectedDefectId = Number(id);
    const sec = defectSeconds(d);
    const video = document.getElementById(`previewVideo${idx}`);
    if (video) {
      video.currentTime = sec;
      v.currentTime = sec;
    }
    renderBoxes(idx);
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
    v.currentTime = 0;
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
    const canvas = document.querySelector(`[data-preview-canvas="${idx}"]`);
    document.getElementById(`previewDataSelect${idx}`).addEventListener('change', (e) => {
      views[idx].dataId = e.target.value;
      setFocus(idx);
      loadView(idx);
    });
    document.getElementById(`previewCategorySelect${idx}`).addEventListener('change', (e) => {
      views[idx].category = e.target.value;
      views[idx].selectedDefectId = null;
      setFocus(idx);
      renderBoxes(idx);
      const codeEl = document.getElementById(`previewCode${idx}`);
      if (codeEl) codeEl.textContent = `VIEW 0${idx} · ${views[idx].category || '无类别'} · ${views[idx].dataset.code || views[idx].dataset.route_code || 'DATA'}`;
    });
    document.querySelector(`.preview-view-bar[data-focus="${idx}"]`).addEventListener('click', (e) => {
      if (e.target.closest('select, button')) return;
      setFocus(idx);
    });
    canvas.addEventListener('click', (e) => {
      const box = e.target.closest('[data-box-id]');
      if (box) {
        views[idx].selectedDefectId = Number(box.dataset.boxId);
        setFocus(idx);
        jumpToDefect(idx, views[idx].selectedDefectId);
        return;
      }
      setFocus(idx);
    });
  });

  document.getElementById('previewDefectList').addEventListener('click', (e) => {
    const card = e.target.closest('[data-list-id]');
    if (!card) return;
    const v = views[focusedView];
    v.selectedDefectId = Number(card.dataset.listId);
    jumpToDefect(focusedView, v.selectedDefectId);
    renderBoxes(focusedView);
  });

  document.getElementById('previewToggleRoi').addEventListener('click', () => {
    showRoi = !showRoi; renderRoi(1); renderRoi(2);
  });
  document.getElementById('previewToggleLabels').addEventListener('click', () => {
    showLabels = !showLabels; renderBoxes(1); renderBoxes(2);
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
