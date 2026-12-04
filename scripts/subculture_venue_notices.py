"""홍대 애니메이트와 용산 아이파크몰 입점 주최사의 방문 일정을 확인합니다."""

import re
from datetime import date
from urllib.error import URLError
from urllib.parse import quote

from subculture_area_popups import DAEWON, operating_range, still_open, theme_for
from subculture_notices import EXCLUDED, event, from_html


ANIMATE = 'https://www.animate-onlineshop.co.kr/board/'
MOAEKU = 'https://moaeku.co.kr'
MOAEKU_LIST = MOAEKU + '/category/' + quote('팝업&이벤트') + '/193/'
POPUP_WORDS = re.compile(r'팝업|POP[ -]?UP|페어|\bFAIR\b|콜라보\s*카페|그라떼|Gratte', re.I)
HONGDAE = '애니메이트 홍대점'
YONGSAN = '아이파크몰 용산점'
YONGSAN_PROOF = re.compile(r'용산\s*아이파크몰|아이파크몰\s*용산(?:점)?|아이파크몰[^.\n]{0,24}한강대로\s*23길\s*55\b')
GAME_TITLES = re.compile(r'젤다|단간론파|프로젝트\s*세카이|원신|림버스|LIMBUS|림월드|동방\s*Project|아이돌마스터|이환|명일방주|블루\s*아카이브|붕괴\s*[:：]?\s*스타레일|DYNAMIC\s*CHORD|Blackish\s*House', re.I)
INVALID_EVENT = re.compile(r'당첨자\s*발표|온라인\s*(?:한정|전용)|사인회\s*응모|입고\s*(?:안내|소식)|참가자\s*모집')


def plain(html):
    return ' '.join(from_html(html))


def ineligible(title):
    return not POPUP_WORDS.search(title) or EXCLUDED.search(title) or INVALID_EVENT.search(title)


def theme_for_venue(title, text='', fallback=None):
    if GAME_TITLES.search(title):
        return 'games'
    return theme_for(title, text) or fallback


def animate_board_items(html):
    for card in re.findall(r'<div class="event_info_cont">(.*?)<!--\s*//event_info_cont\s*-->', html, re.S):
        post = re.search(r"gd_btn_view\('event',\s*(\d+)", card)
        title = re.search(r'<strong>(.*?)</strong>', card, re.S)
        dates = re.findall(r'\b20\d{2}\.\d{2}\.\d{2}\b', card)
        if not post or not title or len(dates) != 2:
            continue
        try:
            start, end = (date.fromisoformat(value.replace('.', '-')) for value in dates)
        except ValueError:
            continue
        yield post[1], plain(title[1]), start, end, '[페어]' in card


def animate_is_hongdae(html):
    body = re.search(r'<div class="board_view_content"[^>]*>(.*?)<div class="(?:board_view_comment|board_view_btn|board_view_attach|btn_center_box)', html, re.S)
    if not body:
        return False
    lines = from_html(body[1])
    for before, after in zip(lines, lines[1:] + ['']):
        if re.match(r'^[○◯●■◆▪\s]*(?:개최|행사)\s*(?:점포|장소|매장)', before):
            if re.search(r'홍대\s*(?:점|매장)', before + ' ' + after):
                return True
    return False


def animate_popups(read, today):
    results, scanned, failed = [], 0, 0
    seen = set()
    pages = ('period=current', 'period=all&page=1', 'period=all&page=2', 'period=all&page=3')
    for query in pages:
        try:
            items = list(animate_board_items(read(f'{ANIMATE}list.php?bdId=event&{query}')))
        except (URLError, ValueError):
            failed += 1
            continue
        for post, title, start, end, fair in items:
            if post in seen:
                continue
            seen.add(post)
            scanned += 1
            if ineligible(f'{title} 페어' if fair else title) or not still_open(start, end, today):
                continue
            url = f'{ANIMATE}view.php?bdId=event&sno={post}'
            try:
                if not animate_is_hongdae(read(url)):
                    continue
            except (URLError, ValueError):
                failed += 1
                continue
            name = title.replace('POPUPSHOP', '팝업').replace('in animate', '').strip(' 」')
            kind = '팝업스토어' if re.search(r'팝업|POP[ -]?UP', title, re.I) else '매장 굿즈 페어'
            row = event(name, theme_for_venue(title, fallback='animation'), kind, HONGDAE,
                        '애니메이트 홍대점 · AK플라자 5층', (start, end), '애니메이트 코리아', url,
                        'animate-hongdae', today)
            row['source_item'] = post
            results.append(row)
    if not scanned:
        raise ValueError('애니메이트 공식 행사 게시판 형식 확인 필요')
    return results, scanned, failed


