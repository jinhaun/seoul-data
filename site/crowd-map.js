/* 서울시 관측값과 오픈스트리트맵 바탕 지도를 별도로 표시합니다. */
(() => {
  'use strict';

  const CENTER = {x: 126.985, y: 37.555};
  const LONGITUDE_RATIO = Math.cos(CENTER.y * Math.PI / 180);
  const ZOOM_LEVELS = [1, 1.55, 2.4, 3.7, 5.75];
  const byId = id => document.getElementById(id);
  const layers = {
    park: {fill: '#dfe7d7', stroke: '#d0ddc8', width: 1},
    water: {fill: '#b7d4db'},
    'han-river': {fill: '#75b6d2'},
    stream: {stroke: '#83b5c8', width: 1.15},
    road: {stroke: '#dccba7', width: 1.05},
    bridge: {stroke: '#c0a776', width: 1.1}
  };

  function rings(geometry) {
    switch (geometry.type) {
      case 'MultiPolygon': return geometry.coordinates.flat();
      case 'Polygon':
      case 'MultiLineString': return geometry.coordinates;
      case 'LineString': return [geometry.coordinates];
      default: return [];
    }
  }

  function projection(chart) {
    return ([lng, lat]) => [chart.scales.x.getPixelForValue(lng), chart.scales.y.getPixelForValue(lat)];
  }

  function trace(ctx, geometry, project) {
    ctx.beginPath();
    const polygon = geometry.type.endsWith('Polygon');
    for (const line of rings(geometry)) {
      for (const [index, point] of line.entries()) {
        const [x, y] = project(point);
        if (index === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      if (polygon) ctx.closePath();
    }
  }

  function paint(ctx, feature, project, style) {
    trace(ctx, feature.geometry, project);
    if (style.fill) {
      ctx.fillStyle = style.fill;
      ctx.fill('evenodd');
    }
    if (style.stroke) {
      ctx.strokeStyle = style.stroke;
      ctx.lineWidth = style.width;
      ctx.stroke();
    }
  }

  function districtCenter(feature) {
    const polygon = rings(feature.geometry).reduce((largest, ring) => ring.length > largest.length ? ring : largest, []);
    const [x, y] = polygon.reduce(([lng, lat], point) => [lng + point[0], lat + point[1]], [0, 0]);
    return [x / polygon.length, y / polygon.length];
  }

  function label(ctx, chartArea, placed, name, x, y, color, background = '#fbfcf6') {
    const width = ctx.measureText(name).width + 8;
    const box = {left: x, right: x + width, top: y - 8, bottom: y + 8};
    const inside = box.left > chartArea.left && box.right < chartArea.right &&
      box.top > chartArea.top && box.bottom < chartArea.bottom;
    if (!inside || placed.some(r => box.left < r.right && box.right > r.left && box.top < r.bottom && box.bottom > r.top)) return;
    placed.push(box);
    ctx.lineWidth = 3;
    ctx.strokeStyle = background;
    ctx.strokeText(name, x + 4, y);
    ctx.fillStyle = color;
    ctx.fillText(name, x + 4, y);
  }

  function drawHanLabels(chart, project, anchors, placed, font) {
    const {ctx, chartArea: area} = chart;
    const dots = chart.getDatasetMeta(0).data;
    const labelLimit = chart.width < 470 ? 1 : 2;
    const positions = [];
    ctx.font = `900 ${chart.width < 470 ? 13 : 15}px ${font}`;
    const half = ctx.measureText('한강').width / 2;
    for (const anchor of anchors) {
      if (positions.length >= labelLimit) break;
      const [riverX, riverY] = project(anchor);
      if (positions.some(([oldX, oldY]) => Math.hypot(oldX - riverX, oldY - riverY) < chart.width * .27)) continue;
      for (const [dx, dy] of [[0, 0], [0, -9], [0, 9], [8, -9], [-8, -9], [8, 9], [-8, 9], [0, -16], [0, 16]]) {
        const x = riverX + dx, y = riverY + dy;
        if (x + half > area.right - 45 && y < area.top + 138) continue;
        if (dots.some(dot => Math.abs(dot.x - x) < half + dot.options.radius + 3 &&
          Math.abs(dot.y - y) < 8 + dot.options.radius)) continue;
        const previous = placed.length;
        label(ctx, area, placed, '한강', x - half - 4, y, '#133f5b', '#ddf2fa');
        if (placed.length > previous) {
          positions.push([x, y]);
          break;
        }
      }
    }
  }

  async function getFeatures(url) {
    const response = await fetch(url);
    if (!response.ok) return [];
    return (await response.json()).features ?? [];
  }

  function mountCrowdMap({now, levels, levelColor, formatNumber, font}) {
    const canvas = byId('cMap');
    const viewport = byId('mapViewport');
    const placeInput = byId('mapPlace');
    const zoomIn = byId('mapZoomIn');
    const zoomOut = byId('mapZoomOut');
    const reset = byId('mapReset');
    const scale = byId('mapScale');
    const places = (now.all || []).filter(p => Number.isFinite(p.lng) && Number.isFinite(p.lat));
    const sorted = [...places].sort((a, b) => b.max - a.max);
    const maxPopulation = Math.max(1, ...sorted.map(p => Number(p.max) || 0));
    const topNames = new Set(sorted.slice(0, 4).map(p => p.p));
    const byName = new Map(places.map(p => [p.p, p]));
    let zoom = 0;
    let center = {...CENTER};
    let active = null;
    let districts = [];
    let terrain = [];
    let riverLabels = [];
    let drag = null;
    let lastDrag = -Infinity;

    byId('mapChip').textContent = now.base ? now.base.slice(11) + ' 기준' : '';
    for (const level of levels) {
      const item = document.createElement('span');
      const dot = document.createElement('i');
      dot.className = 'dot';
      dot.style.background = levelColor(level);
      item.append(dot, level);
      byId('mapLg').append(item);
    }
    for (const name of [...byName.keys()].sort((a, b) => a.localeCompare(b, 'ko'))) {
      placeInput.add(new Option(name, name));
    }
    placeInput.disabled = !places.length;
    if (!places.length) byId('mapPlaceName').textContent = '관측 자료가 없습니다.';

    function visibleBounds(width, height) {
      const aspect = Math.max(1, width - 24) / Math.max(1, height - 24);
      const factor = ZOOM_LEVELS[zoom];
      const dx = Math.max(.219, .148 * aspect / LONGITUDE_RATIO) / factor;
      const dy = Math.max(.148, .219 * LONGITUDE_RATIO / aspect) / factor;
      return {
        x: {min: center.x - dx, max: center.x + dx},
        y: {min: center.y - dy, max: center.y + dy}
      };
    }

    function updateBounds(chart, size = chart) {
      const limits = visibleBounds(size.width, size.height);
      Object.assign(chart.options.scales.x, limits.x);
      Object.assign(chart.options.scales.y, limits.y);
    }

    const backdrop = {
      id: 'seoul-geography',
      beforeDatasetsDraw(chart) {
        const {ctx, chartArea: area} = chart;
        const project = projection(chart);
        ctx.save();
        ctx.beginPath();
        ctx.rect(area.left, area.top, area.width, area.height);
        ctx.clip();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        for (const district of districts) {
          paint(ctx, district, project, {fill: '#fcfcf8', stroke: '#8d9ca6', width: 1.9});
        }
        for (const feature of terrain) {
          const style = layers[feature.properties.kind];
          if (style) paint(ctx, feature, project, style);
        }
        for (const district of districts) {
          paint(ctx, district, project, {stroke: '#a7b1b8', width: .65});
        }
        ctx.textBaseline = 'middle';
        ctx.textAlign = 'left';
        const placed = [];
        drawHanLabels(chart, project, riverLabels, placed, font);
        ctx.font = `800 10px ${font}`;
        const labelPoint = (name, point, color, background) => {
          const [x, y] = project(point);
          label(ctx, area, placed, name, x - ctx.measureText(name).width / 2 - 4, y, color, background);
        };
        for (const feature of terrain) {
          const {kind, name, label: point} = feature.properties;
          if (point && ((zoom >= 1 && kind !== 'bridge') || zoom >= 2)) {
            if (kind !== 'road') labelPoint(name, point, ['water', 'stream'].includes(kind) ? '#28637a' : '#52613f',
              ['water', 'stream'].includes(kind) ? '#e0edf1' : '#f6f9ec');
          }
        }
        for (const district of districts) {
          labelPoint(district.properties['자치구'], district.properties.center, '#435464');
        }
        ctx.restore();
      },
      afterDatasetsDraw(chart) {
        const {ctx, chartArea: area} = chart;
        const markers = chart.getDatasetMeta(0).data;
        ctx.save();
        ctx.textBaseline = 'middle';
        ctx.font = `900 11px ${font}`;
        const placed = [];
        const index = sorted.indexOf(active);
        if (index !== -1) {
          const {x, y, options} = markers[index];
          ctx.beginPath();
          ctx.arc(x, y, options.radius + 3, 0, Math.PI * 2);
          ctx.strokeStyle = '#142941';
          ctx.lineWidth = 2;
          ctx.stroke();
          const text = active.p;
          const left = x + options.radius + 8;
          const xLabel = left + ctx.measureText(text).width + 8 < area.right ?
            left : x - options.radius - 16 - ctx.measureText(text).width;
          label(ctx, area, placed, text, xLabel, y, '#142941');
        }
        for (const [i, place] of sorted.entries()) {
          if (placed.length >= (chart.width < 470 ? 6 : 12)) break;
          if (place === active || (zoom < 2 && !topNames.has(place.p)) || (chart.width < 470 && zoom === 0)) continue;
          const {x, y, options} = markers[i];
          label(ctx, area, placed, place.p.replace(/ 관광특구$/, ''), x + options.radius + 5, y, '#142941');
        }
        ctx.restore();
        const pixelsPerKm = Math.abs(chart.scales.x.getPixelForValue(CENTER.x + 1 / (111.32 * LONGITUDE_RATIO)) -
          chart.scales.x.getPixelForValue(CENTER.x));
        const km = [10, 5, 2, 1, .5].find(distance => distance * pixelsPerKm <= 84);
        if (km && pixelsPerKm > 0) {
          scale.style.width = `${Math.round(km * pixelsPerKm)}px`;
          scale.textContent = km === .5 ? '500미터' : `${km}킬로미터`;
        }
      }
    };

    const radius = c => {
      const compact = zoom === 0 && c.chart.width < 340;
      const share = Math.sqrt(Math.max(0, Number(c.raw?.place.max) || 0) / maxPopulation);
      return compact ? 2.8 + 8 * share : 3.7 + 10.5 * share;
    };
    const initial = visibleBounds(canvas.parentNode.clientWidth, canvas.parentNode.clientHeight);
    const chart = new Chart(canvas, {
      type: 'scatter',
      data: {datasets: [{
        data: sorted.map(place => ({x: place.lng, y: place.lat, place})),
        pointRadius: radius,
        pointHoverRadius: c => radius(c) + 2,
        backgroundColor: c => levelColor(c.raw?.place.lvl) + 'e6',
        borderColor: '#fffefa',
        borderWidth: 1.3
      }]},
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, layout: {padding: 12},
        plugins: {legend: {display: false}, tooltip: {enabled: false}},
        scales: {
          x: {display: false, ...initial.x},
          y: {display: false, ...initial.y}
        },
        onResize: updateBounds,
        onHover: (event, markers) => { canvas.style.cursor = markers.length ? 'pointer' : ''; },
        onClick: (_event, markers) => {
          if (markers.length && performance.now() - lastDrag > 200) select(sorted[markers[0].index]);
        }
      },
      plugins: [backdrop]
    });

    function refresh() {
      zoomIn.disabled = zoom >= ZOOM_LEVELS.length - 1;
      zoomOut.disabled = zoom === 0;
      viewport.dataset.zoom = zoom;
      updateBounds(chart);
      chart.update('none');
    }

    function select(place, locate = false) {
      active = place || null;
      placeInput.value = place?.p || '';
      byId('mapPlaceKind').textContent = place?.c || '관측 장소';
      byId('mapPlaceName').textContent = place?.p || (places.length ? '장소를 선택하세요' : '관측 자료가 없습니다.');
      byId('mapPlaceStats').hidden = !place;
      if (place) {
        byId('mapPlaceLevel').textContent = place.lvl || '혼잡도 자료 없음';
        byId('mapPlaceDot').style.background = levelColor(place.lvl);
        byId('mapPlacePopulation').textContent = Number.isFinite(place.max) ? `추정 최대 ${formatNumber(place.max)}명` : '인구 자료 없음';
      }
      if (locate && place) {
        zoom = Math.max(2, zoom);
        center = {x: place.lng, y: place.lat};
      }
      refresh();
    }

    function setZoom(next) {
      zoom = Math.max(0, Math.min(ZOOM_LEVELS.length - 1, next));
      if (!zoom) center = {...CENTER};
      refresh();
    }

    function pan(dx, dy) {
      const {x, y} = chart.scales;
      const lng = center.x - dx * (x.max - x.min) / chart.chartArea.width;
      const lat = center.y + dy * (y.max - y.min) / chart.chartArea.height;
      center = {x: Math.max(126.73, Math.min(127.22, lng)), y: Math.max(37.39, Math.min(37.72, lat))};
      refresh();
    }

    placeInput.addEventListener('change', () => select(byName.get(placeInput.value), true));
    zoomIn.addEventListener('click', () => setZoom(zoom + 1));
    zoomOut.addEventListener('click', () => setZoom(zoom - 1));
    reset.addEventListener('click', () => setZoom(0));
    refresh();
    canvas.addEventListener('pointerdown', event => {
      if (!zoom || !event.isPrimary || event.button !== 0) return;
      canvas.setPointerCapture(event.pointerId);
      drag = {x: event.clientX, y: event.clientY, moved: false};
    });
    canvas.addEventListener('pointermove', event => {
      if (!drag || !event.isPrimary) return;
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag = {x: event.clientX, y: event.clientY, moved: true};
      viewport.classList.add('is-dragging');
      pan(dx, dy);
    });
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
      canvas.addEventListener(type, () => {
        if (drag?.moved) lastDrag = performance.now();
        drag = null;
        viewport.classList.remove('is-dragging');
      });
    }
    canvas.addEventListener('keydown', event => {
      const directions = {ArrowLeft: [42, 0], ArrowRight: [-42, 0], ArrowUp: [0, 42], ArrowDown: [0, -42]};
      if (event.key === '+' || event.key === '=') setZoom(zoom + 1);
      else if (event.key === '-') setZoom(zoom - 1);
      else if (event.key === 'Home') setZoom(0);
      else if (zoom && directions[event.key]) pan(...directions[event.key]);
      else return;
      event.preventDefault();
    });

    Promise.allSettled([getFeatures('site/seoul_gu.geojson'), getFeatures('site/seoul-map-detail.geojson?v=20261208-hangang')]).then(([gu, detail]) => {
      districts = gu.status === 'fulfilled' ? gu.value : [];
      for (const feature of districts) feature.properties.center = districtCenter(feature);
      const geography = detail.status === 'fulfilled' ? detail.value : [];
      terrain = geography.filter(feature => feature.properties.kind !== 'han-label');
      riverLabels = geography.filter(feature => feature.properties.kind === 'han-label').map(feature => feature.geometry.coordinates);
      if (!terrain.length) {
        document.querySelector('.map-credit').hidden = true;
        byId('mapHelp').append(' 지도 바탕의 상세 지형은 잠시 뒤 다시 확인해 주세요.');
      }
      viewport.dataset.features = geography.length;
      chart.draw();
    });
  }

  window.mountCrowdMap = mountCrowdMap;
})();
