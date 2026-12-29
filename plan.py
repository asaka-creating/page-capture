"""
jobs.txt를 읽고, 이번 실행에서 처리할 예약을 골라 GitHub Actions에 넘긴다.

- 30분마다(매시 05분·35분) 실행된다. GitHub이 실행을 최대 1시간가량 늦게
  시작하거나 가끔 건너뛰기도 해서, 시간 구간으로 나누지 않고 이렇게 고른다.
    · 예약 시각이 '30분 전 ~ 2시간 후' 사이이고
    · 아직 다른 실행이 맡지 않은(대기·진행 중이거나 성공한 캡처가 없는) 예약
  → 2시간 전부터 미리 준비해서 정확한 시각에 찍고, 실행이 늦었거나 건너뛰어져
    시각이 조금 지났으면(30분 이내) 바로 찍는다.
- 같은 예약이 두 번 찍히지 않도록, 최근 실행들의 캡처 작업 이름을 확인한다.
- 수동 실행(Run workflow)에서 링크를 넣으면 그 링크를 바로 캡처.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
LINE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})\s*\|\s*(\S+)\s*$")
AHEAD = timedelta(hours=2)        # 이만큼 앞의 예약까지 미리 맡는다
LATE_OK = timedelta(minutes=30)   # 이만큼 지난 예약은 바로 찍는다


def label_of(url):
    m = re.search(r"store\.kakao\.com/([^/?#]+)/products/(\d+)", url)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    return re.sub(r"[^A-Za-z0-9]+", "_", url.split("//")[-1])[:40].strip("_")


def job_name(when, label):
    # capture.yml의 캡처 작업 이름과 같아야 한다: "<when> <label>"
    return f"{when} {label}"


def gh(path):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}",
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def already_taken():
    """최근 6시간 안의 실행에서 대기·진행 중이거나 성공한 캡처 작업 이름들."""
    taken = set()
    if not os.environ.get("GITHUB_TOKEN"):
        return taken
    since = (datetime.now(timezone.utc) - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    me = os.environ.get("GITHUB_RUN_ID")
    runs = gh(f"/actions/runs?per_page=50&created=%3E%3D{since}")["workflow_runs"]
    for run in runs:
        if str(run["id"]) == me or run.get("conclusion") == "cancelled":
            continue
        for j in gh(f"/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]:
            if j["name"] == "plan":
                continue
            if j["status"] != "completed" or j["conclusion"] == "success":
                taken.add(j["name"])
    return taken


def main():
    now = datetime.now(KST)
    jobs = []
    manual = os.environ.get("MANUAL_URL", "").strip()

    if manual:
        jobs.append({"at": 0, "when": "지금", "url": manual, "label": label_of(manual)})
    else:
        lo, hi = now - LATE_OK, now + AHEAD
        print(f"현재 {now:%m/%d %H:%M} — {lo:%m/%d %H:%M} ~ {hi:%m/%d %H:%M} 사이 예약 확인")
        taken = already_taken()
        if taken:
            print("이미 다른 실행이 맡은 캡처:", ", ".join(sorted(taken)))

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
                if not (lo < t <= hi):
                    continue
                job = {
                    "at": int(t.timestamp()),
                    "when": t.strftime("%m/%d %H:%M"),
                    "url": url,
                    "label": label_of(url),
                }
                if job_name(job["when"], job["label"]) in taken:
                    continue
                jobs.append(job)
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
