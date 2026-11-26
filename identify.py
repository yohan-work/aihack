#!/usr/bin/env python3
"""특정 기기의 고유 BLE 값을 찾아내는 도구 (끄고 → 켜고 차이 비교).

  .venv/bin/python identify.py

1단계: 대상 기기를 끄거나 케이스에 넣은 상태로 20초 스캔
2단계: 대상 기기를 켜서 노트북 바로 옆에 두고 20초 스캔
→ 2단계에만 나타난 강한 신호의 기기 유형과 고유 값(제조사 ID, 서비스 UUID, 이름)을 출력
"""
import asyncio
import time

from bleak import BleakScanner

from glasses_scan import Dev

SEC = 20


async def capture(sec):
    devs = {}

    def cb(device, adv):
        d = devs.setdefault(device.address, Dev(device.address))
        d.update(adv.local_name or device.name or "", adv)

    async with BleakScanner(cb):
        for left in range(int(sec), 0, -1):
            print(f"\r  스캔 중… {left:2d}초 ", end="", flush=True)
            await asyncio.sleep(1)
    print()
    return devs


def main():
    input("1단계: 대상 기기를 끄거나 케이스에 넣고 Enter ▶ ")
    before = asyncio.run(capture(SEC))
    seen = {d.fingerprint() for d in before.values()}
    input("2단계: 대상 기기를 켜서 노트북 바로 옆에 두고 Enter ▶ ")
    after = asyncio.run(capture(SEC))

    new = [d for d in after.values() if d.fingerprint() not in seen and d.rssi is not None]
    new.sort(key=lambda d: -d.rssi)
    if not new:
        print("\n새로 나타난 유형이 없습니다. 기기가 폰과 연결된 상태면 광고를 멈출 수 있으니,"
              "\n폰 블루투스를 끄고 기기를 페어링 대기 상태로 만든 뒤 다시 해 보세요.")
        return
    print(f"\n새로 나타난 기기 유형 {len(new)}개 (신호 강한 순, 맨 위가 대상일 가능성이 높음)\n")
    for d in new[:8]:
        print(f"  {d.rssi:5.0f} dBm  이름={d.name or '(없음)'}")
        print(f"            제조사ID={','.join(f'0x{c:04X}' for c in d.companies) or '-'}"
              f"  서비스={','.join(sorted(d.services)) or '-'}")
        for c, payload in d.companies.items():
            print(f"            페이로드[0x{c:04X}]={payload[:40]}")
    print("\n→ 위 값을 glasses_scan.py 상단의 GLASSES_COMPANY / GLASSES_SERVICE / GLASSES_NAME 에 추가하세요.")


if __name__ == "__main__":
    main()
