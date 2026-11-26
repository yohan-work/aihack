#!/usr/bin/env python3
"""주변 BLE 기기를 실시간 스캔해 AI 안경 의심 기기를 띄우는 PoC.

사용법
  python glasses_scan.py                      # 실시간 스캔
  python glasses_scan.py --save-baseline 20   # 20초 스캔해 현재 기기를 기준선으로 저장
  python glasses_scan.py --baseline           # 기준선에 없던 기기를 NEW로 표시
  python glasses_scan.py --near -65           # RSSI -65 dBm 이상(가까운 기기)만 표시
  python glasses_scan.py --only               # 의심 기기만 표시
  python glasses_scan.py --log adv.jsonl      # 모든 광고 패킷 기록(지문 수집용)
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

from bleak import BleakScanner

BASELINE_FILE = Path(__file__).with_name("baseline.json")

# 블루투스 SIG 회사 ID (제조사 데이터 앞 2바이트)
COMPANY = {
    0x004C: "Apple", 0x0075: "Samsung", 0x0006: "Microsoft", 0x00E0: "Google",
    0x01AB: "Meta", 0x009E: "Bose", 0x012D: "Sony", 0x038F: "Xiaomi",
    0x027D: "Huawei", 0x0087: "Garmin", 0x0157: "Huami", 0x000A: "Qualcomm",
    0x08AA: "DJI", 0x00C4: "LG",
}
# 안경 의심 규칙 — 현장 실물로 확인한 값을 여기에 추가하세요
GLASSES_COMPANY = {0x01AB}                       # Meta
GLASSES_SERVICE = {"fd5f", "9100", "9a01"}               # fd5f: Meta 계열, 9100: "Glasses_xxxx" 기기 (현장 스캔에서 확인)
# 안경은 아니지만 감독관이 알아야 할 기기: 이름 키워드 -> 표시
OTHER_NAME = {
    "osmo": "카메라", "gopro": "카메라", "insta360": "카메라", "ilce": "카메라",
    "cam": "카메라", "flipper": "해킹툴", "open earbuds": "오픈이어", "openrun": "오픈이어",
    "shokz": "오픈이어", "plaud": "녹음기",
}
GLASSES_NAME = [
    "ray-ban", "rayban", "rb meta", "meta", "oakley", "even g1", "even g2",
    "rokid", "xreal", "rayneo", "inmo", "vuzix", "solos", "airgo", "frame",
    "halo", "looktech", "glass", "brilliant", "thunderbird",
]

RED, YEL, DIM, BOLD, RST = "\033[91m", "\033[93m", "\033[2m", "\033[1m", "\033[0m"


def short_uuid(u: str) -> str:
    u = u.lower()
    if u.startswith("0000") and u.endswith("-0000-1000-8000-00805f9b34fb"):
        return u[4:8]
    return u[:8]


class Dev:
    def __init__(self, addr):
        self.addr = addr
        self.name = ""
        self.companies = {}      # id -> 최근 페이로드 hex
        self.services = set()
        self.rssi = None         # 지수이동평균
        self.first = time.time()
        self.last = self.first
        self.count = 0

    def update(self, name, adv):
        now = time.time()
        if name:
            self.name = "".join(ch for ch in name if ch.isprintable())
        for cid, data in adv.manufacturer_data.items():
            self.companies[cid] = bytes(data).hex()
        self.services |= {short_uuid(u) for u in adv.service_uuids}
        self.services |= {short_uuid(u) for u in adv.service_data}
        r = adv.rssi
        self.rssi = r if self.rssi is None else 0.6 * self.rssi + 0.4 * r
        self.last = now
        self.count += 1

    def interval_ms(self):
        if self.count < 2:
            return 0
        return (self.last - self.first) / (self.count - 1) * 1000

    def fingerprint(self):
        return "|".join([
            self.name,
            ",".join(f"{c:04x}" for c in sorted(self.companies)),
            ",".join(sorted(self.services)),
        ])

    def verdict(self):
        """(점수, 사유) — 2 이상이면 안경 의심."""
        score, why = 0, []
        low = self.name.lower()
        hit = next((k for k in GLASSES_NAME if k in low), None)
        if hit:
            score += 2
            why.append(f"이름:{hit}")
        if GLASSES_COMPANY & set(self.companies):
            score += 2
            why.append("제조사")
        if GLASSES_SERVICE & self.services:
            score += 2
            why.append("서비스")
        if not score:
            other = next((v for k, v in OTHER_NAME.items() if k in low), None)
            if other:
                return 1, other
        return score, ",".join(why)

    def vendor(self):
        return ",".join(COMPANY.get(c, f"0x{c:04X}") for c in sorted(self.companies)) or "-"


def bar(rssi):
    n = max(0, min(10, int((rssi + 100) / 6)))
    return "█" * n + "·" * (10 - n)


def render(devs, args, baseline):
    now = time.time()
    rows = []
    for d in devs.values():
        if d.rssi is None or d.rssi < args.near:
            continue
        score, why = d.verdict()
        # Rokid는 광고가 15~40초에 1회라 일반 ttl(10초)로는 금방 사라짐 → 안경은 180초 유지
        if now - d.last > (max(args.ttl, 180) if score >= 2 else args.ttl):
            continue
        new = baseline is not None and d.addr not in baseline["addrs"] \
            and d.fingerprint() not in baseline["fps"]
        if args.only and not (score or new):
            continue
        rows.append((score, new, d, why))
    rows.sort(key=lambda r: (-r[0], -r[1], -r[2].rssi))

    out = ["\033[H\033[J" + BOLD + f"BLE 안경 스캐너  기기 {len(rows)}개"
           + (f"  (기준선 {len(baseline['addrs'])}개 제외 표시)" if baseline else "")
           + "   Ctrl+C 종료" + RST,
           f"{'판정':<6}{'RSSI':>5} {'세기':<10} {'이름':<24}{'제조사':<12}"
           f"{'서비스':<14}{'주기ms':>6} {'페이로드':<18}사유"]
    for score, new, d, why in rows[: args.rows]:
        tag = "안경?" if score >= 2 else (why if score == 1 else ("NEW" if new else ""))
        color = RED if score >= 2 else (YEL if new or score == 1 else DIM)
        payload = next(iter(d.companies.values()), "")[:16]
        out.append(
            f"{color}{tag:<6}{d.rssi:>5.0f} {bar(d.rssi)} {(d.name or '(이름없음)')[:22]:<24}"
            f"{d.vendor()[:11]:<12}{','.join(sorted(d.services))[:13]:<14}"
            f"{d.interval_ms():>6.0f} {payload:<18}{why if score >= 2 else ''}{' NEW' if new and score >= 2 else ''}{RST}")
    print("\n".join(out), flush=True)


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--save-baseline", type=float, metavar="초", help="N초 스캔 후 기준선 저장")
    ap.add_argument("--baseline", action="store_true", help="기준선에 없던 기기를 NEW로 표시")
    ap.add_argument("--near", type=float, default=-100, help="이 RSSI 이상만 표시")
    ap.add_argument("--ttl", type=float, default=10, help="N초간 안 보이면 목록에서 제거")
    ap.add_argument("--rows", type=int, default=35, help="표시할 최대 행 수")
    ap.add_argument("--only", action="store_true", help="의심·NEW 기기만 표시")
    ap.add_argument("--log", help="광고 패킷을 JSONL로 기록할 파일")
    args = ap.parse_args()

    devs = {}
    logf = open(args.log, "a") if args.log else None

    def on_adv(device, adv):
        d = devs.setdefault(device.address, Dev(device.address))
        d.update(adv.local_name or device.name or "", adv)
        if logf:
            logf.write(json.dumps({
                "t": round(time.time(), 3), "addr": device.address, "name": d.name,
                "rssi": adv.rssi,
                "mfr": {f"{c:04x}": bytes(v).hex() for c, v in adv.manufacturer_data.items()},
                "svc": sorted(short_uuid(u) for u in adv.service_uuids),
                "svc_data": {short_uuid(u): bytes(v).hex() for u, v in adv.service_data.items()},
            }, ensure_ascii=False) + "\n")

    baseline = None
    if args.baseline:
        if not BASELINE_FILE.exists():
            raise SystemExit("기준선 파일이 없습니다. 먼저 --save-baseline 20 을 실행하세요.")
        baseline = json.loads(BASELINE_FILE.read_text())
        baseline = {"addrs": set(baseline["addrs"]), "fps": set(baseline["fps"])}

    async with BleakScanner(on_adv):
        if args.save_baseline:
            print(f"{args.save_baseline:.0f}초간 기준선 수집 중...")
            await asyncio.sleep(args.save_baseline)
            BASELINE_FILE.write_text(json.dumps({
                "addrs": sorted(devs),
                "fps": sorted({d.fingerprint() for d in devs.values()}),
            }, ensure_ascii=False, indent=1))
            print(f"기준선 저장: 기기 {len(devs)}개 → {BASELINE_FILE}")
            return
        while True:
            render(devs, args, baseline)
            if logf:
                logf.flush()
            await asyncio.sleep(1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
