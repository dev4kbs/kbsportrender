#!/usr/bin/env python3
"""
stream_sync.py  —  sgtpapas → nimda.php 자동 동기화
─────────────────────────────────────────────────────
설치:
    pip install requests beautifulsoup4 pycryptodome urllib3

사용법:
    python stream_sync.py               # 기본 실행
    python stream_sync.py --clear       # 기존 삭제 후 등록  ← 권장
    python stream_sync.py --dry-run     # 등록 없이 목록만
    python stream_sync.py --clear --watch 600   # 10분마다 자동 반복
"""

import argparse, sys, re, json, time as time_mod, warnings
from datetime import datetime
from urllib.parse import urlparse

# SSL 경고 숨김 (InfinityFree 인증서 문제 대응)
warnings.filterwarnings("ignore", message="Unverified HTTPS request")

try:
    import requests
    from bs4 import BeautifulSoup
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except ImportError:
    print("pip install requests beautifulsoup4 pycryptodome urllib3")
    sys.exit(1)

try:
    from Crypto.Cipher import AES
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False

import os

# ─────────────────────────────────────────────
#  설정 — 환경변수 우선, 없으면 기본값 사용
#  Render 환경변수: NIMDA_URL, NIMDA_PW, SYNC_INTERVAL
# ─────────────────────────────────────────────
DEFAULT_NIMDA_URL = os.getenv("NIMDA_URL", "https://kbsport.page.gd/nimda.php")
DEFAULT_PASSWORD  = os.getenv("NIMDA_PW",  "admin1234")
SYNC_INTERVAL     = int(os.getenv("SYNC_INTERVAL", "600"))  # 기본 10분

MAIN_URL   = "https://sgtpapas.com/content/channel1"
IFRAME_URL = "https://365tv1.speed10-1.com/365tv1/index.php"

# ─────────────────────────────────────────────
#  공통 헤더
# ─────────────────────────────────────────────
BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Cache-Control": "no-cache",
}

# ─────────────────────────────────────────────
#  컬러 출력
# ─────────────────────────────────────────────
NO_COLOR = not sys.stdout.isatty()
def c(text, code): return text if NO_COLOR else f"\033[{code}m{text}\033[0m"
ok   = lambda t: c(str(t), "32")
err  = lambda t: c(str(t), "31")
warn = lambda t: c(str(t), "33")
bold = lambda t: c(str(t), "1")
dim  = lambda t: c(str(t), "2")
def ts(): return dim(f"[{datetime.now().strftime('%H:%M:%S')}]")

# ─────────────────────────────────────────────
#  요청 헬퍼 — SSL 검증 끄고, 타임아웃/재시도 포함
# ─────────────────────────────────────────────
def safe_get(session, url, referer="", timeout=20, retries=3, **kwargs):
    headers = {**BASE_HEADERS}
    if referer:
        headers["Referer"] = referer
    for attempt in range(1, retries + 1):
        try:
            r = session.get(
                url, headers=headers,
                timeout=timeout, verify=False,   # SSL 검증 끔
                allow_redirects=True, **kwargs
            )
            r.raise_for_status()
            return r
        except requests.exceptions.SSLError as e:
            print(warn(f"  {ts()} SSL 오류 (시도 {attempt}/{retries}): {e}"))
            if attempt == retries:
                raise
            time_mod.sleep(2)
        except requests.exceptions.ConnectionError as e:
            print(warn(f"  {ts()} 연결 오류 (시도 {attempt}/{retries}): {e}"))
            if attempt == retries:
                raise
            time_mod.sleep(3)
        except requests.exceptions.Timeout:
            print(warn(f"  {ts()} 타임아웃 (시도 {attempt}/{retries})"))
            if attempt == retries:
                raise
            time_mod.sleep(2)

