"""
상품 페이지를 PC / 모바일 화면으로 전체 페이지 캡처하는 스크립트 (v2).

v1에서 고친 점
- 화면 단위로 찍어 붙이던 방식 → 페이지 전체를 한 번에 펼쳐 놓고 8000px씩 잘라 찍음
  (고정 메뉴가 사라지거나 반복되던 문제, 가운데가 비던 문제 해결)
- 아래쪽 고정 바(모바일 '구매하기' 바 등)가 본문을 가리지 않게 숨김
- 끝까지 스크롤한 뒤 모든 이미지가 다 받아질 때까지 기다림 (흐린 이미지 방지)
- 일반 크롬처럼 보이는 브라우저 정보(User-Agent)와 한국어 설정 사용
- PC 화면 맨 위 스토어 소개 영역이 깨져 보이면 그 부분을 잘라내고
  상품 경로(톡딜 홈 > ...)부터 저장 (PC_CROP_STORE_HEADER=0 이면 자르지 않음)

결과: shots/<시각>_PC_full.png, shots/<시각>_Mobile_full.png
      + 세로 8000px 이하로 나눈 JPG
"""
import os
import sys
import time
from datetime import datetime, timezone, timedelta

from PIL import Image
from playwright.sync_api import sync_playwright

Image.MAX_IMAGE_PIXELS = None

URL = os.environ.get("TARGET_URL", "https://store.kakao.com/madlefood/products/33012478")
PREFIX = os.environ.get("NAME_PREFIX", "").strip()
CROP_PC_HEADER = os.environ.get("PC_CROP_STORE_HEADER", "1") == "1"
OUT = "shots"
KST = timezone(timedelta(hours=9))
SEG = 4000  # 한 번에 찍는 높이(px, CSS 기준)

PC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 고정(fixed) 요소 처리: 위쪽 것은 페이지 맨 위에 한 번만, 아래쪽 것은 숨김
FIX_FIXED_JS = """
() => {
  window.scrollTo(0, 0);
  const vh = window.innerHeight;
  let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.top < vh / 2) {
      el.style.setProperty('position', 'absolute', 'important');
      el.style.setProperty('top', r.top + 'px', 'important');
    } else {
      el.style.setProperty('visibility', 'hidden', 'important');
    }
    n++;
  }
  return n;
}
"""

# 페이지의 모든 이미지가 다 받아질 때까지 기다림 (최대 20초)
WAIT_IMAGES_JS = """
async () => {
  const imgs = [...document.images];
  imgs.forEach(i => { if (i.loading === 'lazy') i.loading = 'eager'; });
  await Promise.race([
    Promise.all(imgs.map(i => i.complete ? null :
      new Promise(r => { i.addEventListener('load', r); i.addEventListener('error', r); }))),
    new Promise(r => setTimeout(r, 20000)),
  ]);
  return imgs.filter(i => !i.complete).length;
}
"""

# PC 상품 영역 시작 위치 (상품 경로 '톡딜 홈' 링크 기준)
PRODUCT_TOP_JS = """
() => {
  const a = [...document.querySelectorAll('a')].find(x => x.textContent.trim() === '톡딜 홈');
  if (!a) return 0;
  return Math.max(0, a.getBoundingClientRect().top + window.scrollY - 16);
}
"""


def expand_detail(page):
    try:
        btn = page.get_by_text("상세정보 더보기").first
        if btn.count() and btn.is_visible():
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_timeout(2000)
            print("  상세정보 펼침")
    except Exception as e:
        print("  상세정보 더보기 없음/실패:", e)


def preload(page):
    """끝까지 천천히 스크롤해서 지연 로딩 이미지를 모두 불러온다."""
    last = -1
    for _ in range(600):
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(200)
        y = page.evaluate("window.scrollY")
        if y == last:
            break
        last = y
    left = page.evaluate(WAIT_IMAGES_JS)
    print("  아직 안 받아진 이미지:", left)
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:
        pass
    page.wait_for_timeout(1500)


def capture_full(page, path_png, top=0):
    page.evaluate(FIX_FIXED_JS)
    page.wait_for_timeout(500)
    W = page.evaluate("document.documentElement.clientWidth")
    H = page.evaluate("document.documentElement.scrollHeight")
    parts = []
    y = top
    while y < H:
        h = min(SEG, H - y)
        f = f"{path_png}.seg{len(parts):03d}.png"
        page.screenshot(path=f, full_page=True, clip={"x": 0, "y": y, "width": W, "height": h})
        parts.append(f)
        y += h

    imgs = [Image.open(f).convert("RGB") for f in parts]
    canvas = Image.new("RGB", (imgs[0].width, sum(i.height for i in imgs)), "white")
    yy = 0
    for im, f in zip(imgs, parts):
        canvas.paste(im, (0, yy))
        yy += im.height
        os.remove(f)
    canvas.save(path_png)
    print(f"  저장: {path_png} {canvas.size}")

    n = -(-canvas.height // 8000)
    step = -(-canvas.height // n)
    base = path_png[: -len("_full.png")]
    for k in range(n):
        canvas.crop((0, k * step, canvas.width, min(canvas.height, (k + 1) * step))).save(
            f"{base}_part{k + 1}.jpg", quality=90
        )


def run(pw, label, ctx_opts):
    stamp = datetime.now(KST).strftime("%Y%m%d_%H%M")
    browser = pw.chromium.launch(channel="chromium")  # 일반 크롬과 같은 '새 헤드리스' 모드
    ctx = browser.new_context(
        locale="ko-KR",
        timezone_id="Asia/Seoul",
        extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"},
        **ctx_opts,
    )
    page = ctx.new_page()
    print(f"[{label}] {URL}")
    # 라이브·동영상 등으로 통신이 계속되는 페이지는 'networkidle'이 오지 않으므로
    # 기본 화면이 뜨면 진행하고, 나머지 로딩은 시간 제한을 두고 기다린다.
    page.goto(URL, wait_until="domcontentloaded", timeout=90_000)
    for state, ms in (("load", 45_000), ("networkidle", 15_000)):
        try:
            page.wait_for_load_state(state, timeout=ms)
        except Exception:
            print(f"  '{state}' 대기 시간 초과 → 계속 진행")
    page.wait_for_timeout(3000)
    expand_detail(page)
    preload(page)
    top = page.evaluate(PRODUCT_TOP_JS) if (label == "PC" and CROP_PC_HEADER) else 0
    name = f"{stamp}_{PREFIX}_{label}" if PREFIX else f"{stamp}_{label}"
    capture_full(page, os.path.join(OUT, f"{name}_full.png"), top)
    browser.close()


def main():
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as pw:
        pc = {"viewport": {"width": 1280, "height": 1000}, "user_agent": PC_UA}
        mobile = dict(pw.devices["iPhone 13"])
        mobile["device_scale_factor"] = 2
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
