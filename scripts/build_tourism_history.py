"""서울의 일별 관광 방문자 자료를 월별 파일로 정리합니다."""

import calendar
import csv
import html
import json
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import collect_morning_population as population

ROOT = Path(__file__).resolve().parents[1]
START = date(2020, 1, 1)
LABELS = {"domestic": "내국인", "foreign": "외국인"}
DIRECTORY = Path("data/morning-population/visitor-months")
INDEX_MARKER = '<p id="morning-population-status"'
PAGE_LINK = '<p><a href="site/tourism-history.html">관광 방문자 수 월별 내려받기</a></p>'


def month_windows(latest):
    first = START
    while first <= latest:
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        yield first, min(last, latest)
        first = last + timedelta(days=1)


def first_request(key, first, last):
    for retry in range(3):
        try:
            return population.complete_tour_window(key, first, last, page_size=10_000)
        except population.TourismAccessError:
            raise
        except population.CollectionError:
            if retry == 2:
                if (last - first).days <= 3:
                    raise
                middle = first + (last - first) // 2
                resolved = first_request(key, first, middle)
                return resolved | first_request(key, middle + timedelta(days=1), last)
            time.sleep(3 * (retry + 1))


def collect_month(key, first, last):
    period = first.strftime("%Y-%m")
    path = ROOT / DIRECTORY / f"{period}.csv"
    result = first_request(key, first, last)
    if not result:
        print(f"{period} · 완전한 서울 자료 없음", flush=True)
        return period, False

    # 앞선 실행에서 받은 날을 유지하고, 이번에 확인한 날짜별 구분만 갱신합니다.
    rows = {}
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as existing:
            source = csv.reader(existing)
            next(source, None)
            for row in source:
                day, code, _, label, _ = row
                rows[day, label, code] = row
    for group in result.values():
        for day, code, name, kind, count in group:
            label = LABELS[kind]
            rows[day, label, code] = (day, code, name, label, count)
    population.write_csv(path, ("기준일", "행정구역코드", "지역", "내외국인 구분", "추정 방문자 수"),
                         [rows[k] for k in sorted(rows)])
    print(f"{period} · {len(rows):,}행, {len(result)}일·구분 확인", flush=True)
    return period, True


def month_metadata(path):
    dates = defaultdict(set)
    with path.open(encoding="utf-8-sig", newline="") as monthly:
        rows = list(csv.DictReader(monthly))
    for row in rows:
        dates[row["내외국인 구분"]].add(row["기준일"])
    times = set().union(*dates.values())
    return {
        "month": path.stem,
        "first": min(times),
        "last": max(times),
        "domestic_days": len(dates["내국인"]),
        "foreign_days": len(dates["외국인"]),
        "rows": len(rows),
        "csv": path.relative_to(ROOT).as_posix(),
    }


def history_page(months):
    grouped = defaultdict(list)
    for info in sorted(months, key=lambda it: it["month"], reverse=True):
        year = info["month"][:4]
        grouped[year].append(
            f'<tr><th scope="row">{html.escape(info["month"])}</th>'
            f'<td>{info["domestic_days"]}일</td><td>{info["foreign_days"]}일</td>'
            f'<td><a href="../{html.escape(info["csv"], quote=True)}" download '
            f'aria-label="{html.escape(info["month"])} 방문자 수 내려받기">내려받기</a></td></tr>'
        )
    links = " ".join(f'<a href="#year-{year}">{year}년</a>' for year in grouped)
    sections = []
    for year, rows in grouped.items():
        sections.append(
            f'<section id="year-{year}" aria-labelledby="heading-{year}"><h2 id="heading-{year}">{year}년</h2>'
            '<table><thead><tr><th scope="col">기준 월</th><th scope="col">내국인 자료</th>'
            '<th scope="col">외국인 자료</th><th scope="col">엑셀로 열리는 파일</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></section>'
        )
    first = min(info["first"] for info in months)
    latest = max(info["last"] for info in months)
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>서울 관광 방문자 수 월별 자료</title>
<style>
body{{margin:0;background:#f6f8f7;color:#182c27;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:760px;margin:0 auto;padding:30px 16px}} a{{color:#106858}} nav{{display:flex;flex-wrap:wrap;gap:8px 16px}}
table{{border-collapse:collapse;width:100%;text-align:left;background:white}}
td,th{{padding:10px 8px;border-bottom:1px solid #dce8e3}} thead{{background:#e6f0ec}} h2{{margin-top:30px}}
</style></head><body><main>
<a href="../#morning-population">서울 데이터 정리사이트로</a>
<h1>서울 관광 방문자 수 월별 자료</h1>
<p>{first}부터 {latest}까지 확인한 자료입니다. 월별 파일에는 서울시 전체와 25개 자치구의 일별 내국인·외국인 방문자 추정치가 들어 있습니다.</p>
<p>서울시 전체와 자치구별 수치는 각각 집계되며, 며칠에 걸쳐 방문한 사람은 날짜마다 집계됩니다.</p>
<nav aria-label="연도 선택">{links}</nav>
{"".join(sections)}
<p>출처 · <a href="{population.TOUR_SOURCE}">한국관광공사 지역별 방문자 수</a></p>
</main></body></html>
"""


def update_site(failures):
    months = [month_metadata(path) for path in sorted((ROOT / DIRECTORY).glob("????-??.csv"))]
    if not months:
        raise ValueError("공개할 월별 자료가 없습니다.")
    index = ROOT / "index.html"
    content = index.read_text(encoding="utf-8")
    if INDEX_MARKER not in content:
        raise ValueError("아침 수집 표를 찾지 못했습니다.")
    index_html = ROOT / "site" / "tourism-history.html"
    manifest = ROOT / "site" / "tourism-history.json"
    population.write_changed(index_html, history_page(months).encode())
    population.write_changed(manifest, (json.dumps({"months": months, "failed": failures},
                                                   ensure_ascii=False, indent=2) + "\n").encode())
    if PAGE_LINK not in content:
        changed = content.replace(INDEX_MARKER, PAGE_LINK + "\n          " + INDEX_MARKER, 1)
        population.write_changed(index, changed.encode())
    print(f"{len(months)}개월 · {sum(item['rows'] for item in months):,}행", flush=True)


def main():
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        raise population.TourismAccessError("공공데이터포털 자동 조회 인증이 필요합니다.")
    current = json.loads((ROOT / "site" / "morning-population.json").read_text(encoding="utf-8"))
    latest = max(date.fromisoformat(current[k]["date"]) for k in LABELS if current[k].get("date"))
    failures = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(collect_month, key, first, last): first.strftime("%Y-%m")
                for first, last in month_windows(latest)}
        for job, month in jobs.items():
            try:
                job.result()
            except population.CollectionError as error:
                failures.append(month)
                print(f"{month} · {error}", flush=True)
    update_site(failures)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(int(main()))
