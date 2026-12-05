(() => {
  const section = document.getElementById('morning-population');
  if (!section) return;

  const repository = 'https://raw.githubusercontent.com/jinhaun/seoul-data/main/';
  const status = document.getElementById('morning-population-status');
  const entries = [
    ['grid', '서울 생활인구'],
    ['domestic', '지역별 내국인 방문자'],
    ['foreign', '지역별 외국인 방문자']
  ];

  function link(text, url) {
    const anchor = document.createElement('a');
    anchor.textContent = text;
    anchor.href = url;
    return anchor;
  }

  async function loadLatest() {
    try {
      const response = await fetch(repository + 'site/morning-population.json', {cache: 'no-store'});
      if (!response.ok) throw new Error();
      const data = await response.json();
      status.textContent = '마지막 확인 ' + data.checked;
      for (const [key, label] of entries) {
        const item = data[key];
        const row = section.querySelector('[data-population-source="' + key + '"]');
        row.querySelector('[data-population-date]').textContent = item.date || '자료 없음';
        const details = row.querySelector('[data-population-download]');
        if (item.csv) {
          details.append(link(key === 'grid' ? '시간대별 합계' : label + ' 자료', repository + item.csv));
        }
        if (item.raw) {
          details.append(' · ', link('압축 원본', item.raw));
        }
        if (item.error) {
          if (details.childNodes.length) details.append(' · ');
          details.append(item.error);
        }
      }
    } catch {
      status.textContent = '아침 수집 자료를 불러오지 못했어요.';
    }
  }

  loadLatest();
})();
