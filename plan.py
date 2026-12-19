"""
jobs.txt를 읽고, 이번 실행(매시 35분)에서 처리할 예약을 골라 GitHub Actions에 넘긴다.

- 매시 35분 실행 → 그 시각 기준 10분 후 ~ 70분 후 사이의 예약을 담당
  (예: 16:35 실행 → 16:45 초과 ~ 17:45 이하 예약)
- GitHub 실행이 늦게 시작돼도(최대 약 1시간) 원래 담당 구간으로 계산하므로
  같은 예약이 두 번 찍히거나 빠지지 않는다. 늦게 시작해 이미 시각이 지났으면 바로 캡처.
- 수동 실행(Run workflow)에서 링크를 넣으면 그 링크를 바로 캡처.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
LINE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})\s*\|\s*(\S+)\s*$")


def label_of(url):
    m = re.search(r"store\.kakao\.com/([^/?#]+)/products/(\d+)", url)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    return re.sub(r"[^A-Za-z0-9]+", "_", url.split("//")[-1])[:40].strip("_")


def main():
    now = datetime.now(KST)
    jobs = []
    manual = os.environ.get("MANUAL_URL", "").strip()

    if manual:
        jobs.append({"at": 0, "when": "지금", "url": manual, "label": label_of(manual)})
    else:
        anchor = now.replace(second=0, microsecond=0)
        anchor -= timedelta(minutes=(anchor.minute - 35) % 60)  # 가장 최근의 'XX시 35분'
        lo, hi = anchor + timedelta(minutes=10), anchor + timedelta(minutes=70)
        print(f"현재 {now:%m/%d %H:%M}, 담당 구간 {lo:%m/%d %H:%M} 초과 ~ {hi:%m/%d %H:%M} 이하")

        upcoming = []
        with open("jobs.txt", encoding="utf-8") as f:
            for n, raw in enumerate(f, 1):
                s = raw.strip()
                if not s or s.startswith("#"):
                    continue
                m = LINE.match(s)
                if not m:
                    print(f"::warning::jobs.txt {n}번째 줄 형식이 맞지 않아 건너뜀: {s}")
                    continue
                t = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H:%M").replace(tzinfo=KST)
                url = m.group(3)
                if t > now:
                    upcoming.append((t, url))
                if lo < t <= hi:
                    jobs.append({
                        "at": int(t.timestamp()),
                        "when": t.strftime("%m/%d %H:%M"),
                        "url": url,
                        "label": label_of(url),
                    })
        print("앞으로 남은 예약:")
        for t, url in sorted(upcoming):
            print(f"  {t:%Y-%m-%d %H:%M}  {url}")

    print("이번에 캡처할 예약:", json.dumps(jobs, ensure_ascii=False))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"jobs={json.dumps(jobs, ensure_ascii=False)}\n")


if __name__ == "__main__":
    sys.exit(main())
