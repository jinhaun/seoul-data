"""공식 행사 일정에서 서울의 서브컬처 방문 후보를 확인합니다."""

import json
import re
from datetime import date, datetime, timedelta, timezone
from functools import cache
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
from xml.etree.ElementTree import ParseError
from zlib import error as CompressionError

from subculture_area_popups import daewon_popups, hyundai_popups
from subculture_notices import illustar_events, lotte_popups, webtoon_popups
from subculture_venue_notices import animate_popups, daewon_yongsan_popups, moaeku_popups


CATALOG = Path(__file__).resolve().parents[1] / 'site' / 'subculture-events.json'
COEX = 'https://www.coex.co.kr/event/full-schedules/'
DUEX = ('https://duex.co.kr/page/22', 'https://duex.co.kr/page/21_2')
USER_AGENT = 'SeoulDataEvents/1.0 (+https://github.com/jinhaun/seoul-data)'
SEOUL = timezone(timedelta(hours=9))
KST_DATE = re.compile(r'(?<!\d)(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})(?!\d)')
UNAVAILABLE = re.compile(r'취소|무기한\s*연기|비공개|초청자\s*전용|관계자\s*전용|참가자\s*모집')
THEMES = (
    ('webtoon', r'웹툰|만화|일러스타|코믹월드|일러스트레이션\s*페어|동인\s*행사'),
    ('animation', r'애니메이션|애니메이트|애니플러스|주술회전|애니\s*(?:박람회|전시|페스티벌)'),
    ('games', r'(?:게임|e스포츠|이스포츠)\s*(?:쇼|페스티벌|체험|대회|박람회|팝업)|보드게임|쿠키런|다마고치'),
)


def read(url):
    with urlopen(Request(url, headers={'User-Agent': USER_AGENT}), timeout=12) as response:
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ValueError('공식 사이트 주소가 변경됐습니다.')
        return response.read(2_000_000).decode(response.headers.get_content_charset() or 'utf-8')


@cache
def robots(origin):
    parser = RobotFileParser()
    try:
        rules = read(origin + '/robots.txt')
    except HTTPError as error:
        if error.code != 404:
            raise
        rules = ''
    if rules.lstrip().startswith('<'):
        raise ValueError('자동 조회 규칙을 확인할 수 없습니다.')
    parser.parse(rules.splitlines())
    return parser


def official_page(url):
    split = urlsplit(url)
    if not robots(f'{split.scheme}://{split.netloc}').can_fetch(USER_AGENT, url):
        raise ValueError('출처에서 이 페이지의 자동 조회를 허용하지 않습니다.')
    return read(url)


def plain(html):
    return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', html)).split())


def date_span(value):
    parts = KST_DATE.findall(value)
    if not 1 <= len(parts) <= 2:
        return None
    try:
        days = [date(*(int(part) for part in match)).isoformat() for match in parts]
    except ValueError:
        return None
    return (days[0], days[-1]) if days[0] <= days[-1] else None


def title_key(name):
    return re.sub(r'[\W_]+', '', name.replace('展', '전')).casefold()


def classify(name):
    if UNAVAILABLE.search(name):
        return None
    return next((theme for theme, pattern in THEMES if re.search(pattern, name, re.I)), None)


def coex_rows(html):
    cards = re.findall(r'''<a\b([^>]*\bclass=["']BlogEventItem-link["'][^>]*)>(.*?)</a>''', html, re.S)
    rows = {}
    for attrs, card in cards:
        href = re.search(r'''\bhref=(["'])(.*?)\1''', attrs)
        if not href:
            continue
        url = urlsplit(urljoin(COEX, unescape(href[2])))
        if url.scheme != 'https' or url.netloc != 'www.coex.co.kr' or not re.fullmatch(r'/exhibitions/[^/]+/?', url.path):
            continue
        href = urlunsplit((url.scheme, url.netloc, url.path, '', ''))
        fields = {}
        for name in ('tit', 'date', 'hall'):
            found = {plain(value) for value in re.findall(rf'''<[^>]*\bclass=["']BlogEventItemCont-{name}["'][^>]*>(.*?)</[^>]+>''', card, re.S)}
            if len(found) == 1:
                fields[name] = found.pop()
        if len(fields) == 3:
            rows[href] = fields
    return rows


def coex_events(today):
    seen = set()
    events = []
    for page in range(1, 11):
        query = urlencode(dict(list_type='LIST', search_start_date=today.strftime('%Y.%m.%d'),
                               search_end_date=(today + timedelta(days=90)).strftime('%Y.%m.%d'), var_page=page))
        rows = coex_rows(official_page(f'{COEX}?{query}'))
        if not rows and not seen:
            raise ValueError('현재 코엑스 일정의 행사명·날짜·장소를 읽을 수 없습니다.')
        fresh = rows.keys() - seen
        if not fresh:
            break
        seen.update(rows)
        for href in sorted(fresh):
            row = rows[href]
            name, venue = row['tit'], row['hall']
            theme, span = classify(name), date_span(row['date'])
            if not theme or not span or span[1] < today.isoformat() or not re.fullmatch(r'Hall\s+[A-D]\d?(?:\s*[,·/]\s*(?:Hall\s+)?[A-D]\d?)*', venue, re.I):
                continue
            events.append(dict(name=name, theme=theme, format='전시·행사', venue=f'코엑스 {venue}',
                               address='서울 강남구 영동대로 513', lat=37.5118242, lon=127.0591586,
                               start_date=span[0], end_date=span[1], source_name='코엑스', source_url=href,
                               automatic_source='coex', verified_on=today.isoformat()))
    return events, len(seen)