def safe_post(session, url, data, referer="", timeout=20, retries=3):
    headers = {**BASE_HEADERS, "Content-Type": "application/x-www-form-urlencoded"}
    if referer:
        headers["Referer"] = referer
    for attempt in range(1, retries + 1):
        try:
            r = session.post(
                url, data=data, headers=headers,
                timeout=timeout, verify=False,
                allow_redirects=True
            )
            r.raise_for_status()
            return r
        except (requests.exceptions.SSLError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as e:
            print(warn(f"  {ts()} 요청 오류 (시도 {attempt}/{retries}): {type(e).__name__}"))
            if attempt == retries:
                raise
            time_mod.sleep(2)

# ─────────────────────────────────────────────
#  InfinityFree AES 챌린지 해결
# ─────────────────────────────────────────────
def solve_challenge(session, url) -> bool:
    try:
        r = safe_get(session, url, timeout=15)
    except Exception as e:
        print(err(f"  {ts()} 챌린지 페이지 접속 실패: {e}"))
        return False

    if "aes.js" not in r.text:
        return True  # 챌린지 없음

    if not HAS_CRYPTO:
        print(err("  pycryptodome 필요: pip install pycryptodome"))
        return False

    nums = re.findall(r"toNumbers\([\"']([0-9a-fA-F]+)[\"']\)", r.text)
    if len(nums) < 3:
        print(err(f"  AES 파싱 실패 — toNumbers {len(nums)}개 발견"))
        # 챌린지 없이 그냥 진행 시도
        return True

    def h2b(h): return bytes(int(h[i:i+2], 16) for i in range(0, len(h), 2))
    cipher    = AES.new(h2b(nums[0]), AES.MODE_CBC, h2b(nums[1]))
    decrypted = cipher.decrypt(h2b(nums[2]))
    val       = "".join(f"{b:02x}" for b in decrypted)

    m = re.search(r'document\.cookie\s*=\s*["\'](\w+)=', r.text)
    name   = m.group(1) if m else "__test"
    domain = urlparse(url).netloc

    session.cookies.set(name, val, domain=domain)
    print(f"  {ts()} 챌린지 해결 ({name}={val[:8]}...)")
    return True

# ─────────────────────────────────────────────
#  nimda.php 로그인
# ─────────────────────────────────────────────
def nimda_login(nimda_url, password):
    session = requests.Session()
    session.headers.update(BASE_HEADERS)

    print(f"  {ts()} 챌린지 확인 중...")
    if not solve_challenge(session, nimda_url):
        return None

    print(f"  {ts()} 로그인 중...")
    try:
        r = safe_post(session, nimda_url, {"pw": password}, referer=nimda_url)
    except Exception as e:
        print(err(f"  {ts()} 로그인 POST 실패: {e}"))
        return None

    # 챌린지가 또 나오면 한 번 더
    if "aes.js" in r.text:
        print(f"  {ts()} 챌린지 재시도...")
        solve_challenge(session, nimda_url)
        try:
            r = safe_post(session, nimda_url, {"pw": password}, referer=nimda_url)
        except Exception as e:
            print(err(f"  {ts()} 재시도 실패: {e}"))
            return None

    if any(kw in r.text for kw in ["스트림 추가", "form-card", "logout", "stream-table"]):
        return session

    print(err("  로그인 실패 — 비밀번호나 URL을 확인하세요."))
    print(dim(f"  응답: {r.text[:200]}"))
    return None

def nimda_api(session, nimda_url, data):
    try:
        r = safe_post(session, nimda_url, data, referer=nimda_url)
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}

# ─────────────────────────────────────────────
#  스크래핑
# ─────────────────────────────────────────────
def fetch_streams(verbose=True):
    session = requests.Session()
    session.headers.update(BASE_HEADERS)

    # 1단계: sgtpapas 방문 (쿠키)
    if verbose: print(f"  {ts()} sgtpapas.com 접속...")
    try:
        r1 = safe_get(session, MAIN_URL)
        if verbose: print(f"  {ts()} {ok('OK')} {r1.status_code} / {len(r1.content):,} bytes")
    except Exception as e:
        if verbose: print(err(f"  sgtpapas 접속 실패: {e}"))
        return []

    # 응답이 너무 작으면 봇 차단 의심
    if len(r1.content) < 30_000:
        if verbose: print(warn(f"  응답이 너무 작음 ({len(r1.content):,} bytes) — 봇 차단 가능성"))

    # 2단계: iframe 요청
    if verbose: print(f"  {ts()} iframe 페이지 요청...")
    try:
        r2 = safe_get(session, IFRAME_URL, referer=MAIN_URL)
        if verbose: print(f"  {ts()} {ok('OK')} {r2.status_code} / {len(r2.content):,} bytes")
    except Exception as e:
        if verbose: print(err(f"  iframe 요청 실패: {e}"))
        return []

    if len(r2.content) < 5_000:
        if verbose: print(warn(f"  iframe 응답 너무 작음 ({len(r2.content):,} bytes) — 차단 가능성"))

    return parse_streams(r2.text, verbose)


def parse_streams(html, verbose=True):
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("tr[class*='cate_']")
    if verbose: print(f"  {ts()} cate_ 행: {bold(len(rows))}개")

    streams = []
    for row in rows:
        td = row.select_one("td.datetime")
        time_val = td.get_text(strip=True) if td else ""

        td = row.select_one("td.league")
        league = td.get_text(strip=True).upper() if td else ""

        stat_div = row.select_one("td.stat div[data-stream]")
        if not stat_div:
            continue

        m = re.search(r"(\d+)$", stat_div.get("data-stream", ""))
        if not m:
            continue
        live = m.group(1)

        title = stat_div.get("data-title", "").strip()
        if not title:
            span = row.select_one("td.subject span")
            title = span.get_text(strip=True) if span else ""
        if not title:
            continue

        live_now = "channel_on" in (stat_div.get("class") or [])
        streams.append({"time": time_val, "league": league,
                        "title": title, "live": live, "live_now": live_now})

    return streams

