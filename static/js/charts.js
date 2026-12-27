/* 零外部依赖 SVG 图表：折线图、环形图、横向排行（配色对应《前端说明文档》12.1） */
(function (global) {
  'use strict';

  const PALETTE = ['#2474F5', '#20B8A8', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6'];
  const esc = (s) => window.UI ? UI.esc(s) : String(s);

  function line(container, points, opts) {
    const el = typeof container === 'string' ? document.getElementById(container) : container;
    if (!el) return;
    const o = Object.assign({ height: 220, color: PALETTE[0], unit: '', dark: false }, opts || {});
    const w = Math.max(320, el.clientWidth || 600);
    const h = o.height;
    const pad = { l: 40, r: 16, t: 16, b: 28 };
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const gridColor = o.dark ? 'rgba(120,170,235,.16)' : '#EEF2F7';
    const textColor = o.dark ? '#86A9D4' : '#98A2B3';

    if (!points || !points.length) {
      el.innerHTML = `<svg class="chart-svg" viewBox="0 0 ${w} ${h}">
        <line x1="${pad.l}" y1="${pad.t}" x2="${w - pad.r}" y2="${pad.t}" stroke="${gridColor}"/>
        <line x1="${pad.l}" y1="${pad.t + ih / 2}" x2="${w - pad.r}" y2="${pad.t + ih / 2}" stroke="${gridColor}"/>
        <line x1="${pad.l}" y1="${pad.t + ih}" x2="${w - pad.r}" y2="${pad.t + ih}" stroke="${gridColor}"/>
        <text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="${textColor}" font-size="12">暂无数据</text>
      </svg>`;
      return;
    }

    const values = points.map((p) => Number(p.value) || 0);
    const maxVal = Math.max(1, Math.ceil(Math.max.apply(null, values) * 1.15));
    const stepX = points.length > 1 ? iw / (points.length - 1) : 0;
    const xy = points.map((p, i) => ({
      x: pad.l + i * stepX,
      y: pad.t + ih - (Number(p.value) || 0) / maxVal * ih,
      label: p.label,
      value: p.value,
    }));

    const ticks = 4;
    let grid = '';
    for (let i = 0; i <= ticks; i++) {
      const y = pad.t + ih - (ih / ticks) * i;
      const val = Math.round(maxVal / ticks * i);
      grid += `<line x1="${pad.l}" y1="${y}" x2="${w - pad.r}" y2="${y}" stroke="${gridColor}" stroke-dasharray="${i === 0 ? '' : '3 3'}"/>`;
      grid += `<text x="${pad.l - 8}" y="${y + 4}" text-anchor="end" fill="${textColor}" font-size="10">${val}</text>`;
    }

    const linePath = xy.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
    const areaPath = linePath + ` L${xy[xy.length - 1].x.toFixed(1)},${pad.t + ih} L${xy[0].x.toFixed(1)},${pad.t + ih} Z`;
    const labelEvery = Math.max(1, Math.ceil(points.length / 7));
    const labels = xy.map((p, i) => (i % labelEvery === 0 || i === xy.length - 1)
      ? `<text x="${p.x.toFixed(1)}" y="${h - 7}" text-anchor="middle" fill="${textColor}" font-size="10">${esc(p.label)}</text>` : '').join('');
    const dots = xy.map((p, i) => `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${i === xy.length - 1 ? 4 : 2.5}" fill="${o.color}" stroke="${o.dark ? '#10243D' : '#fff'}" stroke-width="2"/>`).join('');

    const gradId = 'grad_' + Math.random().toString(36).slice(2, 8);
    el.innerHTML = `<div class="chart-box">
      <svg class="chart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
        <defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${o.color}" stop-opacity="0.24"/>
          <stop offset="100%" stop-color="${o.color}" stop-opacity="0"/>
        </linearGradient></defs>
        ${grid}
        <path d="${areaPath}" fill="url(#${gradId})"/>
        <path d="${linePath}" fill="none" stroke="${o.color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>
        ${dots}${labels}
        <line class="chart-hover-line" x1="0" y1="${pad.t}" x2="0" y2="${pad.t + ih}" stroke="${o.color}" stroke-opacity=".45" stroke-dasharray="3 3" style="display:none"/>
      </svg>
      <div class="chart-tooltip"></div>
    </div>`;

    const box = el.querySelector('.chart-box');
    const tip = el.querySelector('.chart-tooltip');
    const guide = el.querySelector('.chart-hover-line');
    box.addEventListener('mousemove', (e) => {
      const rect = box.getBoundingClientRect();
      const rx = (e.clientX - rect.left) / rect.width * w;
      let nearest = xy[0];
      xy.forEach((p) => { if (Math.abs(p.x - rx) < Math.abs(nearest.x - rx)) nearest = p; });
      guide.style.display = '';
      guide.setAttribute('x1', nearest.x);
      guide.setAttribute('x2', nearest.x);
      tip.textContent = `${nearest.label}：${nearest.value}${o.unit}`;
      tip.style.left = (nearest.x / w * 100) + '%';
      tip.style.top = (nearest.y / h * 100) + '%';
      tip.classList.add('show');
    });
    box.addEventListener('mouseleave', () => {
      guide.style.display = 'none';
      tip.classList.remove('show');
    });
  }

  function donut(container, items, opts) {
    const el = typeof container === 'string' ? document.getElementById(container) : container;
    if (!el) return;
    const o = Object.assign({ centerLabel: '总计', size: 150 }, opts || {});
    const list = (items || []).filter((x) => Number(x.value) > 0);
    const total = list.reduce((s, x) => s + Number(x.value), 0);
    if (!total) {
      el.innerHTML = '<div class="empty-state py-4"><div class="empty-icon"><i class="bi bi-pie-chart"></i></div><h6>暂无统计数据</h6></div>';
      return;
    }
    const r = 56, cx = 75, cy = 75, c = 2 * Math.PI * r;
    let acc = 0;
    const arcs = list.map((item, i) => {
      const frac = Number(item.value) / total;
      const dash = `${(frac * c).toFixed(2)} ${(c - frac * c).toFixed(2)}`;
      const offset = -acc * c;
      acc += frac;
      const color = item.color || PALETTE[i % PALETTE.length];
      return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="18"
        stroke-dasharray="${dash}" stroke-dashoffset="${offset.toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${esc(item.label)}: ${item.value}</title></circle>`;
    }).join('');
    const legend = list.map((item, i) => `<div class="legend-item">
      <span class="swatch" style="background:${item.color || PALETTE[i % PALETTE.length]}"></span>
      <span>${esc(item.label)}</span><strong class="tabular">${item.value}</strong>
    </div>`).join('');
    el.innerHTML = `<div class="donut-wrap">
      <svg width="${o.size}" height="${o.size}" viewBox="0 0 150 150" style="flex:0 0 auto">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#EEF2F7" stroke-width="18"/>
        ${arcs}
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" class="donut-center">${total}</text>
        <text x="${cx}" y="${cy + 14}" text-anchor="middle" class="donut-sub">${esc(o.centerLabel)}</text>
      </svg>
      <div class="chart-legend flex-column" style="gap:7px">${legend}</div>
    </div>`;
  }

  function rank(container, items, opts) {
    const el = typeof container === 'string' ? document.getElementById(container) : container;
    if (!el) return;
    const o = Object.assign({ unit: '条' }, opts || {});
    const list = items || [];
    if (!list.length) { el.innerHTML = '<div class="text-center text-muted small py-4">暂无排行数据</div>'; return; }
    const max = Math.max.apply(null, list.map((x) => Number(x.value) || 0)) || 1;
    el.innerHTML = list.map((item, i) => `<div class="rank-row">
      <span class="rank-label" title="${esc(item.label)}">${esc(item.label)}</span>
      <span class="swatch" style="width:8px;height:8px;border-radius:2px;background:${PALETTE[i % PALETTE.length]}"></span>
      <div class="rank-bar"><div style="width:${(Number(item.value) / max * 100).toFixed(1)}%;background:${PALETTE[i % PALETTE.length]}"></div></div>
      <span class="rank-value">${item.value}</span>
    </div>`).join('') + `<div class="text-end text-muted-3" style="font-size:10px">单位：${esc(o.unit)}</div>`;
  }

  global.Charts = { PALETTE, line, donut, rank };
})(window);
