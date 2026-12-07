"""서울 생활인구와 서울 지역별 방문자 자료를 수집합니다."""

import argparse
import csv
import io
import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

GRID_SOURCE = "https://data.seoul.go.kr/dataList/OA-22784/S/1/datasetView.do"
GRID_DOWNLOAD = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false"
TOUR_SOURCE = "https://www.data.go.kr/data/15101972/openapi.do"
TOUR_ENDPOINT = "https://apis.data.go.kr/B551011/DataLabService/"
TOUR_TYPES = {"2": "domestic", "3": "foreign"}
TOUR_RECOVERY_START = date(2026, 11, 7)
TOUR_RECOVERY_END = date(2026, 12, 6)
AUTH_CODES = {"20", "21", "30", "31", "32"}
GRID_SIZE_LIMIT = 32_000_000
CSV_FIELDS = ("기준일", "행정구역코드", "지역", "구분", "추정 방문자 수")


class CollectionError(Exception):
    """화면과 실행 기록에 표시할 수 있는 설명입니다."""


class TourismAccessError(CollectionError):
    """관광공사 자료의 접근 권한이 없습니다."""


def download(url, *, form=None, limit=16_000_000, referer=None):
    headers = {"User-Agent": "SeoulData/1.0"}
    if referer:
        headers["Referer"] = referer
    request = Request(url, data=urlencode(form).encode() if form else None, headers=headers)
    try:
        with urlopen(request, timeout=25) as response:
            payload = response.read(limit + 1)
    except HTTPError as error:
        if error.code in {401, 403} and url.startswith(TOUR_ENDPOINT):
            raise TourismAccessError("관광공사 자료의 이용 승인을 확인해 주세요.") from None
        raise CollectionError(f"제공처가 요청에 응답하지 않았습니다. 상태 {error.code}") from None
    except (OSError, HTTPException) as error:
        cause = getattr(error, "reason", error)
        if isinstance(cause, TimeoutError):
            raise CollectionError("제공처 응답 시간이 초과됐습니다.") from None
        raise CollectionError("제공처에 연결할 수 없었습니다.") from None
    if len(payload) > limit:
        raise CollectionError("받은 파일의 용량이 예상 범위를 벗어났습니다.")
    return payload


def parse_grid(payload, expected):
    totals = defaultdict(Decimal)
    row_count = defaultdict(int)
    masked = defaultdict(int)
    unique = set()
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            member, = [item for item in archive.infolist() if item.filename.lower().endswith(".csv")]
            if member.file_size > 100_000_000:
                raise CollectionError("생활인구 압축 파일의 용량이 예상 범위를 벗어났습니다.")
            content = archive.read(member)
        try:
            decoded = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = content.decode("cp949")
        rows = csv.DictReader(io.StringIO(decoded))
        for row in rows:
            if row["일자"] != expected.strftime("%Y%m%d"):
                raise CollectionError("생활인구 파일의 기준일이 요청한 날짜와 다릅니다.")
            hour = int(row["시간"])
            key = (hour, row["행정동코드"], row["250M격자"])
            if key in unique:
                raise CollectionError("생활인구에 중복 격자 자료가 있습니다.")
            unique.add(key)
            row_count[hour] += 1
            value = row["생활인구합계"].strip()
            if value in {"", "*"}:
                masked[hour] += 1
            else:
                estimate = Decimal(value)
                if not estimate.is_finite() or estimate < 0:
                    raise CollectionError("생활인구에 올바르지 않은 인구 값이 있습니다.")
                totals[hour] += estimate
    except (BadZipFile, ValueError, KeyError, InvalidOperation, UnicodeError):
        raise CollectionError("생활인구 파일을 읽을 수 없었습니다.") from None
    if set(totals) != set(range(24)) or min(row_count.values(), default=0) < 1000:
        raise CollectionError("생활인구의 24시간 자료가 모두 들어오지 않았습니다.")
    return [
        (expected.isoformat(), hour, round(totals[hour], 2), row_count[hour], masked[hour])
        for hour in range(24)
    ]