# ─────────────────────────────────────────────
#  동기화 1회
# ─────────────────────────────────────────────
def run_sync(args) -> bool:
    print()
    print(bold("┌─────────────────────────────────┐"))
    print(bold("│         STREAM SYNC             │"))
    print(bold("└─────────────────────────────────┘"))
    print()

    # 1. 스크래핑
    print(bold("[ 1/4 ] 스트림 수집"))
    streams = fetch_streams()

    if not streams:
        print(err("  스트림을 찾지 못했습니다."))
        print(warn("  → 현재 방송이 없거나 서버 IP가 차단됐을 수 있습니다."))
        return False

    print(ok(f"  {len(streams)}개 발견\n"))
    for i, s in enumerate(streams, 1):
        status = ok("ON AIR  ") if s["live_now"] else dim("UPCOMING")
        print(f"  {dim(str(i).rjust(2))}. [{status}]  "
              f"{s['time']:>5}  {s['league']:<8}  {s['title']:<30}  "
              f"{dim('CH ' + s['live'])}")
    print()

    if args.json:
        print(json.dumps(streams, ensure_ascii=False, indent=2))
        return True
    if args.dry_run:
        print(warn("  [dry-run] 등록 안 함."))
        return True

    # 2. 로그인
    print(bold("[ 2/4 ] nimda.php 로그인"))
    print(f"  {dim('→')} {args.url}")
    session = nimda_login(args.url, args.pw)
    if not session:
        return False
    print(ok("  로그인 성공\n"))

    # 3. 기존 삭제
    print(bold("[ 3/4 ] 기존 스트림 처리"))
    if args.clear:
        res = nimda_api(session, args.url, {"action": "clear_all"})
        print(ok("  전체 삭제 완료") if res.get("ok") else warn(f"  삭제 실패: {res}"))
    else:
        print(dim("  --clear 없음 → 기존 유지"))
    print()

    # 4. 등록
    print(bold("[ 4/4 ] 스트림 등록"))
    success = 0
    for s in streams:
        res = nimda_api(session, args.url, {
            "action": "add", "time": s["time"], "league": s["league"],
            "title": s["title"], "live": s["live"],
            "live_now": "1" if s["live_now"] else "",
        })
        if res.get("ok"):
            success += 1
            tag = ok("ON AIR") if s["live_now"] else dim("UPCOMING")
            print(f"  {ok('✓')} [{tag}]  {s['title']}  {dim('CH '+s['live'])}")
        else:
            print(f"  {err('✗')} {s['title']}  {dim(str(res))}")

    print()
    total = len(streams)
    msg = ok(f"완료: {success}/{total}개") if success == total else warn(f"완료: {success}/{total}개")
    print(f"  {msg}")
    print()
    return success > 0

# ─────────────────────────────────────────────
#  메인
# ─────────────────────────────────────────────
def main():
    if not HAS_CRYPTO:
        print(warn("경고: pycryptodome 없음 → pip install pycryptodome\n"))

    p = argparse.ArgumentParser(description="sgtpapas → nimda.php 스트림 동기화")
    p.add_argument("--url",     default=DEFAULT_NIMDA_URL)
    p.add_argument("--pw",      default=DEFAULT_PASSWORD)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--clear",   action="store_true")
    p.add_argument("--json",    action="store_true")
    p.add_argument("--watch",   type=int, metavar="초",
                   default=None,
                   help="N초마다 반복 (미지정 시 SYNC_INTERVAL 환경변수 사용)")
    args = p.parse_args()

    # Render: 환경변수 SYNC_INTERVAL 이 있으면 --watch 없어도 루프 실행
    # 로컬 1회 실행: --watch 미지정 + SYNC_INTERVAL 없으면 1회만
    interval = args.watch if args.watch is not None else (
        SYNC_INTERVAL if os.getenv("RENDER") or os.getenv("SYNC_INTERVAL") else None
    )

    # --clear 없어도 Render 환경에선 자동으로 clear
    if os.getenv("RENDER") and not args.dry_run:
        args.clear = True

    if interval:
        print(bold(f"자동 반복 모드: {interval}초마다  (Ctrl+C 중단)"))
        print(dim(f"  NIMDA_URL: {args.url}"))
        print()
        count = 0
        while True:
            count += 1
            print(bold(f"\n── #{count}  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ──"))
            run_sync(args)
            print(dim(f"  {interval}초 대기..."))
            try:
                time_mod.sleep(interval)
            except KeyboardInterrupt:
                print(warn("\n중단."))
                sys.exit(0)
    else:
        result = run_sync(args)
        sys.exit(0 if result else 1)

if __name__ == "__main__":
    main()