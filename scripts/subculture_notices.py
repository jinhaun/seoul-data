"""공개된 관람 공지와 주최 측 소식을 행사 목록으로 바꿉니다."""

import base64
import json
import re
import zlib
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.error import URLError
from xml.etree import ElementTree


ILLUSTAR = 'https://illustar.net'
ILLUSTAR_NOTICES = 'https://api.illustar.net/v1/notice'
LOTTE = 'https://lotteworldrecruit.tistory.com/rss'
WEBTOON = 'https://www.webtoonscorp.com/ko/media'
VENUES = {
    '애니메이트 홍대점': ('서울 마포구 양화로 188', 37.5577392, 126.9264917),
    '아이파크몰 용산점': ('서울 용산구 한강대로23길 55', 37.5288167, 126.9645328),
    '더현대 서울': ('서울 영등포구 여의대로 108', 37.5258721, 126.9284461),
    '팝콘D스퀘어 성수': ('서울 성동구 연무장길 37-29', 37.5436664, 127.0537387),
    '서울스카이': ('서울 송파구 올림픽로 300', 37.5125091, 127.1024367),
    '롯데월드 아쿠아리움': ('서울 송파구 올림픽로 300', 37.5134549, 127.1047986),
    '롯데월드 어드벤처 서울': ('서울 송파구 올림픽로 240', 37.5109548, 127.0982168),
    '스타필드 코엑스몰': ('서울 강남구 영동대로 513', 37.5129230, 127.0581324),
    '코엑스': ('서울 강남구 영동대로 513', 37.5118242, 127.0591586),
    '일러스타 스테이지': ('서울 서대문구 연세로 13', 37.5567378, 126.9366173),
}
KOREAN_DAY = r'(?:(?:20\d{2}\s*년|내년)\s*)?(?:\d{1,2}\s*월\s*)?\d{1,2}\s*일(?:\s*\([월화수목금토일](?:요일)?\))?(?:\s*[월화수목금토일]요일)?'
DATE_RANGE = re.compile(rf'(?P<start>{KOREAN_DAY})\s*(?:~|～|[–—-]|부터)\s*(?P<end>{KOREAN_DAY})\s*(?:까지)?')
POPUP = re.compile(r'팝업|콘셉트\s*스토어|콜라보\s*카페|컬래버|체험전')
EXCLUDED = re.compile(r'취소|무기한\s*연기|초청자\s*전용|관계자\s*전용')


def from_html(html):
    lines = re.sub(r'</(?:p|div|li|h[1-6])>|<br\b[^>]*>', '\n', html, flags=re.I)
    return [text for line in lines.splitlines() if (text := ' '.join(unescape(re.sub(r'<[^>]+>', ' ', line)).split()))]


def notice_day(token, posted, default_month=None, year_hint=None):
    if not token:
        return None
    year_match = re.search(r'(20\d{2})\s*년', token)
    month = re.search(r'(\d{1,2})\s*월', token)
    day = re.search(r'(\d{1,2})\s*일', token)
    if not day or not (month or default_month):
        return None
    year = int(year_match[1]) if year_match else posted.year + 1 if '내년' in token else year_hint or posted.year
    try:
        return date(year, int(month[1]) if month else default_month, int(day[1]))
    except ValueError:
        return None


def plausible(start, end, posted, today):
    return bool(start and end and posted - timedelta(days=60) <= start <= posted + timedelta(days=120)
                and start <= end <= start + timedelta(days=120) and end >= today)


def explicit_range(lines, posted, today, year_hint=None):
    matches = set()
    for line in lines:
        for candidate in DATE_RANGE.finditer(line):
            start = notice_day(candidate['start'], posted, year_hint=year_hint)
            if not start:
                continue
            end = notice_day(candidate['end'], posted, start.month, start.year)
            if plausible(start, end, posted, today):
                matches.add((start, end))
    return matches.pop() if len(matches) == 1 else None


def event(name, theme, kind, place, venue, span, publisher, link, source, today):
    address, lat, lon = VENUES[place]
    return dict(name=name, theme=theme, format=kind, venue=venue, address=address, lat=lat, lon=lon,
                start_date=span[0].isoformat(), end_date=span[1].isoformat(), source_name=publisher,
                source_url=link, automatic_source=source, verified_on=today.isoformat())


