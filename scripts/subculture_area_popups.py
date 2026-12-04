"""더현대 서울과 성수의 공식 팝업 일정 및 실제 입장 기간을 읽습니다."""

import json
import re
from datetime import date, timedelta
from html import unescape
from urllib.error import URLError

from subculture_notices import DATE_RANGE, EXCLUDED, POPUP, event, from_html, notice_day


HYUNDAI = 'https://thehyundaiseoul.ehyundai.com'
DAEWON = 'https://www.popcondplay.com'
THEME_FORMAT = {'animation': '애니·캐릭터 팝업', 'games': '게임·캐릭터 팝업', 'webtoon': '웹툰·만화 팝업'}
THEME_PATTERNS = (
    ('webtoon', r'웹툰|동인|원작\s*만화|카카오페이지|리디북스|슬램덩크|화산귀환|향기로운 꽃은 늠름하게 핀다'),
    ('games', r'(?:카드|보드)\s*게임|게임\s*(?:팝업|체험|캐릭터|굿즈)|\bTCG\b|닌텐도|포켓몬|다마고치|쿠키런|로블록스|라이엇|블리자드|넥슨|닌텐도|용과 같이'),
    ('animation', r'애니메이션|애니메이트|치이카와|chiikawa|무민|\bmoomin\b|디즈니|산리오|지브리|짱구|주술회전|하이큐|에일리언 스테이지'),
)
DATE_DIGITS = re.compile(r'(?<![\d.])(?:(20\d{2})[./-]\s*)?(\d{1,2})[./-]\s*(\d{1,2})(?![\d.])')
HYUNDAI_LOCATION = re.compile(r'^더현대\s*서울\s*(?!외|등|및)(?:((?:지하\s*)?\d{1,2}\s*층|B?\d{1,2}\s*F)(.*))?$', re.I)
SEONGSU_LOCATION = re.compile(r'^팝콘\s*D\s*스퀘어\s*성수(?:점)?(?:\s+(\d{1,2}\s*층))?$', re.I)


def theme_for(title, text=''):
    for value in (title, text):
        for theme, rule in THEME_PATTERNS:
            if re.search(rule, value, re.I):
                return theme
    return None


def still_open(start, end, today):
    horizon = timedelta(days=120)
    return today <= end and today - horizon <= start <= today + horizon and start <= end <= start + horizon


def operating_range(text, today):
    def korean(match):
        year, month, day = match.groups()
        return f'{year + "년 " if year else ""}{month}월 {day}일'

    normalized = DATE_DIGITS.sub(korean, text)
    spans = set()
    for match in DATE_RANGE.finditer(normalized):
        if not re.search(r'20\d{2}\s*년', match['start']):
            continue
        start = notice_day(match['start'], today)
        if start:
            end = notice_day(match['end'], today, start.month, start.year)
            if end and start <= end <= start + timedelta(days=120):
                spans.add((start, end))
    return spans.pop() if len(spans) == 1 else None


def hyundai_diary_items(html, diary):
    # 첫 화면에 보이는 공지와 탭을 넘겨 보이는 공지가 같은 페이지의 공개 자료에 있습니다.
    payloads = []
    for script in re.findall(r'<script>self\.__next_f\.push\((.*?)\)</script>', html, re.S):
        data = json.loads(script)
        if isinstance(data, list) and len(data) == 2 and isinstance(data[1], str):
            payloads.append(data[1])
    payload = ''.join(payloads)
    for match in re.finditer(r'"diaryTitle"\s*:\s*"(?:[^"\\]|\\.)*"\s*,\s*"items"\s*:\s*', payload):
        items, _ = json.JSONDecoder().raw_decode(payload, match.end())
        if isinstance(items, list) and items and all(isinstance(item, dict) and item.get('diary_id') == diary for item in items):
            return items
    raise ValueError('더현대 서울 팝업 일정 형식 확인 필요')


def hyundai_popups(read, today):
    listing = read(f'{HYUNDAI}/')
    links = list(dict.fromkeys(re.findall(r'href="(/issue-diary/[a-f0-9-]{36})"', listing)))
    if not links:
        raise ValueError('더현대 서울 공식 행사 목록 확인 필요')
    results, scanned, failed = [], 0, 0
    for path in links[:12]:
        url = HYUNDAI + path
        try:
            items = hyundai_diary_items(read(url), path.rsplit('/', 1)[1])
        except (URLError, ValueError):
            failed += 1
            continue
        scanned += len(items)
        for item in items:
            title, place, identifier = (str(item.get(key) or '').strip() for key in ('title', 'place', 'id'))
            if not item.get('is_visible') or not title or not re.fullmatch(r'[a-f0-9-]{36}', identifier):
                continue
            if EXCLUDED.search(title) or not re.match(r'^(?:지하\s*)?\d{1,2}\s*층|^B?\d{1,2}\s*F\b', place, re.I):
                continue
            text = ' '.join(block.get('text', '') for block in item.get('blocks', []) if isinstance(block, dict) and isinstance(block.get('text'), str))
            if not (POPUP.search(f'{title} {text}') or re.search(r'POP[ -]UP', f'{title} {place}', re.I)):
                continue
            theme = theme_for(title, text)
            if not theme:
                continue
            try:
                start, end = (date.fromisoformat(item[key]) for key in ('period_start', 'period_end'))
            except (KeyError, TypeError, ValueError):
                continue
            if not still_open(start, end, today):
                continue
            name = '무민 팝업스토어' if title.casefold() == 'moomin' else ' '.join(title.split())
            row = event(name, theme, THEME_FORMAT[theme], '더현대 서울', f'더현대 서울 {place}', (start, end),
                        '더현대 서울', url, 'hyundai-popup', today)
            row['source_item'] = identifier
            results.append(row)
    if failed == min(len(links), 12):
        raise ValueError('더현대 서울 공식 상세 일정 조회 실패')
    return results, scanned, failed


