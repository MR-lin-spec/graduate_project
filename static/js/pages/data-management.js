/* 检测数据管理：图片/压缩包/视频上传、元数据编辑、解析状态与删除保护 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const tbody = document.getElementById('dataTableBody');
  const kindLabel = { image: '图片 / 压缩包', video: '视频', rtsp: 'RTSP 扩展' };
  const st = {
    page: 1, pageSize: 20, total: 0, items: [], filters: () => ({}),
    refresh() {
      const params = new URLSearchParams(Object.assign({}, st.filters(), { page: st.page, page_size: st.pageSize }));
      return API.get(`/api/datasets?${params}`).then((res) => {
        if (!res) return;
        st.items = res.items || []; st.total = res.total || 0; st.render();
      }).catch(() => {});
    },
    render() {
      const cols = 9;
      if (!st.items.length) {
        tbody.innerHTML = UI.emptyRow(cols, '暂无检测数据', '上传道路巡检图片、压缩包或视频文件后即可创建检测任务');
        UI.pagination({ barId: 'data', page: 1, pageSize: st.pageSize, total: 0, onChange: () => {} });
        return;
      }
      tbody.innerHTML = st.items.map((d) => `
        <tr data-id="${d.id}">
          <td><div class="table-thumb d-grid place-items-center" style="background:linear-gradient(135deg,#0B1F3A,#1E4B82);color:#9CC5F5"><i class="bi ${d.kind === 'video' ? 'bi-film' : d.kind === 'rtsp' ? 'bi-broadcast' : 'bi-image'}"></i></div></td>
          <td class="fw-semibold text-truncate" style="max-width:260px" title="${esc(d.name)}">${esc(d.name)}
            ${d.error ? `<div class="text-danger" style="font-size:10px">${esc(d.error)}</div>` : ''}</td>
          <td><span class="status-badge info">${esc(kindLabel[d.kind] || d.kind)}</span></td>
          <td><div>${esc(d.road_name || '--')}</div><div class="small text-muted-2">${esc(d.route_code)} · ${esc(d.stake)}</div></td>
          <td class="small">${esc(d.lane || '--')}<div class="text-muted-2">${esc(d.direction)}</div></td>
          <td class="small text-muted-2 mono">${esc(d.gps || '--')}<div>${UI.fmtTime(d.captured_at)}</div></td>
          <td class="small tabular">${d.width ? d.width + '×' + d.height : '--'}${d.duration ? '<div class="text-muted-2">' + d.duration + 's</div>' : ''}</td>
          <td>${UI.badge(d.status, d.status === 'parsed' ? '解析完成' : d.status === 'failed' ? '解析失败' : '离线')}</td>
          <td><div class="table-actions">
            <button class="btn btn-outline-primary btn-sm" data-act="meta">元数据</button>
            <button class="btn btn-light-border btn-sm" data-act="preview">预览</button>
            <button class="btn btn-danger-soft btn-sm" data-act="delete">删除</button>
          </div></td>
        </tr>`).join('');
      UI.pagination({ barId: 'data', page: st.page, pageSize: st.pageSize, total: st.total,
        onChange: (p, ps) => { st.page = p; st.pageSize = ps; st.refresh(); } });
    },
  };
  st.filters = UI.filterBar('dataFilter', () => { st.page = 1; st.refresh(); }).values;

  function formField(label, name, value, opts) {
    const o = Object.assign({ required: false }, opts || {});
    return `<div class="col-md-6 mb-3"><label class="form-label">${esc(label)}${o.required ? '<span class="req">*</span>' : ''}</label>
      <input class="form-control" name="${name}" value="${esc(value)}" ${o.required ? 'required' : ''}></div>`;
  }

  function openMeta(d) {
    UI.openModal({
      title: `位置元数据 · ${d.name}`, icon: 'bi bi-geo-alt', size: 'lg',
      body: `<form id="datasetForm"><div class="row">
        ${formField('道路名称', 'road_name', d.road_name)}
        ${formField('路线编码', 'route_code', d.route_code)}
        ${formField('桩号', 'stake', d.stake)}
        ${formField('车道', 'lane', d.lane)}
        ${formField('方向', 'direction', d.direction)}
        ${formField('GPS 坐标', 'gps', d.gps)}
        <div class="col-12"><div class="small text-muted-2">EXIF / 解析信息：${esc(d.exif)}</div>
          ${d.error ? `<div class="small text-danger mt-1">失败原因：${esc(d.error)}</div>` : ''}</div>
      </div></form>`,
      onSubmit: async (c) => {
        const f = c.querySelector('#datasetForm');
        const fd = new FormData(f);
        const payload = {};
        for (const [k, v] of fd.entries()) payload[k] = v;
        const res = await API.put(`/api/datasets/${d.id}`, payload);
        if (res) { UI.toast('元数据已保存'); st.refresh(); }
        return !!res;
      },
    });
  }

  async function uploadFiles(files) {
    if (!files || !files.length) return;
    let okCount = 0;
    for (const file of files) {
      const fd = new FormData();
      fd.append('file', file);
      const res = await API.request('/api/datasets', { method: 'POST', body: fd, silent: true }).catch((e) => {
        if (e && e.message && e.message.includes('重复')) UI.toast(e.message, 'warning');
        else UI.toast(`${file.name}：${e.message || '上传失败'}`, 'danger');
        return null;
      });
      if (res) okCount++;
    }
    if (okCount) { UI.toast(`已登记 ${okCount} 个文件（演示模式）`); st.refresh(); }
  }

  tbody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const d = st.items.find((x) => x.id === Number(btn.closest('tr').dataset.id));
    if (!d) return;
    if (btn.dataset.act === 'meta') openMeta(d);
    else if (btn.dataset.act === 'preview') {
      window.location.href = `/preview?data_id=${d.id}`;
    } else if (btn.dataset.act === 'delete') {
      const ok = await UI.confirm({ title: '删除检测数据', message: `确定删除「${d.name}」吗？已关联任务的数据不可删除。`, danger: true, confirmText: '删除' });
      if (!ok) return;
      const res = await API.del(`/api/datasets/${d.id}`);
      if (res) { UI.toast('检测数据已删除'); st.refresh(); }
    }
  });

  const dropzone = document.getElementById('dataDropzone');
  const fileInput = document.getElementById('dataFileInput');
  document.getElementById('dataUpload').addEventListener('click', () => fileInput.click());
  dropzone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => { uploadFiles(fileInput.files); fileInput.value = ''; });
  dropzone.addEventListener('dragover', (e) => { e.preventDefault(); dropzone.classList.add('dragover'); });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
  dropzone.addEventListener('drop', (e) => { e.preventDefault(); dropzone.classList.remove('dragover'); uploadFiles(e.dataTransfer.files); });
  document.getElementById('dataRefresh').addEventListener('click', () => st.refresh());
  document.getElementById('dataExport').addEventListener('click', () => UI.exportCsv('检测数据清单.csv', [
    { key: 'name', label: '文件名' }, { key: 'road_name', label: '道路' }, { key: 'stake', label: '桩号' },
    { key: 'gps', label: 'GPS' }, { key: 'status', label: '解析状态' }, { key: 'linked_tasks', label: '关联任务' },
  ], st.items));
  window.addEventListener('app:refresh', () => st.refresh());
  st.refresh();
})();
