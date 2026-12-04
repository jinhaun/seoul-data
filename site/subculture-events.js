(() => {
  'use strict';

  const list = document.getElementById('subcultureList');
  const status = document.getElementById('subcultureStatus');
  const controls = [...document.querySelectorAll('[data-subculture-period]')];
  const themes = {animation: '애니메이션', games: '게임·캐릭터', webtoon: '웹툰·동인'};
  const liveUrl = 'https://raw.githubusercontent.com/jinhaun/seoul-data/main/site/subculture-events.json';
  const seoulDate = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
  let catalog;
  let active = 'today';

  function node(tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }

  function safeLink(value) {
    try {
      const link = new URL(value);
      return link.protocol === 'https:' && !link.username && !link.password ? link.href : '';
    } catch {
      return '';
    }
  }

  function card(event) {
    const box = document.createElement('article');
    box.append(node('span', [themes[event.theme], event.format].filter(Boolean).join(' · ')));
    box.append(node('h4', event.name));
    const duration = event.start_date === event.end_date ? event.start_date : `${event.start_date} ~ ${event.end_date}`;
    const lines = [duration, `${event.venue} · ${event.address}`, event.event_hours, event.admission];
    box.append(...lines.filter(Boolean).map(text => node('p', text)));
    const url = safeLink(event.source_url);
    if (url) {
      const link = node('a', `${event.source_name || '공식'} 안내 보기`);
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      box.append(link);
    }
    return box;
  }

  function render() {
    for (const button of controls) button.setAttribute('aria-pressed', String(button.dataset.subculturePeriod === active));
    if (!catalog) return;
    const view = catalog.items.filter(event => Object.hasOwn(themes, event.theme) && event.end_date >= seoulDate &&
      (active === 'today' ? event.start_date <= seoulDate : event.start_date > seoulDate));
    view.sort((a, b) => (active === 'today' ? a.end_date.localeCompare(b.end_date) : a.start_date.localeCompare(b.start_date)) ||
      a.name.localeCompare(b.name, 'ko'));
    list.replaceChildren(...view.map(card));
    const label = active === 'today' ? '오늘' : '예정';
    status.textContent = view.length ? `${label} 행사 ${view.length}건 · 목록 기준 ${catalog.as_of}`
      : `${label}에 해당하는 행사가 아직 없어요.`;
  }

  async function read(url) {
    const response = await fetch(url, {cache: 'no-store', signal: AbortSignal.timeout(6500)});
    if (!response.ok) throw new Error('행사 목록 조회 실패');
    const data = await response.json();
    if (!Array.isArray(data.items) || !/^\d{4}-\d{2}-\d{2}$/.test(data.as_of)) throw new Error('행사 목록 형식 확인 필요');
    return data;
  }

  for (const button of controls) button.addEventListener('click', () => {
    active = button.dataset.subculturePeriod;
    render();
  });

  read(liveUrl).catch(() => read('site/subculture-events.json')).then(data => {
    catalog = data;
    render();
  }).catch(() => { status.textContent = '행사 목록을 불러오지 못했어요.'; });
})();
