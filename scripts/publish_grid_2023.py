"""Publishes the verified 2023 Seoul grid-population archive."""

import argparse
import calendar
import hashlib
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import archive_grid as archive

ROOT = Path(__file__).resolve().parents[1]
TAG = "grid-archive-2023"
EXPECTED = json.loads((ROOT / "scripts" / "grid_archive_2023_checksums.json").read_text(encoding="utf-8"))


def prepare_release():
    if archive.release_assets(TAG, missing_ok=True) is None:
        archive.gh(
            "release", "create", TAG, "--repo", archive.REPOSITORY, "--target", "main",
            "--latest=false", "--title", "서울 생활인구 월별 원본 2023",
            "--notes", "서울 내국인 250미터 격자 2023년 월별 압축 원본. 출처 " + archive.ATTRIBUTION,
        )


def verified_asset(month, asset):
    expected = EXPECTED[month]
    url = f"https://github.com/{archive.REPOSITORY}/releases/download/{TAG}/{archive.NAME}{month}.zip"
    if (
        asset.get("state") != "uploaded"
        or asset.get("size") != expected["bytes"]
        or asset.get("digest") != "sha256:" + expected["sha256"]
        or asset.get("browser_download_url") != url
    ):
        raise ValueError(f"{month} 공개 원본이 확인한 파일과 다릅니다.")
    return url


def publish_group(selected, folder):
    existing = archive.release_assets(TAG)
    pending = []
    for month in selected:
        filename = f"{archive.NAME}{month}.zip"
        if filename in existing:
            verified_asset(month, existing[filename])
        else:
            pending.append(month)

    if not pending:
        print("월별 원본이 이미 공개되어 있습니다.", flush=True)
        return
    source = archive.published_months()

    def fetch_and_publish(month):
        path, _ = archive.download_one(folder, month, *source[month])
        with path.open("rb") as downloaded:
            digest = hashlib.file_digest(downloaded, "sha256").hexdigest()
        if path.stat().st_size != EXPECTED[month]["bytes"] or digest != EXPECTED[month]["sha256"]:
            raise ValueError(f"{month} 내려받은 파일이 기존 원본과 다릅니다.")
        archive.gh("release", "upload", TAG, str(path), "--repo", archive.REPOSITORY)
        verified_asset(month, archive.release_assets(TAG)[path.name])
        print(f"{month} 원본 공개 및 체크섬 확인", flush=True)
        path.unlink()

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(fetch_and_publish, pending))


def publish_index():
    assets = archive.release_assets(TAG)
    site_root = ROOT / "site"
    manifest = site_root / "grid-archive.json"
    index = ROOT / "index.html"
    content = index.read_text(encoding="utf-8")
    if archive.STATUS_MARKER not in content:
        raise ValueError("서울 데이터 정리사이트의 아침 수집 표를 찾지 못했습니다.")
    entries = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
    for month, expected in EXPECTED.items():
        filename = f"{archive.NAME}{month}.zip"
        if filename not in assets:
            raise ValueError(f"{month} 원본이 아직 공개되지 않았습니다.")
        entries[f"{month[:4]}-{month[4:]}"] = {
            "bytes": expected["bytes"],
            "days": calendar.monthrange(2023, int(month[4:]))[1],
            "url": verified_asset(month, assets[filename]),
        }
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (site_root / "grid-archive.html").write_text(archive.archive_page(entries), encoding="utf-8")
    if archive.ARCHIVE_LINK not in content:
        content = content.replace(archive.STATUS_MARKER, archive.ARCHIVE_LINK + "\n          " + archive.STATUS_MARKER, 1)
        index.write_text(content, encoding="utf-8")
    print("2023년 12개월 원본을 공개 다운로드 목록에 연결했습니다.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["prepare", "upload", "index"])
    parser.add_argument("months", nargs="*")
    options = parser.parse_args()
    if options.task == "prepare":
        prepare_release()
    elif options.task == "index":
        publish_index()
    else:
        if not options.months or any(month not in EXPECTED for month in options.months):
            parser.error("2023년 안에서 올릴 월을 지정해 주세요.")
        with tempfile.TemporaryDirectory(prefix="seoul-grid-2023-") as temporary:
            publish_group(options.months, Path(temporary))
