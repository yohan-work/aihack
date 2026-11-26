"""원본 광고 패킷 수집: python rawcap.py 초 출력파일"""
import asyncio, json, sys, time
from bleak import BleakScanner
async def main(sec, path):
    f = open(path, "w")
    def cb(dev, adv):
        f.write(json.dumps({"t": round(time.time(), 2), "addr": dev.address,
            "name": adv.local_name or dev.name or "", "rssi": adv.rssi, "tx": adv.tx_power,
            "mfr": {f"{c:04x}": bytes(v).hex() for c, v in adv.manufacturer_data.items()},
            "svc": sorted(adv.service_uuids),
            "svc_data": {u: bytes(v).hex() for u, v in adv.service_data.items()}}, ensure_ascii=False) + "\n")
    async with BleakScanner(cb):
        await asyncio.sleep(sec)
asyncio.run(main(float(sys.argv[1]), sys.argv[2]))
