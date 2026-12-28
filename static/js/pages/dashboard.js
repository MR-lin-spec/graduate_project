/* 仪表板：统计卡片、缺陷趋势、严重度/类型/路段分布、质量降级与最新缺陷 */
(function () {
  'use strict';
  const esc = (s) => UI.esc(s);
  let currentRange = 'today';
  let timer = null;
  let recentDefects = [];

  function setStat(id, value, unit, foot) {
    const el = document.getElementById(id);
    if (!el) return;
    const v = el.querySelector('.stat-value');
    if (v) v.innerHTML = `${esc(value)}${unit ? `<span class="unit">${esc(unit)}</span>` : ''}`;
    const f = el.querySelector('.stat-foot');
    if (f && foot != null) f.textContent = foot;
  }

  async function load() {
    try {
      const data = await API.get(`/api/dashboard?range=${encodeURIComponent(currentRange)}`);
      if (!data) return;
      const s = data.stats || {};
      setStat('statData', s.datasets, '项', `图片 ${s.images} 张 · 视频 ${s.videos} 个`);
      setStat('statTasks', s.tasks_running, '', `共 ${s.tasks} 个巡检任务`);
      setStat('statDefects', `${s.defects_today} / ${s.severe}`, '条', `累计 ${s.defects_total} 条缺陷`);
      setStat('statReview', s.pending_review, '条', `降级未精细判断 ${s.degraded} 条`);

      const labelMap = { today: '今日按小时统计', '7d': '近 7 日按天统计', '30d': '近 30 日按天统计' };
      document.getElementById('trendRangeLabel').textContent = labelMap[currentRange] || '';
      Charts.line('dashboardTrend', data.trend || [], { height: 220, unit: ' 条' });
      Charts.donut('dashboardSeverity', (data.severity_dist || []).map((x) => ({
        label: UI.STATUS[x.label] ? UI.STATUS[x.label][1] : x.label, value: x.value,
        color: x.label === 'critical' ? '#EF4444' : x.label === 'major' ? '#F59E0B' : '#2474F5',
      })), { centerLabel: '缺陷总数' });
      Charts.rank('dashboardCategory', data.category_dist || [], { unit: '条' });
      Charts.rank('dashboardRoad', data.road_dist || [], { unit: '条' });

      const accuracy = s.defects_total ? Math.round((1 - s.degraded / s.defects_total) * 100) : 100;
      document.getElementById('dashboardQuality').innerHTML = `
        <div class="preview-metric"><span>已精细判断占比</span><strong class="tabular">${accuracy}%</strong></div>
        <div class="preview-metric"><span>VLM 降级 / 未精细判断</span><strong class="tabular text-warning">${s.degraded} 条</strong></div>
        <div class="preview-metric"><span>误报标记</span><strong class="tabular">${s.false_positive} 条</strong></div>
        <div class="preview-metric"><span>待复核样本</span><strong class="tabular">${s.pending_review} 条</strong></div>
        <div class="mt-3 small text-muted-2"><i class="bi bi-info-circle me-1"></i>VLM 不可用时保留 YOLO 粗筛结果并标记「未精细判断」。</div>`;

      const tbody = document.getElementById('dashboardRecentBody');
      const items = data.recent_defects || [];
      recentDefects = items;
      tbody.innerHTML = items.length ? items.map((d) => `
        <tr data-id="${d.id}" title="右键可单选或全选删除">
          <td class="mono small">#${d.id}</td>
          <td class="fw-semibold">${esc(d.category_name)}</td>
          <td>${UI.badge(d.severity)}</td>
          <td>${esc(d.location.road_name)} · ${esc(d.location.stake)}</td>
          <td>${d.vlm_judged ? UI.badge('done', '已判断') : UI.badge('degraded')}</td>
          <td>${UI.badge(d.review_status)}</td>
          <td class="text-muted-2 nowrap small">${UI.fmtTime(d.created_at)}</td>
        </tr>`).join('') : UI.emptyRow(7, '暂无缺陷记录', '上传检测数据并创建巡检任务后将在此展示结果');
    } catch (_) { /* 保留上次数据，API 层已提示重试 */ }
  }

  document.querySelectorAll('#rangeButtons button').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#rangeButtons button').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      currentRange = btn.dataset.range;
      load();
    });
  });
  document.getElementById('dashboardRecentBody').addEventListener('contextmenu', (e) => {
    UI.deleteContextMenu(e, {
      entity: '缺陷记录', rows: recentDefects,
      getId: (el) => Number(el.dataset.id),
      getLabel: (el) => `#${el.dataset.id}`,
      deleteIds: async (ids) => {
        const res = await API.post('/api/defects/batch', { ids, action: 'delete' });
        if (res) load();
        return !!res;
      },
    });
  });
  document.getElementById('dashboardRefreshBtn').addEventListener('click', load);
  window.addEventListener('app:refresh', load);
  document.getElementById('autoRefreshSwitch').addEventListener('change', (e) => {
    if (timer) { clearInterval(timer); timer = null; }
    if (e.target.checked) timer = setInterval(load, 15000);
  });
  timer = setInterval(load, 15000);
  load();
})();
