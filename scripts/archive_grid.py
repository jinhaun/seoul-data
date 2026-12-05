"""서울 열린데이터광장 내국인 250미터 생활인구 월별 원본 관리."""

import argparse
import calendar
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

SOURCE = "https://data.seoul.go.kr/dataList/OA-22784/S/1/datasetView.do"
DOWNLOAD = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false"
REPOSITORY = "jinhaun/seoul-data"
NAME = "250_LOCAL_RESD_"
CHUNK = 2**20
MONTH_ROW = re.compile(
    r'title="250_LOCAL_RESD_(\d{6})\.zip"\s+onclick="javascript:downloadFile\('
    r"'(\d+)'\);\">[^<]+</span></td>\s*<td>([\d.]+)</td>"
)
ATTRIBUTION = "서울특별시·KT, 서울시 통신데이터"
STATUS_MARKER = '<p id="morning-population-status"'
ARCHIVE_LINK = '<p><a href="site/grid-archive.html">월별 원본 모아보기</a></p>'


def parse_month(value):
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        raise argparse.ArgumentTypeError("연·월을 2023-01 같은 형식으로 입력해 주세요.")
    try:
        return date.fromisoformat(value + "-01")
    except ValueError as error:
        raise argparse.ArgumentTypeError("올바른 연·월을 입력해 주세요.") from error


def months_in_range(start, end):
    if start < date(2023, 1, 1) or end < start:
        raise ValueError("2023년 1월 이후의 올바른 시작 월과 마지막 월을 지정해 주세요.")
    return [
        f"{number // 12:04d}{number % 12 + 1:02d}"
        for number in range(start.year * 12 + start.month - 1, end.year * 12 + end.month)
    ]


def verify_archive(path, month):
    days = calendar.monthrange(int(month[:4]), int(month[4:]))[1]
    expected = {f"{month}{day:02d}" for day in range(1, days + 1)}
    checked = set()
    with ZipFile(path) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            match = re.fullmatch(NAME + r"(\d{8})\.csv", item.filename)
            if not match or match[1] not in expected or match[1] in checked:
                raise ValueError(f"{path.name}의 압축 내부에 다른 날짜 또는 중복 자료가 있습니다.")
            with archive.open(item) as record:
                header = record.readline(65536)
                first = record.readline(65536).lstrip(b' "')
            if not header or not first.startswith(match[1].encode()):
                raise ValueError(f"{item.filename}에서 날짜를 확인하지 못했습니다.")
            checked.add(match[1])
        if checked != expected:
            raise ValueError(f"{path.name}에서 일부 날짜가 빠졌습니다.")
        if archive.testzip() is not None:
            raise ValueError(f"{path.name}의 압축 검사가 실패했습니다.")
    return len(checked)


def published_months():
    request = Request(SOURCE, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=30) as response:
        content = response.read(2_000_000).decode("utf-8")
    entries = {month: (sequence, float(size)) for month, sequence, size in MONTH_ROW.findall(content)}
    if not entries:
        raise ValueError("서울시 월별 파일 목록을 읽을 수 없습니다. 공식 페이지를 확인해 주세요.")
    return entries


def download_one(folder, month, sequence, listed_size):
    final = folder / f"{NAME}{month}.zip"
    if final.exists():
        days = verify_archive(final, month)
        print(f"{month} 기존 파일 확인 · {days}일", flush=True)
        return final, days
    form = urlencode({"infId": "OA-22784", "infSeq": "1", "seqNo": "", "seq": sequence}).encode()
    request = Request(DOWNLOAD, data=form, headers={"Referer": SOURCE, "User-Agent": "Mozilla/5.0"})
    limit = int((listed_size + 0.1) * 1_024_000)
    minimum = int((listed_size - 0.1) * 1_024_000)
    for attempt in range(1, 4):
        with tempfile.NamedTemporaryFile(dir=folder, prefix=final.stem + "-", suffix=".part", delete=False) as output:
            partial = Path(output.name)
            try:
                with urlopen(request, timeout=45) as response:
                    expected_size = int(response.headers.get("Content-Length") or 0)
                    first = response.read(CHUNK)
                    if not first.startswith(b"PK\x03\x04"):
                        raise ValueError("서울시 서버에서 압축 파일을 받지 못했습니다.")
                    output.write(first)
                    count = len(first)
                    while data := response.read(CHUNK):
                        count += len(data)
                        if count > limit:
                            raise ValueError("파일 크기가 서울시 목록의 허용 범위를 초과했습니다.")
                        output.write(data)
                if count < minimum or (expected_size and count != expected_size):
                    raise ValueError("파일 전체가 내려오지 않았습니다.")
                output.close()
                days = verify_archive(partial, month)
                # 이미 같은 이름의 정상 원본이 생겼다면 덮어쓰지 않습니다.
                if os.name == "nt":
                    partial.rename(final)
                else:
                    final.hardlink_to(partial)
                print(f"{month} 저장 완료 · {days}일 · {count:,}바이트", flush=True)
                return final, days
            except (OSError, ValueError, BadZipFile) as error:
                output.close()
                if final.exists() or attempt == 3:
                    raise
                print(f"{month} 재시도 · {error}", flush=True)
                time.sleep(attempt * 4)
            finally:
                partial.unlink(missing_ok=True)