def collect_grid(day):
    return download(
        GRID_DOWNLOAD,
        form={"infId": "OA-22784", "infSeq": "1", "seqNo": "", "seq": day.strftime("%y%m%d")},
        limit=GRID_SIZE_LIMIT,
        referer=GRID_SOURCE,
    )


def tour_page(endpoint, key, first, last, page, page_size=1000):
    query = urlencode({
        "serviceKey": key, "MobileOS": "ETC", "MobileApp": "SeoulData", "_type": "json",
        "startYmd": first.strftime("%Y%m%d"), "endYmd": last.strftime("%Y%m%d"),
        "numOfRows": page_size, "pageNo": page,
    })
    payload = download(TOUR_ENDPOINT + endpoint + "?" + query)
    try:
        outer = json.loads(payload)
        response = outer.get("response", outer)
        header = response.get("header", response)
        code = str(header.get("resultCode", "")).lstrip("0")
        if code in AUTH_CODES:
            raise TourismAccessError("관광공사 자료의 이용 승인을 확인해 주세요.")
        if code == "3":
            return [], 0
        if code or not ("resultCode" in header and "body" in response):
            raise ValueError("service error")
        body = response["body"]
        items = body.get("items") or {}
        rows = items.get("item") or []
        if isinstance(rows, dict):
            rows = [rows]
        return rows, int(body["totalCount"])
    except (ValueError, TypeError, AttributeError, KeyError):
        # 공공데이터포털은 JSON을 요청해도 인증 오류를 XML로 보낼 수 있습니다.
        if any(f"<returnReasonCode>{code}</returnReasonCode>".encode() in payload for code in AUTH_CODES):
            raise TourismAccessError("관광공사 자료의 이용 승인을 확인해 주세요.") from None
        raise CollectionError("관광공사에서 방문자 자료를 받지 못했습니다.") from None


def tour_rows(endpoint, key, first, last, page_size=1000):
    page = 1
    received = 0
    while True:
        rows, total = tour_page(endpoint, key, first, last, page, page_size)
        received += len(rows)
        yield from rows
        if received >= total:
            return
        if not rows or page >= 50:
            raise CollectionError("관광공사 방문자 자료의 일부 페이지가 비었습니다.")
        page += 1


def parse_tour(rows, metro, first, last):
    for row in rows:
        code = str(row.get("areaCode" if metro else "signguCode", ""))
        if (metro and code != "11") or (not metro and (len(code) != 5 or not code.startswith("11"))):
            continue
        kind = TOUR_TYPES.get(str(row.get("touDivCd", "")).lstrip("0"))
        if not kind:
            continue
        try:
            day = datetime.strptime(str(row["baseYmd"]), "%Y%m%d").date()
            count = Decimal(str(row["touNum"]))
            name = str(row["areaNm" if metro else "signguNm"]).strip()
        except (ValueError, InvalidOperation, KeyError):
            continue
        if first <= day <= last and count.is_finite() and count >= 0 and name:
            yield (day.isoformat(), code, name, kind, count)


def tour_ranges(today, destination):
    """최근 공개 가능일을 먼저 확인한 뒤 빠진 날짜를 짧게 나눠 조회합니다."""
    first_month = today.replace(day=1)
    month_ends = []
    for _ in range(3):
        month_end = first_month - timedelta(days=1)
        month_ends.append(month_end)
        first_month = month_end.replace(day=1)

    priority = list(dict.fromkeys([today - timedelta(days=4), *month_ends]))
    for day in priority:
        yield day, day

    earliest = today - timedelta(days=76)
    overdue = []
    day = TOUR_RECOVERY_START
    while day < earliest and day <= TOUR_RECOVERY_END:
        if any(not (destination / kind / f"{day}.csv").is_file() for kind in TOUR_TYPES.values()):
            overdue.append(day)
        day += timedelta(days=1)
    if overdue:
        # 조회 기간을 벗어난 빈 날짜도 매일 조금씩 순서대로 확인합니다.
        start = today.toordinal() * 3 % len(overdue)
        for offset in range(min(3, len(overdue))):
            day = overdue[(start + offset) % len(overdue)]
            if day not in priority:
                yield day, day

    day = today - timedelta(days=1)
    while day >= earliest:
        if day in priority:
            day -= timedelta(days=1)
            continue
        last = day
        while day > earliest and last - day < timedelta(days=2) and day - timedelta(days=1) not in priority:
            day -= timedelta(days=1)
        yield day, last
        day -= timedelta(days=1)


