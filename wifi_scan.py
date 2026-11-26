#!/usr/bin/env python3
"""Wi-Fi 모니터 모드로 주변 기기의 MAC 주소를 수집하고 제조사 접두어(OUI)로 안경을 찾는다.

  sudo .venv/bin/python wifi_scan.py          # 관리자 권한 필요, 실행 중에는 Wi-Fi 연결이 끊김

결과는 wifi.json 에 2초마다 저장되고 web.py 화면에 함께 표시된다.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "wifi.json"
IFACE = "en0"
CHANNELS = [1, 6, 11, 36, 40, 44, 48, 149, 153, 157, 161]
# 제조사명 키워드 -> 분류
GLASSES_VENDOR = ["meta platforms", "luxottica", "lingban", "rokid", "even realities",
                  "rayneo", "nreal", "xreal", "vuzix", "thunderbird"]
OTHER_VENDOR = {"gopro": "카메라", "sz dji": "카메라", "arashi vision": "카메라", "insta360": "카메라"}


def load_oui():
    exact, masked = {}, []
    for line in (HERE / "manuf.txt").read_text(errors="ignore").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        prefix = parts[0].strip()
        name = (parts[2] if len(parts) > 2 else parts[1]).strip()
        if "/" in prefix:
            mac, bits = prefix.split("/")
            masked.append((mac.replace(":", "").lower()[: int(bits) // 4], name))
        else:
            exact[prefix.replace(":", "").lower()] = name
    return exact, masked


EXACT, MASKED = load_oui()


def vendor_of(mac):
    h = mac.replace(":", "")
    if h[1] in "26ae":
        return "(랜덤 주소)"
    for prefix, name in MASKED:
        if h.startswith(prefix):
            return name
    return EXACT.get(h[:6], "(미등록)")


def classify(vendor):
    low = vendor.lower()
    if any(k in low for k in GLASSES_VENDOR):
        return "glasses", "MAC 제조사 접두어"
    for k, v in OTHER_VENDOR.items():
        if k in low:
            return "other", v
    return "benign", ""


MAC = r"([0-9a-f]{2}(?::[0-9a-f]{2}){5})"
RE_TX = re.compile(r"\b(?:SA|TA):" + MAC)
RE_SIG = re.compile(r"(-\d+)dBm signal")
RE_SSID = re.compile(r"(?:Beacon|Probe Response) \(([^)]*)\)")
RE_FREQ = re.compile(r"(\d{4}) MHz")


def parse(line):
    """tcpdump 한 줄 -> (송신 MAC, RSSI, SSID, 주파수) 또는 None"""
    tx, sig = RE_TX.search(line), RE_SIG.search(line)
    if not tx or not sig:
        return None
    ssid, freq = RE_SSID.search(line), RE_FREQ.search(line)
    return tx.group(1), int(sig.group(1)), ssid.group(1) if ssid else "", int(freq.group(1)) if freq else 0


def hop():
    """채널을 돌아가며 듣는다. 실패하면 현재 채널만 듣는다."""
    try:
        import CoreWLAN
        iface = CoreWLAN.CWWiFiClient.sharedWiFiClient().interface()
        chans = {c.channelNumber(): c for c in iface.supportedWLANChannels()}
    except Exception as e:
        print(f"채널 순환 불가({e}) — 현재 채널만 수집합니다.", file=sys.stderr)
        return
    while True:
        for n in CHANNELS:
            if n in chans:
                iface.setWLANChannel_error_(chans[n], None)
                time.sleep(0.7)


def main():
    if os.geteuid() != 0:
        raise SystemExit("관리자 권한이 필요합니다:  sudo .venv/bin/python wifi_scan.py")
    devs = {}
    proc = subprocess.Popen(["tcpdump", "-I", "-i", IFACE, "-e", "-n", "-l", "-s", "256"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="ignore")
    threading.Thread(target=hop, daemon=True).start()
    print("Wi-Fi 수집 중… Ctrl+C 로 종료")
    last_write = 0
    try:
        for line in proc.stdout:
            p = parse(line)
            if p:
                mac, rssi, ssid, freq = p
                d = devs.setdefault(mac, {"mac": mac, "vendor": vendor_of(mac), "ssid": "", "count": 0})
                d["rssi"] = rssi if "rssi" not in d else round(0.6 * d["rssi"] + 0.4 * rssi)
                d["ssid"] = ssid or d["ssid"]
                d["freq"], d["last"] = freq, time.time()
                d["count"] += 1
            now = time.time()
            if now - last_write > 2:
                last_write = now
                rows = []
                for d in devs.values():
                    if now - d["last"] < 120:
                        cat, why = classify(d["vendor"])
                        rows.append({**d, "cat": cat, "why": why})
                OUT.write_text(json.dumps({"t": now, "devices": rows}, ensure_ascii=False))
                hits = [r for r in rows if r["cat"] == "glasses"]
                print(f"\r기기 {len(rows)}개 · 안경 제조사 {len(hits)}개 "
                      + " ".join(f"[{h['mac']} {h['vendor'][:16]} {h['rssi']}dBm]" for h in hits[:4]),
                      end="", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