def yongsan_event(url, title, body, publisher, source, today, fallback=None):
    if ineligible(title):
        return None
    lines = from_html(body)
    location = next((line for line in lines if YONGSAN_PROOF.search(line) and not re.search(r'고척점|신촌점', line)), '')
    if not location:
        return None
    spans = set()
    for before, after in zip(lines, lines[1:] + ['']):
        if not re.match(r'^[^\w]*(?:(?:팝업|행사|운영|개최)\s*)?(?:기간|일시|일정)\b', before):
            continue
        if '예약' in before or '응모' in before or '판매' in before:
            continue
        date_text = re.sub(r'(?<=\d)\.(?=\s*(?:[()~–—-]|$))', '', f'{before} {after}')
        span = operating_range(date_text, today)
        if span and still_open(*span, today):
            spans.add(span)
    theme = theme_for_venue(title, ' '.join(lines[:15]), fallback=fallback)
    if len(spans) != 1 or not theme:
        return None
    floor = re.search(r'(?<!\d)([2-9])\s*(?:층|F)(?![a-z])', location, re.I)
    room = next((name for name, rule in [('도파민스테이션', r'도파민\s*스테이션'), ('대원뮤지엄', r'대원\s*뮤지엄'),
                                         ('모애쿠', r'모애쿠|MOAE:KU'), ('팝콘D스퀘어', r'팝콘\s*D\s*스퀘어')]
                 if re.search(rule, location, re.I)), '')
    venue = ' '.join(part for part in (YONGSAN, f'{floor[1]}층' if floor else '', room) if part)
    kind = '콜라보 카페·팝업' if re.search(r'콜라보\s*카페', title) else '팝업스토어'
    return event(title, theme, kind, YONGSAN, venue, spans.pop(), publisher, url, source, today)


def daewon_yongsan_popups(read, today):
    listing = read(f'{DAEWON}/ip/news/15')
    links = dict((path, plain(title)) for path, title in re.findall(r'<a href="(/ip/news/view/\d+)">([^<>]+)</a>', listing))
    if not links:
        raise ValueError('팝콘D스퀘어 공식 소식 목록 형식 확인 필요')
    results, failed = [], 0
    for path, title in list(links.items())[:30]:
        if ineligible(title):
            continue
        url = DAEWON + path
        try:
            detail = read(url)
            article = re.search(r'<div class="textarea-body\b[^\"]*"[^>]*>(.*?)</div>\s*(?:</div>|<a\b)', detail, re.S)
            if article and (entry := yongsan_event(url, title, article[1], '대원미디어 팝콘D플레이', 'daewon-yongsan', today, 'animation')):
                results.append(entry)
        except (URLError, ValueError):
            failed += 1
    return results, len(links), failed


def moaeku_popups(read, today):
    listing = read(MOAEKU_LIST)
    links = dict((path, plain(text)) for path, text in re.findall(r'<a\b[^>]+href="(/product/detail\.html\?product_no=\d+)"[^>]*>(.*?)</a>', listing, re.S)
                 if '용산' in plain(text))
    if not links and '팝업&amp;이벤트' not in listing and '팝업&이벤트' not in listing:
        raise ValueError('모애쿠 공식 행사 목록 형식 확인 필요')
    results, failed = [], 0
    for path, title in list(links.items())[:18]:
        if ineligible(title):
            continue
        url = MOAEKU + path
        try:
            detail = read(url)
            article = re.search(r'<div[^>]*id="prdDetail"[^>]*>(.*?)<div[^>]*class="[^\"]*xans-product-additional', detail, re.S)
            if not article:
                article = re.search(r'<div[^>]*id="prdDetail"[^>]*>(.*?)상품결제정보', detail, re.S)
            if article and (entry := yongsan_event(url, title, article[1], '모애쿠', 'moaeku-yongsan', today, 'webtoon')):
                results.append(entry)
        except (URLError, ValueError):
            failed += 1
    return results, len(links), failed