def gh(*args, missing_ok=False):
    result = subprocess.run(["gh", *args], capture_output=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode:
        message = result.stderr.lower()
        if missing_ok and ("http 404" in message or "release not found" in message):
            return None
        raise ValueError(f"깃허브 작업 실패 ({args[0]}). 로그인과 저장소의 쓰기 권한을 확인해 주세요.")
    return result.stdout


def release_assets(tag, *, missing_ok=False):
    result = gh("api", f"repos/{REPOSITORY}/releases/tags/{tag}", missing_ok=missing_ok)
    return {asset["name"]: asset for asset in json.loads(result)["assets"]} if result is not None else None


def asset_matches(path, asset):
    if asset["state"] != "uploaded" or asset["size"] != path.stat().st_size:
        raise ValueError(f"깃허브에 있는 {path.name}의 상태 또는 크기가 다릅니다.")
    digest = asset.get("digest")
    if digest:
        with path.open("rb") as original:
            calculated = hashlib.sha256()
            for chunk in iter(lambda: original.read(CHUNK), b""):
                calculated.update(chunk)
        if digest != "sha256:" + calculated.hexdigest():
            raise ValueError(f"깃허브에 있는 {path.name}의 체크섬이 다릅니다.")
    return asset["browser_download_url"]


def publish_archive(path, month):
    year = month[:4]
    tag = f"grid-archive-{year}"
    assets = release_assets(tag, missing_ok=True)
    if assets is None:
        gh("release", "create", tag, "--repo", REPOSITORY, "--target", "main", "--latest=false",
           "--title", f"서울 생활인구 월별 원본 {year}", "--notes", f"출처 {ATTRIBUTION}")
        assets = {}
    if path.name not in assets:
        gh("release", "upload", tag, str(path.resolve()), "--repo", REPOSITORY)
        assets = release_assets(tag)
    if path.name not in assets:
        raise ValueError(f"깃허브에서 {path.name}을 확인하지 못했습니다.")
    return asset_matches(path, assets[path.name])


def archive_page(entries):
    rows = []
    for month, entry in sorted(entries.items(), reverse=True):
        rows.append(
            f'<tr><th scope="row">{html.escape(month)}</th><td>{entry["days"]}일</td>'
            f'<td><a href="{html.escape(entry["url"], quote=True)}">원본 압축 파일</a>'
            f' ({entry["bytes"] / 10**6:.0f}메가바이트)</td></tr>'
        )
    table = "\n".join(rows)
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>서울 생활인구 월별 원본</title>
<style>
body{{margin:0;background:#f6f8f7;color:#182c27;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:680px;margin:0 auto;padding:32px 18px}} a{{color:#106858}}
table{{border-collapse:collapse;width:100%;text-align:left;background:white}}
td,th{{padding:10px 12px;border-bottom:1px solid #dce8e3}} thead{{background:#e6f0ec}}
</style></head><body><main>
<a href="../#morning-population">서울 데이터 정리사이트로</a>
<h1>서울 생활인구 월별 원본</h1>
<p>서울 내국인 250미터 격자 자료입니다.</p>
<table><thead><tr><th scope="col">기준 월</th><th scope="col">날짜 수</th>
<th scope="col">내려받기</th></tr></thead><tbody>
{table}
</tbody></table>
<p><a href="{SOURCE}">{ATTRIBUTION}</a></p>
</main></body></html>
"""


def publish(site_root, months, verified):
    if not shutil.which("gh"):
        raise ValueError("깃허브 명령 프로그램이 필요합니다. 설치 후 본인 계정으로 로그인해 주세요.")
    index = site_root / "index.html"
    content = index.read_text(encoding="utf-8")
    if STATUS_MARKER not in content:
        raise ValueError("서울 데이터 정리사이트의 아침 수집 표를 찾지 못했습니다.")
    manifest = site_root / "site" / "grid-archive.json"
    entries = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
    for month, (path, days) in zip(months, verified):
        url = publish_archive(path, month)
        print(f"{month} 원본 공개 보관 확인", flush=True)
        entries[f"{month[:4]}-{month[4:]}"] = {"days": days, "bytes": path.stat().st_size, "url": url}
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (manifest.parent / "grid-archive.html").write_text(archive_page(entries), encoding="utf-8")
    if ARCHIVE_LINK not in content:
        updated = content.replace(STATUS_MARKER, ARCHIVE_LINK + "\n          " + STATUS_MARKER, 1)
        index.write_text(updated, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("download", "verify", "publish"))
    parser.add_argument("--from", dest="start", type=parse_month, required=True)
    parser.add_argument("--through", type=parse_month, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--site-root", type=Path)
    args = parser.parse_args()
    selected = months_in_range(args.start, args.through)
    if args.operation == "publish" and args.site_root is None:
        parser.error("publish에는 --site-root가 필요합니다.")
    if args.operation == "download":
        offered = published_months()
        absent = [month for month in selected if month not in offered]
        if absent:
            raise ValueError("서울시 월별 압축 파일이 아직 없거나 목록에서 확인되지 않습니다. " + ", ".join(absent))
        args.folder.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=4) as runner:
            tasks = [runner.submit(download_one, args.folder, month, *offered[month]) for month in selected]
            files = [task.result() for task in tasks]
    else:
        files = []
        for month in selected:
            path = args.folder / f"{NAME}{month}.zip"
            days = verify_archive(path, month)
            files.append((path, days))
            print(f"{month} 확인 완료 · {days}일", flush=True)
    print(f"총 {len(files)}개월 · {sum(days for _, days in files)}일 · "
          f"{sum(path.stat().st_size for path, _ in files):,}바이트", flush=True)
    if args.operation == "publish":
        publish(args.site_root, selected, files)


if __name__ == "__main__":
    try:
        main()
    except (BadZipFile, OSError, RuntimeError, ValueError) as error:
        print(f"중단 · {error}", file=sys.stderr)
        raise SystemExit(1) from None
