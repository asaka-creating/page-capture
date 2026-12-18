"""
상품 페이지를 PC / 모바일 화면으로 전체 페이지 캡처하는 스크립트.

- 매우 긴 페이지는 Chromium의 fullPage 캡처가 깨질 수 있어서
  화면 단위로 스크롤하며 찍은 뒤 이어 붙인다.
- 결과: shots/<시각>_PC_full.png, shots/<시각>_Mobile_full.png
        + 세로 8000px 이하로 나눈 JPG (휴대폰에서 보기 편하게)
"""
import os
import sys
import time
from datetime import datetime, timezone, timedelta

from PIL import Image
from playwright.sync_api import sync_playwright

URL = os.environ.get("TARGET_URL", "https://store.kakao.com/madlefood/products/33012478")
OUT = "shots"
KST = timezone(timedelta(hours=9))

# 고정(fixed/sticky) 요소를 숨겨서, 이어 붙일 때 메뉴바가 반복되지 않게 한다
HIDE_FIXED_JS = """
() => {
  for (const el of document.querySelectorAll('body *')) {
    const p = getComputedStyle(el).position;
    if (p === 'fixed' || p === 'sticky') el.style.setProperty('visibility', 'hidden', 'important');
  }
}
"""


def expand_detail(page):
    """'상세정보 더보기'가 있으면 눌러서 펼친다."""
    try:
        btn = page.get_by_text("상세정보 더보기").first
        if btn.count() and btn.is_visible():
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_timeout(1500)
            print("  상세정보 펼침")
    except Exception as e:  # 없거나 클릭 실패해도 캡처는 계속
        print("  상세정보 더보기 없음/실패:", e)


def preload(page):
    """끝까지 천천히 스크롤해서 지연 로딩 이미지를 미리 불러온다."""
    last = -1
    for _ in range(400):
        page.mouse.wheel(0, 900)
        page.wait_for_timeout(250)
        y = page.evaluate("window.scrollY")
        if y == last:
            break
        last = y
    page.wait_for_timeout(1500)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(800)


def capture_long(page, path_png):
    vh = page.evaluate("window.innerHeight")
    shots = []  # (scrollY, 파일)
    y = 0
    i = 0
    while True:
        page.evaluate(f"window.scrollTo(0, {y})")
        page.wait_for_timeout(700)
        real_y = page.evaluate("window.scrollY")
        f = f"{path_png}.part{i:03d}.png"
        page.screenshot(path=f)
        shots.append((real_y, f))
        if i == 0:
            page.evaluate(HIDE_FIXED_JS)  # 첫 화면 이후로는 고정 메뉴 숨김
        total = page.evaluate("document.documentElement.scrollHeight")
        if real_y + vh >= total or (i > 0 and real_y == shots[-2][0]):
            break
        y = real_y + vh
        i += 1

    first = Image.open(shots[0][1])
    scale = first.height / vh  # deviceScaleFactor 반영
    W = first.width
    H = int(round((shots[-1][0] + vh) * scale))
    canvas = Image.new("RGB", (W, H), "white")
    for sy, f in shots:
        canvas.paste(Image.open(f).convert("RGB"), (0, int(round(sy * scale))))
        os.remove(f)
    canvas.save(path_png)
    print(f"  저장: {path_png} ({W}x{H})")

    # 세로 8000px 이하로 나눈 JPG
    n = -(-H // 8000)
    step = -(-H // n)
    base = path_png[:-len("_full.png")]
    for k in range(n):
        canvas.crop((0, k * step, W, min(H, (k + 1) * step))).save(
            f"{base}_part{k + 1}.jpg", quality=90
        )


def run(pw, label, ctx_opts):
    stamp = datetime.now(KST).strftime("%Y%m%d_%H%M")
    browser = pw.chromium.launch()
    ctx = browser.new_context(locale="ko-KR", timezone_id="Asia/Seoul", **ctx_opts)
    page = ctx.new_page()
    print(f"[{label}] {URL}")
    page.goto(URL, wait_until="networkidle", timeout=90_000)
    page.wait_for_timeout(2000)
    expand_detail(page)
    preload(page)
    capture_long(page, os.path.join(OUT, f"{stamp}_{label}_full.png"))
    browser.close()


def main():
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as pw:
        pc = {"viewport": {"width": 1280, "height": 1000}}
        mobile = dict(pw.devices["iPhone 13"])
        mobile["device_scale_factor"] = 2  # 3배는 파일이 너무 커서 2배로
        ok = True
        for label, opts in (("PC", pc), ("Mobile", mobile)):
            for attempt in (1, 2):
                try:
                    run(pw, label, opts)
                    break
                except Exception as e:
                    print(f"[{label}] 실패({attempt}회차):", e)
                    if attempt == 2:
                        ok = False
                    time.sleep(10)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