def illustar_notice(notice, today):
    url = urlsplit(notice['url'])
    if url.scheme != 'https' or url.netloc != 'illustar.net' or not re.fullmatch(r'/notice/[a-zA-Z0-9]+', url.path):
        return None
    title, text = notice['title'], notice['text']
    if '일러스타' not in title or EXCLUDED.search(title):
        return None
    posted = date.fromisoformat(notice['posted'].replace('.', '-'))
    where = re.search(r'(?m)^\s*[◈◆]?\s*행사\s*(?:위치|장소)\s*[:：]\s*([^\n]+)', text)
    when = re.search(r'(?m)^\s*[◈◆]?\s*행사\s*(?:진행\s*일자|일정|기간|일시)\s*[:：]\s*([^\n]+)', text)
    if not where or not when:
        return None
    location = where[1]
    if re.search(r'영동대로\s*513\b', location) and '코엑스' in location:
        place = '코엑스'
        hall = re.search(r'\b([A-D]\d?홀)\b', location)
        venue = f'코엑스 {hall[1]}' if hall else '코엑스'
    elif '서대문구 연세로 13' in location and '일러스타 스테이지' in location:
        venue = place = '일러스타 스테이지'
    else:
        return None
    match = re.search(r'20\d{2}', title)
    span = explicit_range([when[1]], posted, today, int(match[0]) if match else None)
    if not span:
        return None
    circle = bool(re.search(r'서클\s*판매전', text))
    name = re.sub(r'\s+배치도\s*및\s*안내\s*$', '', title)
    if circle and re.search(r'일러스타\s*쁘띠.*WEFE2026', name):
        name = '일러스타 쁘띠 동인 판매전'
    row = event(name, 'webtoon', '동인 창작물·굿즈 판매전' if circle else '서브컬처 행사',
                place, venue, span, '일러스타 페스', notice['url'], 'illustar', today)
    if re.search(r'무료\s*관람', text):
        row['admission'] = '무료 관람 · 입장은 공식 공지 확인'
    return row


def illustar_payload(read, url):
    response = json.loads(read(url))
    if not isinstance(response, dict) or response.get('errorCode') != 0:
        raise ValueError('일러스타 공개 공지 조회 실패')
    data = response.get('data')
    try:
        if isinstance(data, str):
            packed = base64.b64decode(data, validate=True)
        elif isinstance(data, dict):
            packed = bytes(data[str(index)] for index in range(len(data)))
        elif isinstance(data, list):
            packed = bytes(data)
        else:
            raise ValueError('알 수 없는 응답 형식')
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('일러스타 공개 응답 형식 확인 필요') from error
    inflater = zlib.decompressobj()
    plain = inflater.decompress(packed, 1_000_000)
    if not inflater.eof:
        raise ValueError('일러스타 공개 공지 응답이 비정상입니다.')
    result = json.loads(plain)
    if not isinstance(result, dict):
        raise ValueError('일러스타 공개 공지 자료 형식 확인 필요')
    return result


def illustar_events(read, today):
    query = urlencode(dict(page=1, row_per_page=10, category_code='C0200001', event_id=0, keyword=''))
    notices = illustar_payload(read, f'{ILLUSTAR_NOTICES}?{query}').get('list')
    if not isinstance(notices, list):
        raise ValueError('일러스타 공지 목록 형식 확인 필요')
    rows = []
    skipped = 0
    for summary in notices[:10]:
        title = summary.get('title', '')
        identifier = summary.get('id', '')
        if (not isinstance(identifier, str) or not re.fullmatch(r'[a-zA-Z0-9]+', identifier) or
                not title or re.search(r'모집|접수\s*마감|가이드|규정', title)):
            continue
        try:
            detail = illustar_payload(read, f'{ILLUSTAR_NOTICES}/{identifier}')['info']
            posted = re.match(r'20\d{2}[-.]\d{2}[-.]\d{2}', detail.get('created_at', ''))
            if not posted:
                continue
            notice = dict(title=detail['title'], posted=posted[0], text='\n'.join(from_html(detail['body'])),
                          url=f'{ILLUSTAR}/notice/{identifier}')
            if row := illustar_notice(notice, today):
                rows.append(row)
        except (URLError, ValueError, KeyError, zlib.error):
            skipped += 1
    return rows, len(notices), skipped


def named_popup(title, lines, pattern):
    choices = re.findall(r"[‘'“\"]([^’'”\"]{4,90})[’'”\"]", title)
    return next((name for name in choices if re.search(pattern, name) and any(name in line for line in lines)), None)


