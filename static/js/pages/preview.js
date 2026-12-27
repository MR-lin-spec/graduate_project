/* 结果预览与叠加：ROI 虚线框、缺陷框按记录坐标定位、严重度着色与视频时间轴回放 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  let datasets = [], current = null, showRoi = true, showLabels = true, layout = 2;
  let selectedDefectId = null;

  const dataSelect = document.getElementById('previewDataSelect');
  const defectSelect = document.getElementById('previewDefectSelect');
  const canvas = document.querySelector('[data-preview-canvas="1"]');
  const timeline = document.getElementById('previewTimeline');

  function fmtClock(seconds) {
    const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function renderOverlay() {
    if (!current) return;
    const d = current.dataset || {};
    const defects = current.defects || [];
    document.getElementById('previewMinor').textContent = defects.filter((x) => x.severity === 'minor').length;
    document.getElementById('previewMajor').textContent = defects.filter((x) => x.severity === 'major').length;
    document.getElementById('previewCritical').textContent = defects.filter((x) => x.severity === 'critical').length;
    document.getElementById('previewDefectCount').textContent = `${defects.length} 条`;

    const roi = current.roi && current.roi.length === 2 ? current.roi : [[0.05, 0.1], [0.95, 0.9]];
    const left = roi[0][0] * 100, top = roi[0][1] * 100;
    const width = (roi[1][0] - roi[0][0]) * 100, height = (roi[1][1] - roi[0][1]) * 100;
    const roiHtml = showRoi ? `<div class="roi-rect" style="left:${left}%;top:${top}%;width:${width}%;height:${height}%"><span>ROI 检测区域</span></div>` : '';

    const boxes = defects.map((x, idx) => {
      const b = x.geometry && x.geometry.bbox ? x.geometry.bbox : [200 + idx * 80, 220 + idx * 40, 460 + idx * 80, 420 + idx * 40];
      const w = d.width || 1920, h = d.height || 1080;
      const style = `left:${(b[0] / w * 100).toFixed(2)}%;top:${(b[1] / h * 100).toFixed(2)}%;width:${((b[2] - b[0]) / w * 100).toFixed(2)}%;height:${((b[3] - b[1]) / h * 100).toFixed(2)}%`;
      const label = showLabels ? `<span class="box-label">${esc(x.category_name)} · ${UI.STATUS[x.severity] ? UI.STATUS[x.severity][1] : ''} ${Number(x.yolo_conf * 100).toFixed(0)}%</span>` : '';
      return `<div class="defect-box ${esc(x.severity)} ${selectedDefectId === x.id ? 'selected' : ''}" data-box-id="${x.id}" style="${style}" title="${esc(x.category_name)} · ${esc(x.location.stake)}">${label}</div>`;
    }).join('');
    const mediaUrl = d.object_key ? `/api/media/${encodeURI(d.object_key)}` : '';
    const mediaHtml = mediaUrl
      ? (d.kind === 'video'
        ? `<video class="preview-photo" id="previewVideo" src="${esc(mediaUrl)}" muted playsinline preload="metadata"></video>`
        : `<img class="preview-photo" src="${esc(mediaUrl)}" alt="${esc(d.name || '')}">`)
      : '';
    canvas.className = 'preview-canvas has-data' + (mediaUrl ? ' has-photo' : '');
    canvas.innerHTML = mediaHtml + roiHtml + boxes;
    canvas.querySelectorAll('[data-box-id]').forEach((el) => el.addEventListener('click', () => {
      selectedDefectId = Number(el.dataset.boxId);
      jumpToDefect(selectedDefectId);
    }));

    document.getElementById('previewMeta').innerHTML = `
      <div>文件：${esc(d.name)}</div>
      <div>道路：${esc(d.road_name || '--')}</div>
      <div>桩号：${esc(d.stake || '--')} · ${esc(d.lane || '--')}</div>
      <div>GPS：${esc(d.gps || '--')}</div>
      <div>分辨率：${d.width || '--'} × ${d.height || '--'}</div>
      <div>时长：${d.duration || 0} 秒</div>`;
    defectSelect.innerHTML = '<option value="">定位缺陷</option>' + defects.map((x) =>
      `<option value="${x.id}" ${selectedDefectId === x.id ? 'selected' : ''}>#${x.id} ${esc(x.category_name)} · ${esc(x.location.stake)}</option>`).join('');
    document.getElementById('previewDefectList').innerHTML = defects.map((x) => `
      <div class="defect-mini-card" data-list-id="${x.id}" style="background:rgba(9,24,39,.5);border-color:rgba(120,170,235,.2);color:#C7DDF7">
        <div class="defect-mini-thumb"><i class="bi bi-exclamation-octagon"></i></div>
        <div class="min-w-0 flex-grow-1">
          <div class="d-flex justify-content-between align-items-center gap-1">
            <span class="fw-semibold small">#${x.id} ${esc(x.category_name)}</span>
            ${UI.badge(x.severity)}
          </div>
          <div style="font-size:11px;color:#86A9D4">${esc(x.location.road_name)} · ${esc(x.location.stake)}</div>
          <div style="font-size:10px;color:#6E95C2">${x.frame_time ? '视频 ' + esc(x.frame_time) : '图片'} · YOLO ${Number(x.yolo_conf * 100).toFixed(0)}%</div>
        </div>
      </div>`).join('');
    document.querySelectorAll('[data-list-id]').forEach((el) => el.addEventListener('click', () => {
      selectedDefectId = Number(el.dataset.listId);
      jumpToDefect(selectedDefectId);
      renderOverlay();
    }));
  }

  function jumpToDefect(id) {
    const d = (current.defects || []).find((x) => x.id === id);
    if (!d) return;
    defectSelect.value = String(id);
    if (d.frame_time) {
      const parts = d.frame_time.split(':').map(Number);
      const sec = (parts[0] || 0) * 60 + (parts[1] || 0);
      timeline.value = Math.min(Number(timeline.max), sec);
      document.getElementById('previewTimeLabel').textContent = fmtClock(Number(timeline.value));
      document.getElementById('previewFrameHint').textContent = `已定位到缺陷 #${id} 出现时间`;
    }
  }

  async function load() {
    const dataId = dataSelect.value;
    const params = new URLSearchParams();
    if (dataId) params.set('data_id', dataId);
    const taskId = new URLSearchParams(location.search).get('task_id');
    if (taskId) params.set('task_id', taskId);
    const res = await API.get(`/api/preview?${params}`);
    if (!res) return;
    current = res;
    const duration = res.video_duration || 96;
    timeline.max = duration;
    timeline.value = 0;
    document.getElementById('previewDurationLabel').textContent = fmtClock(duration);
    document.getElementById('previewTimeLabel').textContent = '00:00';
    document.getElementById('previewCode1').textContent = `VIEW 01 · ${res.dataset.code || res.dataset.route_code || 'DATA'}`;
    renderOverlay();
    const focus = new URLSearchParams(location.search).get('defect_id');
    if (focus) { selectedDefectId = Number(focus); jumpToDefect(selectedDefectId); renderOverlay(); }
  }

  API.get('/api/datasets?limit=100', { silent: true }).then((res) => {
    datasets = (res && res.items) || [];
    dataSelect.innerHTML = datasets.map((d) => `<option value="${d.id}">${esc(d.road_name || d.kind)} · ${esc(d.stake || d.name)}</option>`).join('');
    const requested = new URLSearchParams(location.search).get('data_id');
    if (requested) dataSelect.value = requested;
    load();
  });
  dataSelect.addEventListener('change', () => { selectedDefectId = null; load(); });
  defectSelect.addEventListener('change', () => { selectedDefectId = Number(defectSelect.value) || null; jumpToDefect(selectedDefectId); renderOverlay(); });
  timeline.addEventListener('input', () => {
    const sec = Number(timeline.value);
    const video = document.getElementById('previewVideo');
    if (video && Number.isFinite(sec)) video.currentTime = sec;
    document.getElementById('previewTimeLabel').textContent = fmtClock(sec);
    document.getElementById('previewFrameHint').textContent = '按时间轴回放';
  });
  document.getElementById('previewToggleRoi').addEventListener('click', () => { showRoi = !showRoi; renderOverlay(); });
  document.getElementById('previewToggleLabels').addEventListener('click', () => { showLabels = !showLabels; renderOverlay(); });
  document.getElementById('previewRefresh').addEventListener('click', load);
  document.querySelectorAll('[data-layout]').forEach((btn) => btn.addEventListener('click', () => {
    layout = Number(btn.dataset.layout);
    document.getElementById('previewGrid').className = 'preview-grid' + (layout === 1 ? ' layout-1' : '');
    document.querySelector('.preview-card[data-slot="2"]').style.display = layout === 1 ? 'none' : '';
  }));
  document.querySelectorAll('[data-action="fullscreen"]').forEach((btn) => btn.addEventListener('click', () => {
    const card = btn.closest('.preview-card');
    if (document.fullscreenElement) document.exitFullscreen();
    else card?.requestFullscreen?.();
  }));
})();
