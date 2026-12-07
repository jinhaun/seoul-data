"""공개된 수집 자료로 생활인구와 방문자 화면 자료를 만듭니다."""

import calendar
import csv
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
KINDS = ("domestic", "foreign")
LABELS = {"내국인": "domestic", "외국인": "foreign"}
REGIONS = {
    "11": "서울 전체", "11110": "종로구", "11140": "중구", "11170": "용산구",
    "11200": "성동구", "11215": "광진구", "11230": "동대문구", "11260": "중랑구",
    "11290": "성북구", "11305": "강북구", "11320": "도봉구", "11350": "노원구",
    "11380": "은평구", "11410": "서대문구", "11440": "마포구", "11470": "양천구",
    "11500": "강서구", "11530": "구로구", "11545": "금천구", "11560": "영등포구",
    "11590": "동작구", "11620": "관악구", "11650": "서초구", "11680": "강남구",
    "11710": "송파구", "11740": "강동구",
}


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def get_population(folder):
    population = {}
    for path in sorted(folder.glob("*.csv")):
        rows = {}
        for row in read_rows(path):
            hour = int(row["시간"])
            total = float(row["생활인구 공개값 합계"])
            count, hidden = int(row["자료 행 수"]), int(row["비공개 행 수"])
            if row["기준일"] != path.stem or hour not in range(24) or hour in rows:
                raise ValueError(f"생활인구 날짜 또는 시간 불일치: {path.name}")
            if not math.isfinite(total) or total < 0 or not 0 <= hidden <= count:
                raise ValueError(f"생활인구 값 오류: {path.name}")
            rows[hour] = [total, count, hidden]
        if rows:
            population[path.stem] = [rows.get(hour) for hour in range(24)]
    return population


def get_visitor_days(base):
    days = defaultdict(dict)
    sources = sorted((base / "visitor-months").glob("*.csv"))
    for kind in KINDS:
        sources.extend(sorted((base / "visitors" / kind).glob("*.csv")))
    for path in sources:
        groups = defaultdict(dict)
        for row in read_rows(path):
            day = date.fromisoformat(row["기준일"]).isoformat()
            if not day.startswith(path.stem):
                raise ValueError(f"방문자 날짜 불일치: {path.name}")
            kind = LABELS.get(row.get("내외국인 구분"), row.get("구분"))
            code = row["행정구역코드"]
            if kind not in KINDS or code not in REGIONS:
                continue
            value = float(row["추정 방문자 수"])
            group = groups[(day, kind)]
            if not math.isfinite(value) or value < 0 or code in group:
                raise ValueError(f"방문자 값 오류 또는 중복: {path.name}")
            group[code] = value
        # 같은 날은 26개 지역이 모두 있는 최근 일별 파일을 우선합니다.
        for (day, kind), group in groups.items():
            if group.keys() == REGIONS.keys():
                days[day][kind] = group
    return days


def visitor_months(days):
    months = defaultdict(lambda: {kind: [] for kind in KINDS})
    for day, kinds in sorted(days.items()):
        for kind, group in kinds.items():
            months[day[:7]][kind].append(group)
    result = []
    for month, kinds in sorted(months.items()):
        year, number = map(int, month.split("-"))
        expected = calendar.monthrange(year, number)[1]
        daily = [kinds[kind] for kind in KINDS]
        averages = [
            [round(math.fsum(group[code] for group in rows) / len(rows), 2) for code in REGIONS]
            if rows else None
            for rows in daily
        ]
        result.append([month, expected, [len(rows) for rows in daily], averages])
    return result


def build(root):
    base = root / "data" / "morning-population"
    return {
        "regions": list(REGIONS.values()),
        "population": get_population(base / "grid"),
        "months": visitor_months(get_visitor_days(base)),
    }


if __name__ == "__main__":
    output = ROOT / "site" / "population-view.json"
    payload = json.dumps(build(ROOT), ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    if not output.exists() or output.read_text(encoding="utf-8") != payload:
        output.write_text(payload, encoding="utf-8", newline="\n")