def booking_fields(html):
    pairs = re.findall(r'<dt\b[^>]*>(.*?)</dt>\s*<dd\b[^>]*>(.*?)</dd>', html, re.S)
    return {' '.join(from_html(key)): ' '.join(from_html(value)) for key, value in pairs}


def daewon_place(location, lines):
    if place := HYUNDAI_LOCATION.fullmatch(location):
        if not place[1]:
            return '더현대 서울', '더현대 서울'
        floor = re.sub(r'^(B?)(\d{1,2})\s*F$', lambda m: f'{"지하 " if m[1] else ""}{m[2]}층', place[1], flags=re.I)
        return '더현대 서울', f'더현대 서울 {floor}{place[2]}'
    if re.fullmatch(r'(?:용산\s*아이파크몰|아이파크몰\s*용산(?:점)?)(?:[ ·,]+.{1,55})?', location) and '고척' not in location:
        return '아이파크몰 용산점', location
    if SEONGSU_LOCATION.fullmatch(location):
        for line in lines:
            match = re.search(r'(팝콘\s*D\s*스퀘어\s*성수(?:점)?(?:\s+\d{1,2}\s*층)?)\s+서울(?:특별시)?\s+성동구\s+연무장길\s+37-29(?![\d-])', line, re.I)
            if match:
                return '팝콘D스퀘어 성수', match[1]
        return '팝콘D스퀘어 성수', location
    return None, None


def daewon_full_clinic_span(read, today, booking_span):
    news = read(f'{DAEWON}/ip/news/7')
    links = dict.fromkeys(path for path, headline in re.findall(r'<a href="(/ip/news/view/\d+)">([^<>]+)</a>', news)
                          if re.search(r'치이카와\s*클리닉|chiikawa\s+clinic', headline, re.I) and '운영 안내' in headline)
    for path in list(links)[:4]:
        article = read(DAEWON + path)
        headline = re.search(r'<meta property="og:title" content="([^"]+)"', article)
        if not headline or not re.search(r'치이카와\s*클리닉|chiikawa\s+clinic', headline[1], re.I) or EXCLUDED.search(headline[1]):
            continue
        spans = set()
        paragraphs = re.findall(r'<p\b[^>]*>[^<>]*사전\s*예약\s*입장\s*[:：][^<>]*</p>', article)
        for line in from_html(' '.join(paragraphs)):
            if span := operating_range(line, today):
                spans.add(span)
        ordered = sorted(spans)
        if len(ordered) > 1 and booking_span in ordered and all(
                previous[1] + timedelta(days=1) == current[0] for previous, current in zip(ordered, ordered[1:])):
            return ordered[0][0], ordered[-1][1]
    return None


def daewon_popups(read, today):
    listing = read(f'{DAEWON}/reserve')
    links = list(dict.fromkeys(re.findall(r'href="(/reserve/view/\d+)"', listing)))
    if not links:
        raise ValueError('대원미디어 공식 행사 목록 확인 필요')
    results, failed = [], 0
    for path in links[:20]:
        url = DAEWON + path
        try:
            html = read(url)
            title_meta = re.search(r'<meta property="og:title" content="([^"]+)"', html)
            if not title_meta:
                continue
            title = re.sub(r'^\s*\[[^\]]+\]\s*', '', unescape(title_meta[1])).strip()
            if EXCLUDED.search(title) or not (POPUP.search(title) or re.search(r'POP[ -]UP', title, re.I)):
                continue
            fields = booking_fields(html)
            editor = re.search(r'<div class="editor_content"[^>]*>(.*?)</div>', html, re.S)
            lines = from_html(editor[1]) if editor else []
            place, venue = daewon_place(fields.get('장소', ''), lines)
            theme = theme_for(title, ' '.join(lines[:8]))
            if not place or not theme:
                continue
            actual = next((following for label, following in zip(lines, lines[1:])
                           if re.fullmatch(r'■?\s*(?:팝업\s*)?운영\s*기간', label)), '')
            advertised = fields.get('기간', '')
            admission = ''
            if actual:
                span = operating_range(actual, today)
            elif re.search(r'치이카와\s*클리닉', title) and '예약 입장' in advertised:
                booking_span = operating_range(advertised, today)
                if not booking_span:
                    continue
                span = daewon_full_clinic_span(read, today, booking_span)
                admission = '사전 예약 필요 · 회차별 입장 일정은 공식 공지 확인'
            elif '예약' not in advertised:
                span = operating_range(advertised, today)
            else:
                continue
            if not span or not still_open(*span, today):
                continue
            if re.fullmatch(r'TCG POP-UP STORE', title, re.I):
                title = '성수 TCG 카드게임 팝업'
                if any('오후 1시 이후에는 별도 예약 없이' in line for line in lines):
                    admission = '오후 1시 전 사전 예약 · 이후 현장 입장'
            row = event(title, theme, THEME_FORMAT[theme], place, venue, span, '대원미디어 팝콘D플레이', url,
                        'daewon-popup', today)
            if admission:
                row['admission'] = admission
            results.append(row)
        except (URLError, ValueError):
            failed += 1
    return results, min(len(links), 20), failed