def complete_tour_window(key, first, last, page_size=1000, report=False):
    groups = defaultdict(dict)
    conflicts = set()
    for endpoint, metro in (("metcoRegnVisitrDDList", True), ("locgoRegnVisitrDDList", False)):
        try:
            for row in parse_tour(tour_rows(endpoint, key, first, last, page_size), metro, first, last):
                day, code, _, kind, _ = row
                group = groups[day, kind]
                if code in group and group[code] != row:
                    conflicts.add((day, kind))
                group[code] = row
        except TourismAccessError:
            raise
        except CollectionError as error:
            region = "서울시" if metro else "자치구"
            raise CollectionError(f"{region} · {error}") from None
    if report:
        for kind, label in (("domestic", "내국인"), ("foreign", "외국인")):
            group = groups.get((first.isoformat(), kind), {})
            city = int("11" in group)
            print(f"관광공사 확인 {first} {label} · 서울시 {city}/1, 자치구 {len(group) - city}/25", flush=True)
    return {
        (day, kind): [group[code] for code in sorted(group)]
        for (day, kind), group in groups.items()
        if len(group) == 26 and "11" in group and (day, kind) not in conflicts
    }


def recheck_tour_dates(today, destination):
    latest = [files_latest(destination / kind) for kind in TOUR_TYPES.values()]
    known = [date.fromisoformat(path.stem) for path in latest if path]
    first = today - timedelta(days=30)
    if len(known) == len(TOUR_TYPES):
        first = max(today - timedelta(days=76), min(known) + timedelta(days=1))
    for offset in range((today - first).days):
        day = first + timedelta(days=offset)
        yield day, day


def collect_tour(key, today, destination, recheck=False):
    if not key:
        raise TourismAccessError("공공데이터포털 자동 조회 인증이 필요합니다.")
    failures = []
    complete_count = 0
    if recheck:
        latest = [files_latest(destination / kind) for kind in TOUR_TYPES.values()]
        if all(latest):
            control = date.fromisoformat(min(latest, key=lambda path: path.stem).stem)
            try:
                complete_tour_window(key, control, control, report=True)
            except TourismAccessError:
                raise
            except CollectionError as error:
                print(f"관광공사 기존 날짜 확인 {control} · {error}", flush=True)
    windows = recheck_tour_dates(today, destination) if recheck else tour_ranges(today, destination)
    for first, last in windows:
        try:
            try:
                counts = complete_tour_window(key, first, last, report=recheck)
            except TourismAccessError:
                raise
            except CollectionError:
                if not recheck:
                    raise
                counts = complete_tour_window(key, first, last, report=True)
        except TourismAccessError:
            raise
        except CollectionError as error:
            failures.append(str(error))
            print(f"관광공사 {first}~{last} · {error}", flush=True)
            if not recheck and len(failures) >= 3 and not complete_count:
                raise CollectionError(f"관광공사 조회가 거듭 실패했습니다. {failures[-1]}") from None
            if not recheck and len(failures) >= 6:
                break
            continue
        for (day, kind), rows in sorted(counts.items()):
            path = destination / kind / f"{day}.csv"
            if not recheck or not path.is_file():
                write_csv(path, CSV_FIELDS, rows)
                complete_count += 1
        print(f"관광공사 {first}~{last} · 완전한 자료 {len(counts)}건", flush=True)
    if not complete_count and not recheck:
        raise CollectionError("서울시와 25개 자치구가 모두 있는 방문자 자료가 아직 없습니다.")
    return complete_count, len(failures)


