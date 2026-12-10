(() => {
  const root = document.getElementById('morning-population');
  if (!root) return;

  const byId = id => document.getElementById(id);
  const status = byId('pop-view-state');
  const kinds = ['내국인', '외국인'];
  const format = new Intl.NumberFormat('ko-KR', {maximumFractionDigits: 0});
  const people = value => value == null ? '자료 없음' : format.format(value) + '명';
  const axisValue = value => value >= 10000 ? format.format(value / 10000) + '만' : format.format(value);
  const monthLabel = month => month.slice(0, 4) + '년 ' + Number(month.slice(5)) + '월';
  const hourLabel = hour => String(hour).padStart(2, '0') + '시';
  const make = (tag, content) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    return node;
  };

  function options(id, values) {
    byId(id).replaceChildren(...values.map(([value, title]) => {
      const item = make('option', title);
      item.value = value;
      return item;
    }));
  }

  function fillTable(parent, headers, rows) {
    const table = make('table');
    const head = table.createTHead().insertRow();
    headers.forEach(label => {
      const th = make('th', label);
      th.scope = 'col';
      head.append(th);
    });
    const body = table.createTBody();
    rows.forEach(row => {
      const tr = body.insertRow();
      row.forEach(value => { tr.insertCell().textContent = value; });
    });
    byId(parent).replaceChildren(table);
  }

  function lineChart(canvas, points, {selected = -1, fromZero = true} = {}) {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width < 90 || height < 70) return;
    const size = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * size);
    canvas.height = Math.round(height * size);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const styles = getComputedStyle(canvas);
    const color = (token, fallback) => styles.getPropertyValue(token).trim() || fallback;
    const primary = color('--teal', '#3b6b8d');
    const selectedColor = color('--accent', '#9e4d2f');
    const surface = color('--surface', '#fffefa');
    const grid = color('--line', '#d5dce3');
    ctx.scale(size, size);
    const values = points.flatMap(point => point.value == null ? [] : [point.value]);
    if (!values.length) return;

    const left = 55, right = width - 16, top = 15, bottom = height - 28;
    const min = fromZero ? 0 : Math.min(...values);
    const max = Math.max(...values);
    const span = Math.max(1, max - min, max * .001);
    const power = 10 ** Math.floor(Math.log10(span / 3));
    const step = ([1, 2, 5, 10].find(n => n * power >= span / 3) || 10) * power;
    const lo = Math.floor(min / step) * step;
    const hi = Math.max(lo + step, Math.ceil(max / step) * step);
    const x = index => points.length === 1 ? (left + right) / 2 : left + (right - left) * index / (points.length - 1);
    const y = value => bottom - (bottom - top) * (value - lo) / (hi - lo);
    const stroke = (x1, y1, x2, y2, color) => {
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    };

    ctx.font = '11px system-ui, sans-serif';
    ctx.fillStyle = color('--muted', '#505e6d');
    ctx.textAlign = 'right';
    for (let value = lo; value <= hi; value += step) {
      stroke(left, y(value), right, y(value), grid);
      ctx.fillText(axisValue(value), left - 5, y(value) + 4);
    }
    const labels = Math.max(2, Math.min(5, Math.floor(width / 78), points.length));
    const indexes = fromZero
      ? new Set(Array.from({length: labels}, (_, i) => Math.round(i * (points.length - 1) / (labels - 1))))
      : [0, 6, 12, 18, 23];
    indexes.forEach(index => {
      ctx.textAlign = index === points.length - 1 ? 'right' : 'center';
      ctx.fillText(points[index].label, x(index), height - 6);
    });

    ctx.lineWidth = 2.5;
    for (let index = 1; index < points.length; index++) {
      const a = points[index - 1], b = points[index];
      if (a.value != null && b.value != null && !a.partial && !b.partial) {
        stroke(x(index - 1), y(a.value), x(index), y(b.value), primary);
      }
    }
    if (selected >= 0) {
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      stroke(x(selected), top, x(selected), bottom, selectedColor);
      ctx.setLineDash([]);
    }
    points.forEach(({value, partial}, index) => {
      if (value == null) return;
      const chosen = index === selected;
      ctx.beginPath();
      ctx.arc(x(index), y(value), chosen ? 5 : partial ? 4 : 2.5, 0, 2 * Math.PI);
      ctx.fillStyle = partial ? surface : chosen ? selectedColor : primary;
      ctx.fill();
      if (partial || chosen) {
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = chosen ? selectedColor : primary;
        ctx.stroke();
      }
    });
  }

  function monthSeries(months) {
    const indexed = new Map(months.map(item => [item[0], item]));
    const start = months[0][0], end = months.at(-1)[0];
    const result = [];
    let [year, number] = start.split('-').map(Number);
    for (;;) {
      const key = String(year) + '-' + String(number).padStart(2, '0');
      result.push(indexed.get(key) || [key, 0, [0, 0], [null, null]]);
      if (key === end) return result;
      number++;
      if (number === 13) { year++; number = 1; }
    }
  }

  function accept(data) {
    const {regions, population, months} = data;
    const dates = Object.keys(population).reverse();
    const history = months.length ? monthSeries(months) : [];
    let type = 0, region = null, all = false;
    let visitorPoints = [], hourPoints = [];
    let currentView = months.length ? 'visitors' : 'people';

    if (!dates.length && !months.length) {
      status.textContent = '아직 표시할 자료가 없습니다.';
      return;
    }

    options('pop-month', [...months].reverse().map(([month]) => [month, monthLabel(month)]));
    options('pop-region', regions.map((name, index) => [index, name]));
    options('pop-date', dates.map(day => [day, day.replaceAll('-', '.')]));
    byId('pop-show-visitors').disabled = !months.length;
    byId('pop-show-people').disabled = !dates.length;
    if (months.length) {
      const recentComplete = months.findLast(([, expected, days]) => days.every(n => n === expected));
      byId('pop-month').value = (recentComplete || months.at(-1))[0];
    }

    function draw() {
      if (currentView === 'visitors') {
        lineChart(byId('pop-trend'), visitorPoints, {selected: visitorPoints.length - 1});
      } else {
        lineChart(byId('pop-hour-chart'), hourPoints, {selected: Number(byId('pop-hour').value), fromZero: false});
      }
    }

    function updateTrend(activeRegion) {
      const match = history.findIndex(([month]) => month === byId('pop-month').value);
      const [, , days, values] = history[match];
      byId('pop-region').value = activeRegion;
      byId('pop-trend-title').textContent = regions[activeRegion] + ' 월별 추이';
      byId('pop-trend-value').textContent = kinds[type] + ' 하루 평균 ' + people(values[type]?.[activeRegion]) + ' · ' + days[type] + '일 관측';
      const windowSize = byId('pop-window').value;
      const start = windowSize === 'all' ? 0 : Math.max(0, match + 1 - Number(windowSize));
      const pointMonths = history.slice(start, match + 1);
      visitorPoints = pointMonths.map(([month, expected, observed, averages]) => ({
        label: month.slice(2).replace('-', '.'),
        value: averages[type]?.[activeRegion] ?? null,
        partial: observed[type] < expected,
      }));
      byId('pop-trend').setAttribute('aria-label', regions[activeRegion] + ' ' + kinds[type] + ' 방문자 월별 흐름');
      fillTable('pop-trend-table', ['기준 월', '하루 평균', '관측일'], pointMonths.map(([month, expected, observed, averages]) => [
        monthLabel(month), people(averages[type]?.[activeRegion]), expected ? observed[type] + '/' + expected + '일' : '자료 없음',
      ]));
      root.querySelectorAll('[data-pop-region]').forEach(button => {
        button.setAttribute('aria-pressed', String(Number(button.dataset.popRegion) === activeRegion));
      });
      draw();
    }

    function renderVisitors() {
      const selected = byId('pop-month').value;
      const [month, expected, days, values] = months.find(item => item[0] === selected);
      const n = days[type], averages = values[type];
      const ranking = (averages || []).map((value, index) => ({value, index})).slice(1)
        .sort((a, b) => b.value - a.value || regions[a.index].localeCompare(regions[b.index], 'ko'));
      const first = ranking[0];
      byId('pop-month-note').textContent = monthLabel(month) + ' ' + kinds[type] + ' · ' + n + '/' + expected + '일'
        + (n === expected ? '' : ' · 자료가 있는 날만 계산했습니다.');
      byId('pop-city-value').textContent = people(averages?.[0]);
      byId('pop-first-value').textContent = first ? regions[first.index] + ' · ' + people(first.value) : '자료 없음';
      byId('pop-all').hidden = ranking.length <= 6;
      byId('pop-all').textContent = all ? '상위 6개 구만 보기' : '전체 25개 구 보기';
      byId('pop-all').setAttribute('aria-expanded', String(all));
      const items = ranking.slice(0, all ? ranking.length : 6).map(({value, index}, position) => {
        const item = make('li'), button = make('button');
        const bar = make('span'), fill = make('span');
        button.type = 'button';
        button.dataset.popRegion = index;
        bar.className = 'pop-bar';
        bar.setAttribute('aria-hidden', 'true');
        fill.style.width = (first.value ? value / first.value * 100 : 0) + '%';
        bar.append(fill);
        button.append(make('span', position + 1), make('span', regions[index]), bar, make('strong', people(value)));
        item.append(button);
        return item;
      });
      byId('pop-ranking').replaceChildren(...(items.length ? items : [make('li', '자치구 자료가 없습니다.')]));
      updateTrend(region ?? first?.index ?? 0);
    }

    function renderHour() {
      const date = byId('pop-date').value;
      const hour = Number(byId('pop-hour').value);
      const match = population[date][hour];
      const label = date.replaceAll('-', '.') + ' ' + hourLabel(hour);
      byId('pop-hour-label').textContent = label + ' · 생활인구 공개값 합계';
      byId('pop-hour-value').textContent = people(match?.[0]);
      byId('pop-hour-note').textContent = match
        ? '자료 ' + format.format(match[1]) + '칸 중 비공개 ' + format.format(match[2]) + '칸'
        : '이 시각의 자료가 없습니다.';
      byId('pop-hour').setAttribute('aria-valuetext', hourLabel(hour) + ' ' + people(match?.[0]));
      byId('pop-prev-hour').disabled = hour === 0;
      byId('pop-next-hour').disabled = hour === 23;
      draw();
    }

    function renderDate() {
      const date = byId('pop-date').value;
      const rows = population[date];
      hourPoints = rows.map((row, hour) => ({label: hourLabel(hour), value: row?.[0] ?? null}));
      byId('pop-hour-chart').setAttribute('aria-label', date.replaceAll('-', '.') + ' 시간별 생활인구 흐름');
      fillTable('pop-hour-table', ['시각', '생활인구 공개값 합계', '비공개 칸'], rows.map((row, hour) => [
        hourLabel(hour), people(row?.[0]), row ? format.format(row[2]) + '칸' : '자료 없음',
      ]));
      renderHour();
    }

    function setView(view) {
      currentView = view;
      byId('pop-visitors').hidden = view !== 'visitors';
      byId('pop-people').hidden = view !== 'people';
      byId('pop-show-visitors').setAttribute('aria-pressed', String(view === 'visitors'));
      byId('pop-show-people').setAttribute('aria-pressed', String(view === 'people'));
      if (view === 'visitors') renderVisitors();
      else renderDate();
    }

    byId('pop-show-visitors').addEventListener('click', () => setView('visitors'));
    byId('pop-show-people').addEventListener('click', () => setView('people'));
    byId('pop-month').addEventListener('change', renderVisitors);
    root.querySelectorAll('input[name="pop-kind"]').forEach(control => {
      control.addEventListener('change', () => {
        type = Number(control.value);
        renderVisitors();
      });
    });
    byId('pop-ranking').addEventListener('click', event => {
      const button = event.target.closest('[data-pop-region]');
      if (button) updateTrend(region = Number(button.dataset.popRegion));
    });
    byId('pop-all').addEventListener('click', () => {
      all = !all;
      renderVisitors();
    });
    byId('pop-region').addEventListener('change', event => updateTrend(region = Number(event.target.value)));
    byId('pop-window').addEventListener('change', () => updateTrend(Number(byId('pop-region').value)));
    byId('pop-date').addEventListener('change', renderDate);
    byId('pop-hour').addEventListener('input', renderHour);
    const shiftHour = step => {
      byId('pop-hour').value = Number(byId('pop-hour').value) + step;
      renderHour();
    };
    byId('pop-prev-hour').addEventListener('click', () => shiftHour(-1));
    byId('pop-next-hour').addEventListener('click', () => shiftHour(1));
    new ResizeObserver(draw).observe(root);
    setView(currentView);
    status.hidden = true;
  }

  async function load() {
    if (window.seoulPopulationPreview) {
      accept(window.seoulPopulationPreview);
      return;
    }
    const sources = [
      'https://raw.githubusercontent.com/jinhaun/seoul-data/main/site/population-view.json',
      'site/population-view.json'
    ];
    for (const source of sources) {
      let data;
      try {
        const response = await fetch(source, {cache: 'no-store', signal: window.AbortSignal?.timeout?.(8000)});
        if (!response.ok) continue;
        data = await response.json();
      } catch {
        continue;
      }
      if (!Array.isArray(data?.months) || !Array.isArray(data.regions) || !data.population) continue;
      accept(data);
      return;
    }
    status.textContent = '그래프 자료를 불러오지 못했습니다. 새로고침하거나 아래에서 자료를 내려받아 주세요.';
  }
  load();
})();
