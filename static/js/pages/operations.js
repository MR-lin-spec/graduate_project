/* 运行监控：基础环境探测、YOLO/VLM 引擎与队列、资源占用、降级状态与热重载 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  const ICONS = { Redis: 'bi-database', MySQL: 'bi-database-fill', MinIO: 'bi-hdd-stack', FFmpeg: 'bi-film' };
  let reloadHistory = [];

  async function load() {
    const res = await API.get('/api/health', { silent: true });
    if (!res) return;
    document.getElementById('opsServices').innerHTML = (res.services || []).map((s) => `
      <div class="col-12 col-sm-6 col-xl-3">
        <div class="service-card">
          <div class="service-icon" style="${s.status === 'offline' ? 'background:var(--status-disabled-soft);color:var(--text-muted)' : ''}">
            <i class="bi ${ICONS[s.name] || 'bi-server'}"></i></div>
          <div class="min-w-0 flex-grow-1"><div class="service-name">${esc(s.name)}</div>
            <div class="service-addr" title="${esc(s.detail)}">${esc(s.address)}</div></div>
          ${UI.badge(s.status, s.status === 'online' ? '运行中' : s.status === 'degraded' ? '降级' : '未运行', s.status === 'online')}
        </div>
      </div>`).join('');

    document.getElementById('opsEngines').innerHTML = (res.engines || []).map((e) => `
      <div class="col-12 col-md-4">
        <div class="engine-card">
          <div class="d-flex align-items-center gap-2 mb-2">
            <div class="stat-icon ${e.tone}" style="width:34px;height:34px;flex-basis:34px;font-size:16px"><i class="bi ${e.icon}"></i></div>
            <div class="flex-grow-1 min-w-0"><div class="fw-bold" style="font-size:13px">${esc(e.name)}</div>
              <div class="text-muted-2" style="font-size:11px">${esc(e.subtitle)}</div></div>
            ${UI.badge(e.status === 'degraded' ? 'degraded' : e.status === 'offline' ? 'offline' : 'running',
              e.status === 'degraded' ? '降级运行' : e.status === 'offline' ? '离线' : '运行中', e.status === 'running')}
          </div>
          <div class="engine-node"><span>当前模型：<strong class="mono">${esc(e.active_model)}</strong></span></div>
          <div class="engine-node"><span>队列 ${e.queue} · 并发 ${e.concurrency}</span><span class="text-muted-2 small">${esc(e.detail)}</span></div>
        </div>
      </div>`).join('');

    const m = res.metrics || {};
    const gpu = m.gpu || {}, r = m.resource || {};
    document.getElementById('opsDegradedAlert').style.display = m.vlm_degraded ? '' : 'none';
    document.getElementById('opsResource').innerHTML = `
      <div class="preview-metric"><span>任务队列长度</span><strong class="tabular">${m.queue_length} 条</strong></div>
      <div class="preview-metric"><span>未精细判断（VLM 降级）</span><strong class="tabular text-warning">${m.degraded_defects} 条</strong></div>
      <div class="preview-metric"><span>当前主模型版本</span><strong class="mono">${esc(m.active_model_version)}</strong></div>
      <div class="preview-metric"><span>CPU / 内存</span><strong class="tabular">${r.cpu_percent || 0}% / ${r.mem_percent || 0}%（${r.mem_used_gb || 0}/${r.mem_total_gb || 0} GB）</strong></div>
      <div class="preview-metric" title="${esc(gpu.reason || '')} ${esc(gpu.hint || '')}"><span>GPU / CUDA</span><strong class="small">${gpu.cuda_available ? esc(gpu.device) + ' · ' + gpu.memory_mb + ' MB' : '未检测到可用 CUDA（CPU 回退）' + (gpu.reason ? '：' + esc(gpu.reason.slice(0, 60)) : '')}</strong></div>`;
    document.getElementById('opsStages').innerHTML = (res.stages || []).map((s, i) => `
      <div class="preview-metric"><span>${i + 1}. ${esc(s.label)}</span><span class="small text-muted-2">${esc(s.key)}</span></div>`).join('');

    const settings = await API.get('/api/settings', { silent: true });
    if (settings) {
      reloadHistory = settings.reload_history || [];
      document.getElementById('opsReloadBody').innerHTML = reloadHistory.length ? reloadHistory.map((h) => `
        <tr data-time="${esc(h.time)}" title="右键可单选或全选删除">
          <td class="small text-muted-2 nowrap">${UI.fmtTime(h.time)}</td><td>${esc(h.scope)}</td>
          <td>${UI.badge(h.result === 'success' ? 'success' : 'failed', h.result === 'success' ? '成功' : '失败')}</td>
          <td class="small text-muted-2">${esc(h.detail)}</td></tr>`).join('')
        : UI.emptyRow(4, '暂无热重载历史', '配置保存后点击「触发热重载」将在此记录');
    }
  }

  document.getElementById('opsRefresh').addEventListener('click', () => { load(); UI.toast('运行状态已刷新'); });
  document.getElementById('opsReload').addEventListener('click', async () => {
    const ok = await UI.confirm({ title: '触发热重载', message: '通知 YOLO Worker、VLM Consumer、Saver 与 Flask 重载配置（演示）。继续？', confirmText: '触发' });
    if (!ok) return;
    const res = await API.post('/api/settings/reload', {});
    if (res) { UI.toast('热重载已完成'); load(); }
  });
  document.getElementById('opsReloadBody').addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '热重载历史', rows: reloadHistory,
      getId: (el) => el.dataset.time,
      getLabel: (el) => UI.fmtTime(el.dataset.time),
      deleteIds: async (times) => {
        const res = await API.request('/api/settings/reload-history', { method: 'DELETE', body: { ids: times } });
        if (res) load();
        return !!res;
      },
    });
  });
  window.addEventListener('app:refresh', load);
  setInterval(load, 10000);
  load();
})();
