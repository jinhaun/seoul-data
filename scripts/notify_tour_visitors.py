"""서울매시간에 표시된 새 관광공사 방문자 자료를 슬랙에 알립니다."""

import json
import os
import re
import subprocess
import sys
import time

from build_population_view import KINDS, ROOT, get_visitor_days, visitor_months
from collect_morning_population import CollectionError, TOUR_RECOVERY_START, download, write_changed

SITE = "https://jinhaun.github.io/seoul-data/"
VIEW = "https://raw.githubusercontent.com/jinhaun/seoul-data/main/site/population-view.json"
BASE = ROOT / "data" / "morning-population"
RECORD = BASE / "visitor-slack.json"
LABELS = {"domestic": "내국인", "foreign": "외국인"}


def public_months():
    query = f"?visitor-check={time.time_ns()}"
    html = download(SITE + query).decode("utf-8")
    script = re.search(r'<script\s+src="(site/population-view\.js(?:\?v=[\w.-]+)?)"', html)
    if script is None or VIEW.encode() not in download(SITE + script[1]):
        raise CollectionError("공개 화면의 최신 자료 연결을 확인하지 못했습니다.")
    return json.loads(download(VIEW + query))["months"]


def alert_text(pending):
    lines = ["서울매시간에 관광공사 방문자 자료가 추가됐습니다."]
    for kind, days in pending.items():
        if days:
            dates = ", ".join(f"{int(day[5:7])}/{int(day[8:10])}" for day in days)
            lines.append(f"• {LABELS[kind]} {len(days)}일 · {dates}")
    lines.append(f"<{SITE}#morning-population|서울매시간에서 확인>")
    return "\n".join(lines)


def main():
    sent = json.loads(RECORD.read_text(encoding="utf-8"))
    days = get_visitor_days(BASE)
    pending = {
        kind: sorted(day for day, groups in days.items()
                     if day >= TOUR_RECOVERY_START.isoformat() and kind in groups and day not in sent[kind])
        for kind in KINDS
    }
    if not any(pending.values()):
        print("슬랙으로 알릴 새 방문자 자료가 없습니다.")
        return 0

    expected = visitor_months(days)
    for attempt in range(4):
        try:
            if public_months() == expected:
                break
        except (CollectionError, ValueError, KeyError):
            pass
        if attempt < 3:
            time.sleep(15)
    else:
        print("공개 화면에 자료가 확인되면 다음 수집 때 슬랙 알림을 다시 시도합니다.")
        return 0

    result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "bots" / "post_slack.py"),
                             "--text", alert_text(pending), "test"], check=False)
    if result.returncode or os.environ.get("SLACK_DRY_RUN") == "1":
        return result.returncode
    for kind, dates in pending.items():
        sent[kind] = sorted(set(sent[kind]).union(dates))
    write_changed(RECORD, (json.dumps(sent, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