def duex_event(page, url, today):
    fields = {}
    for label, value in re.findall(r'<div class="now--title"><em>(.*?)</em></div>\s*<p class="now--desc">(.*?)</p>', page, re.S):
        label = plain(label)
        if label in fields:
            return None
        fields[label] = plain(value)
    name = fields.get('전시명', '')
    venue = fields.get('전시장소', '')
    span = date_span(fields.get('전시기간', ''))
    theme = classify(name)
    if not theme or not span or span[1] < today.isoformat() or not re.search(r'마포구\s*양화로\s*186\b', venue):
        return None
    hall = '홍대 1관' if url == DUEX[0] else '홍대 2관'
    return dict(name=name, theme=theme, format='전시', venue=f'덕스 {hall} · 지하 3층', address='서울 마포구 양화로 186',
                lat=37.5576984, lon=126.9260367, start_date=span[0], end_date=span[1], source_name='덕스',
                source_url=url, automatic_source='duex', verified_on=today.isoformat())


def notice_identity(url):
    source = urlsplit(url)
    query = source.query if source.hostname in ('www.webtoonscorp.com', 'www.animate-onlineshop.co.kr', 'moaeku.co.kr') else ''
    return source.hostname, unquote(source.path).rstrip('/'), query


def match(existing, candidate):
    if existing['address'] != candidate['address']:
        return False
    shared_notice = notice_identity(existing['source_url']) == notice_identity(candidate['source_url'])
    if shared_notice and candidate['automatic_source'] != 'duex':
        if item := candidate.get('source_item'):
            if item == existing.get('source_item'):
                return True
        else:
            return True
    return (title_key(existing['name']) == title_key(candidate['name']) and
            existing['start_date'] <= candidate['end_date'] and candidate['start_date'] <= existing['end_date'])


def merge(catalog, found, today):
    items = list(catalog['items'])
    changed = 0
    for candidate in found:
        same = next((index for index, entry in enumerate(items) if match(entry, candidate)), None)
        if same is None:
            items.append(candidate)
            changed += 1
        elif (candidate['automatic_source'] == 'illustar' and not items[same].get('automatic_source')
              and items[same]['source_name'] == candidate['source_name']):
            # 매칭된 기존 판매전은 실제 방문객용 공식 공지로 연결합니다.
            items[same] = {**items[same], **candidate}
            changed += 1
        elif items[same].get('automatic_source') == candidate['automatic_source']:
            previous = items[same]
            compared = {key: value for key, value in candidate.items() if key != 'verified_on'}
            if any(previous.get(key) != value for key, value in compared.items()):
                items[same] = candidate
                changed += 1
    if not changed:
        return catalog, 0
    return {**catalog, 'as_of': today.isoformat(), 'items': items}, changed


def main():
    today = datetime.now(SEOUL).date()
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    found = []
    succeeded = 0
    try:
        events, scanned = coex_events(today)
        print(f'코엑스 일정 {scanned}건 확인, 해당 테마 {len(events)}건')
        found.extend(events)
        succeeded += 1
    except (URLError, OSError, UnicodeError, ValueError) as error:
        print(f'코엑스 일정 확인 실패 ({type(error).__name__})')
    for url in DUEX:
        try:
            event = duex_event(official_page(url), url, today)
            if event:
                found.append(event)
            succeeded += 1
        except (URLError, OSError, UnicodeError, ValueError) as error:
            print(f'덕스 일정 확인 실패 ({type(error).__name__})')
    for label, source in (('롯데월드 소식', lotte_popups), ('네이버웹툰 보도자료', webtoon_popups)):
        try:
            events, scanned = source(official_page, today)
            found.extend(events)
            print(f'{label} {scanned}건 확인, 서울 팝업 {len(events)}건')
            succeeded += 1
        except (URLError, OSError, UnicodeError, ValueError, ParseError) as error:
            print(f'{label} 확인 실패 ({type(error).__name__})')
    for label, source in (
        ('더현대 서울 팝업 일정', hyundai_popups),
        ('대원미디어 팝콘D플레이', daewon_popups),
        ('애니메이트 홍대 행사 공지', animate_popups),
        ('팝콘D스퀘어 용산 공지', daewon_yongsan_popups),
        ('모애쿠 용산 팝업 공지', moaeku_popups),
    ):
        try:
            events, scanned, skipped = source(official_page, today)
            found.extend(events)
            print(f'{label} {scanned}건 확인, 서울 팝업 {len(events)}건, 상세 확인 실패 {skipped}건')
            succeeded += 1
        except (URLError, OSError, UnicodeError, ValueError) as error:
            print(f'{label} 확인 실패 ({type(error).__name__})')
    try:
        events, scanned, skipped = illustar_events(official_page, today)
        found.extend(events)
        print(f'일러스타 공지 {scanned}건 확인, 서울 일정 {len(events)}건, 상세 확인 실패 {skipped}건')
        succeeded += 1
    except (URLError, OSError, UnicodeError, ValueError, CompressionError) as error:
        print(f'일러스타 공지 확인 실패 ({type(error).__name__})')
    if not succeeded:
        raise SystemExit('공식 일정 조회가 모두 실패했습니다. 공용 목록은 기존 자료를 사용합니다.')
    result, changed = merge(catalog, found, today)
    if changed:
        staging = CATALOG.with_suffix('.json.tmp')
        staging.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        staging.replace(CATALOG)
    print(f'서브컬처 행사 {len(result["items"])}건, 추가 또는 변경 {changed}건')


if __name__ == '__main__':
    main()