def write_changed(path, contents):
    if path.is_file() and path.read_bytes() == contents:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(contents)
    temporary.replace(path)


def write_csv(path, fields, rows):
    output = io.StringIO(newline="")
    csv.writer(output).writerows([fields, *rows])
    write_changed(path, output.getvalue().encode("utf-8-sig"))


def files_latest(folder):
    return max(folder.glob("????-??-??.csv"), default=None)


def site_entry(root, folder, error, source):
    path = files_latest(folder)
    entry = {"error": error, "source": source}
    if path:
        entry.update(date=path.stem, csv=path.relative_to(root).as_posix())
    return entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--grid-file", type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--grid-only", action="store_true")
    parser.add_argument("--recheck-visitors", action="store_true")
    args = parser.parse_args()
    if args.grid_only and args.recheck_visitors:
        parser.error("생활인구만 받기와 방문자 재확인은 함께 사용할 수 없습니다.")
    today = args.date or datetime.now(timezone(timedelta(hours=9))).date()
    root = args.root
    base = root / "data" / "morning-population"
    grid_dir = base / "grid"
    visitation = base / "visitors"
    grid_error = None
    tour_error = None
    status_path = root / "site" / "morning-population.json"
    delays = (4,) if args.grid_file else (6, 5, 4)
    if args.recheck_visitors:
        delays = ()
        if status_path.is_file():
            grid_error = json.loads(status_path.read_text(encoding="utf-8")).get("grid", {}).get("error")
    for delay in delays:
        day = today - timedelta(days=delay)
        summary = grid_dir / f"{day}.csv"
        if summary.is_file():
            continue
        try:
            payload = args.grid_file.read_bytes() if args.grid_file else collect_grid(day)
            rows = parse_grid(payload, day)
            archive = root / "tmp" / "morning-population" / f"seoul-grid-{day}.zip"
            write_changed(archive, payload)
            write_csv(summary, ("기준일", "시간", "생활인구 공개값 합계", "자료 행 수", "비공개 행 수"), rows)
            print(f"서울 생활인구 {day} 시간대 {len(rows)}개")
        except CollectionError as error:
            if delay == 4:
                grid_error = str(error)
            print(f"서울 생활인구 {day} · {error}")
    if not args.grid_only:
        try:
            total, failures = collect_tour(
                os.environ.get("DATA_GO_KR_KEY", "").strip(), today, visitation, args.recheck_visitors
            )
            if failures:
                tour_error = "일부 날짜의 자료는 제공처 응답 뒤 다시 확인합니다."
            print(f"관광공사 방문자 자료 {total}일·구분")
            if args.recheck_visitors and not total:
                return int(bool(failures))
        except CollectionError as error:
            tour_error = str(error)
            print(f"관광공사 · {error}")
            if args.recheck_visitors:
                return 1
    grid = site_entry(root, grid_dir, grid_error, GRID_SOURCE)
    if "date" in grid:
        grid["raw"] = f"https://github.com/jinhaun/seoul-data/releases/download/grid-{grid['date'][:7]}/seoul-grid-{grid['date']}.zip"
    output = {"checked": today.isoformat(), "grid": grid}
    for kind in TOUR_TYPES.values():
        entry = site_entry(root, visitation / kind, tour_error, TOUR_SOURCE)
        if not tour_error:
            entry["error"] = None if "date" in entry else "아직 이 구분의 전체 자료가 없습니다."
        output[kind] = entry
    write_changed(status_path,
                  (json.dumps(output, ensure_ascii=False, indent=2) + "\n").encode())
    return int(bool(grid_error or tour_error))


if __name__ == "__main__":
    raise SystemExit(main())
