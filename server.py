#!/usr/bin/env python3
"""
server.py — Render 무료 Web Service 용 래퍼
──────────────────────────────────────────
Render 무료 플랜은 Web Service만 무료.
HTTP 서버를 띄워서 Render를 속이고,
백그라운드 스레드에서 stream_sync 루프를 돌림.

상태 확인: https://your-app.onrender.com/
수동 실행: https://your-app.onrender.com/run
"""

import os
import threading
import time
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

# stream_sync 모듈에서 필요한 것만 import
from stream_sync import run_sync, bold, dim, ok, err, SYNC_INTERVAL

# ── 환경변수 ──
NIMDA_URL = os.getenv("NIMDA_URL", "")
NIMDA_PW  = os.getenv("NIMDA_PW",  "")
INTERVAL  = int(os.getenv("SYNC_INTERVAL", str(SYNC_INTERVAL)))
PORT      = int(os.getenv("PORT", "10000"))  # Render가 PORT 환경변수 자동 제공

# 상태 추적
state = {
    "count":      0,
    "last_run":   None,
    "last_ok":    None,
    "last_err":   None,
    "next_run":   None,
    "running":    False,
}

# ── argparse 없이 args 객체 흉내 ──
class Args:
    url     = NIMDA_URL
    pw      = NIMDA_PW
    clear   = True
    dry_run = False
    json    = False
    watch   = None

args = Args()

# ── 동기화 루프 (백그라운드 스레드) ──
def sync_loop():
    print(bold(f"[SYNC] 시작 — {INTERVAL}초마다 동기화"))
    print(f"[SYNC] NIMDA_URL: {NIMDA_URL}")

    while True:
        state["count"]   += 1
        state["running"]  = True
        state["last_run"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        state["next_run"] = None

        print(bold(f"\n── #{state['count']}  {state['last_run']} ──"))

        try:
            result = run_sync(args)
            if result:
                state["last_ok"]  = state["last_run"]
                state["last_err"] = None
            else:
                state["last_err"] = state["last_run"]
        except Exception as e:
            state["last_err"] = f"{state['last_run']} ({e})"
            print(err(f"[SYNC] 예외 발생: {e}"))

        state["running"]  = False
        state["next_run"] = datetime.fromtimestamp(
            time.time() + INTERVAL
        ).strftime("%H:%M:%S")

        print(dim(f"[SYNC] {INTERVAL}초 대기 (다음: {state['next_run']})"))
        time.sleep(INTERVAL)

# ── HTTP 핸들러 ──
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass  # HTTP 로그 숨김

    def do_GET(self):
        if self.path == "/run":
            # 수동 즉시 실행
            threading.Thread(target=run_sync, args=(args,), daemon=True).start()
            self._respond(200, "동기화 시작됨")

        elif self.path == "/health":
            self._respond(200, "ok")

        else:
            # 상태 페이지
            body = f"""<!DOCTYPE html>
<html lang="ko">
<head><meta charset="UTF-8"><title>Stream Sync</title>
<meta http-equiv="refresh" content="30">
<style>
  body {{ font-family: monospace; background: #0d0f14; color: #ccc;
          padding: 32px; max-width: 600px; margin: 0 auto; }}
  h1   {{ color: #fff; font-size: 18px; margin-bottom: 24px; }}
  .row {{ display: flex; justify-content: space-between; padding: 8px 0;
          border-bottom: 1px solid #222; }}
  .label {{ color: #666; }}
  .ok  {{ color: #4ade80; }}
  .err {{ color: #f87171; }}
  .btn {{ display: inline-block; margin-top: 24px; background: #e8373b;
          color: #fff; padding: 10px 24px; border-radius: 6px;
          text-decoration: none; font-size: 13px; }}
</style>
</head>
<body>
<h1>Stream Sync — 상태</h1>
<div class="row"><span class="label">실행 횟수</span><span>{state['count']}회</span></div>
<div class="row"><span class="label">현재 실행 중</span><span class="{'ok' if state['running'] else 'label'}">{'실행 중...' if state['running'] else '대기'}</span></div>
<div class="row"><span class="label">마지막 실행</span><span>{state['last_run'] or '-'}</span></div>
<div class="row"><span class="label">마지막 성공</span><span class="ok">{state['last_ok'] or '-'}</span></div>
<div class="row"><span class="label">마지막 실패</span><span class="{'err' if state['last_err'] else 'label'}">{state['last_err'] or '-'}</span></div>
<div class="row"><span class="label">다음 실행</span><span>{state['next_run'] or '곧...'}</span></div>
<div class="row"><span class="label">동기화 간격</span><span>{INTERVAL}초 ({INTERVAL//60}분)</span></div>
<div class="row"><span class="label">대상</span><span>{NIMDA_URL}</span></div>
<a class="btn" href="/run">지금 즉시 실행</a>
<p style="color:#444;font-size:11px;margin-top:16px;">30초마다 자동 새로고침</p>
</body></html>"""
            self._respond(200, body, "text/html; charset=utf-8")

    def _respond(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

# ── 진입점 ──
if __name__ == "__main__":
    if not NIMDA_URL or not NIMDA_PW:
        print(err("환경변수 NIMDA_URL, NIMDA_PW 를 설정하세요."))
        import sys; sys.exit(1)

    # 백그라운드 동기화 스레드 시작
    t = threading.Thread(target=sync_loop, daemon=True)
    t.start()

    # HTTP 서버 (Render가 요구하는 포트 바인딩)
    print(f"[HTTP] 포트 {PORT} 에서 대기 중...")
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()