def popup_span(name, lines, posted, today):
    relevant = [line for line in lines if name in line and POPUP.search(line)]
    span = explicit_range(relevant, posted, today)
    if span:
        return span
    openings = set()
    closings = set()
    for line in relevant:
        for start in re.findall(rf'({KOREAN_DAY})[^.?!]{{0,130}}?(?:오픈했|개막했|개장했|오픈한|개막한)', line):
            if opening := notice_day(start, posted):
                openings.add(opening)
        for end in re.findall(rf'({KOREAN_DAY})\s*까지', line):
            if closing := notice_day(end, posted):
                closings.add(closing)
    if len(openings) == len(closings) == 1:
        start, end = openings.pop(), closings.pop()
        if plausible(start, end, posted, today):
            return start, end
    return None


def lotte_popups(read, today):
    rss = ElementTree.fromstring(read(LOTTE))
    items = rss.findall('./channel/item')
    if rss.tag != 'rss' or not items:
        raise ValueError('롯데월드 공개 소식 형식 확인 필요')
    rows = []
    for item in items:
        title = unescape(item.findtext('title', ''))
        link = item.findtext('link', '')
        url = urlsplit(link)
        if url.scheme != 'https' or url.netloc != 'lotteworldrecruit.tistory.com' or not url.path.startswith('/entry/'):
            continue
        if (EXCLUDED.search(title) or re.search(r'부산|김해|고양|킨텍스|수원', title)
                or not re.search(r'포켓몬|다마고치|쿠키런', title)
                or not (POPUP.search(title) or '스토어 오픈' in title)):
            continue
        posted = parsedate_to_datetime(item.findtext('pubDate', '')).date()
        lines = from_html(item.findtext('description', ''))
        if '서울스카이' in title:
            place = '서울스카이'
        elif '롯데월드 아쿠아리움' in title:
            place = '롯데월드 아쿠아리움'
        elif '롯데월드 어드벤처' in title and '부산' not in title:
            place = '롯데월드 어드벤처 서울'
        else:
            continue
        name = named_popup(title, lines, r'포켓몬|다마고치|쿠키런')
        if not name or not any(place.replace(' 서울', '') in line and name in line for line in lines):
            continue
        span = popup_span(name, lines, posted, today)
        if span:
            venue = '서울스카이 지하 1층 정문 옆' if place == '서울스카이' and any('지하 1층 정문 옆' in line for line in lines) else place
            rows.append(event(name, 'games', '게임·캐릭터 팝업', place, venue, span, '롯데월드', link, 'lotte-popup', today))
    return rows, len(items)


def webtoon_popups(read, today):
    listings = read(WEBTOON)
    links = {}
    for href, snippet in re.findall(r'''<a\b[^>]*href=["']([^"']*mediaDetail\?seq=\d+)["'][^>]*>(.*?)</a>''', listings, re.S):
        url = urlsplit(urljoin(WEBTOON, unescape(href)))
        if (url.scheme, url.netloc, url.path) == ('https', 'www.webtoonscorp.com', '/ko/mediaDetail') and parse_qs(url.query).get('seq'):
            links[url.geturl()] = snippet
    if not links:
        raise ValueError('네이버웹툰 공개 소식 목록 확인 필요')
    results = []
    for link, snippet in list(links.items())[:20]:
        if not POPUP.search(' '.join(from_html(snippet))):
            continue
        html = read(link)
        article = re.search(r'''<main\b[^>]*class=["']media-detail["'][^>]*>(.*?)</main>''', html, re.S)
        if not article:
            continue
        lines = from_html(article[1])
        posted = re.search(r'^보도자료\s+(20\d{2}\.\d{2}\.\d{2})\b', lines[0]) if lines else None
        headline = re.search(r'''<h2\b[^>]*class=["']headline_title["'][^>]*>(.*?)</h2>''', article[1], re.S)
        if not posted or not headline:
            continue
        title = ' '.join(from_html(headline[1]))
        if not POPUP.search(title) or EXCLUDED.search(title):
            continue
        name = named_popup(title, lines, r'팝업')
        if not name:
            continue
        location = next((line for line in lines if name in line and '스타필드 코엑스몰' in line), None)
        if not location:
            continue
        span = explicit_range([location], date.fromisoformat(posted[1].replace('.', '-')), today)
        if span:
            place = '스타필드 코엑스몰'
            venue = f'{place} 지하 1층' if '지하 1층' in location else place
            results.append(event(name, 'webtoon', '웹툰 굿즈 팝업', place, venue, span, '네이버웹툰', link, 'webtoon-popup', today))
    return results, len(links)
