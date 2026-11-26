#!/usr/bin/env python3
"""로컬 스캐너(web.py)가 잡은 안경을 공개 수신 서버로 전송.

  .venv/bin/python web.py &
  .venv/bin/python signal_forward.py --url https://<배포주소> --seat A-12

같은 기기는 --every 초마다 한 번만 다시 보냅니다(RSSI 갱신용).
"""
import argparse
import json
import time
import urllib.request


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)


def post(url, data):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="수신 서버 주소 (예: https://receiver-xxx.vercel.app)")
    ap.add_argument("--local", default="http://localhost:8000/api", help="web.py API 주소")
    ap.add_argument("--seat", help="이 스캐너가 놓인 좌석/구역")
    ap.add_argument("--every", type=float, default=30, help="같은 기기 재전송 간격(초)")
    ap.add_argument("--types", default="glasses", help="보낼 분류 (쉼표 구분: glasses,unknown,other)")
    args = ap.parse_args()

    target = args.url.rstrip("/") + "/api/signal"
    cats = set(args.types.split(","))
    sent = {}
    print(f"{args.local} → {target}")
    while True:
        try:
            rows = get(args.local)["devices"]
        except Exception as e:
            print("로컬 스캐너 응답 없음:", e)
            time.sleep(3)
            continue
        now = time.time()
        for d in rows:
            if d["cat"] not in cats or now - sent.get(d["id"], 0) < args.every:
                continue
            payload = {
                "type": "glasses" if d["cat"] == "glasses" else d["cat"],
                "device": d["name"] or d["id"][:8],
                "model": d.get("model") or d["vendor"],
                "seat": args.seat, "rssi": d["rssi"], "dist": d["dist"],
                "source": "ble-scanner",
                "extra": {"addr": d["id"], "services": d["services"], "why": d["why"]},
            }
            try:
                post(target, payload)
                sent[d["id"]] = now
                print(time.strftime("%H:%M:%S"), "전송", payload["device"], payload["model"], d["rssi"])
            except Exception as e:
                print("전송 실패:", e)
        time.sleep(2)


if __name__ == "__main__":
    main()
