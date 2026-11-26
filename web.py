#!/usr/bin/env python3
"""BLE 안경 스캐너 웹 화면 (레이더 + 목록).
실행: .venv/bin/python web.py  →  http://localhost:8000

탐지 방식 두 가지를 겹쳐 씁니다.
  1) 시그니처: 알려진 안경의 제조사 ID / 서비스 UUID / 이름 (glasses_scan.py 상단 규칙)
  2) 환경 학습: 시작 후 LEARN_SEC 초 동안 그 장소에 원래 있던 기기 유형을 학습하고,
     이후 처음 보는 유형의 기기가 가까이 나타나면 '미확인'으로 표시.
     → 규칙에 없는 안경·초소형 카메라도, 장소가 바뀌어도 잡을 수 있음.
"""
import asyncio
import collections
import json
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bleak import BleakScanner

from glasses_scan import Dev

PORT = 8000
TTL = 60            # 초: 이 시간 동안 안 보이면 목록에서 제거
TTL_GLASSES = 180   # 안경은 광고가 드물어(수십 초에 1회) 더 오래 유지
LEARN_SEC = 20      # 초: 환경 학습 시간
UNKNOWN_RSSI = -85  # 이보다 약한 미확인 기기는 무시 (옆 방/옆 층)
# 새로 들어와도 경보하지 않는 흔한 개인기기 제조사 (폰·노트북·워치·이어폰)
BENIGN_COMPANY = {0x004C, 0x0075, 0x0006, 0x00E0, 0x00C4}
# 흔한 폰 생태계 서비스 (Google Fast Pair / Nearby, Samsung 등)
BENIGN_SERVICE = {"fef3", "fcf1", "fe2c", "fd69", "fe9f", "fd6f", "feb9"}

devs = {}
trails = collections.defaultdict(lambda: collections.deque(maxlen=30))  # addr -> 거리 이력
learned = set()                 # 학습된 기기 유형(지문)
learn_until = time.time() + LEARN_SEC


def distance_m(rssi):
    """RSSI → 대략적 거리(m). 1m 기준 -59 dBm, 실내 감쇠지수 2.5 가정. 오차 큼."""
    return round(10 ** ((-59 - rssi) / 25), 2)


def model_of(d):
    """시그니처로 추정한 모델명."""
    low = d.name.lower()
    if 0x01AB in d.companies or "fd5f" in d.services:
        if "band" in low:
            return "Meta 손목밴드 (디스플레이 안경 조작용)"
        return "Meta 안경 (Ray-Ban/Oakley)"
    if "rokid" in low or low.startswith(("glasses_", "glass_", "glasses-")) or {"9100", "9a01"} & d.services:
        return "Rokid 추정"
    if "even g" in low:
        return "Even Realities"
    return ""


def classify(d):
    """(분류, 사유) — glasses / unknown / other / benign"""
    score, why = d.verdict()
    if score >= 2:
        return "glasses", why
    if score == 1:
        return "other", why
    if (time.time() >= learn_until and d.fingerprint() not in learned
            and not (BENIGN_COMPANY & set(d.companies)) and not (BENIGN_SERVICE & d.services)
            and d.count >= 3 and d.rssi >= UNKNOWN_RSSI):
        return "unknown", "학습 후 새로 나타남"
    return "benign", ""


def wifi_rows(now):
    """wifi_scan.py 가 저장한 Wi-Fi 기기(MAC 제조사 접두어 기준)를 같은 형식으로 합친다."""
    try:
        data = json.loads((Path(__file__).parent / "wifi.json").read_text())
    except (OSError, ValueError):
        return []
    if now - data.get("t", 0) > 15:
        return []
    rows = []
    for w in data["devices"]:
        rows.append({
            "id": "wifi-" + w["mac"], "name": f"Wi-Fi {w['mac']}" + (f" · SSID {w['ssid']}" if w["ssid"] else ""),
            "model": w["vendor"] if w["cat"] == "glasses" else "", "vendor": w["vendor"],
            "services": f"{w.get('freq', 0)}MHz", "rssi": w["rssi"], "dist": distance_m(w["rssi"]),
            "age": round(now - w["last"], 1), "cat": w["cat"], "why": w["why"], "trail": [],
        })
    return rows


def snapshot():
    now = time.time()
    rows = []
    for d in list(devs.values()):
        if d.rssi is None:
            continue
        cat, why = classify(d)
        if now - d.last > (TTL_GLASSES if cat == "glasses" else TTL):
            continue
        rows.append({
            "id": d.addr, "name": d.name, "model": model_of(d) if cat == "glasses" else "", "vendor": d.vendor(),
            "services": ",".join(sorted(d.services)), "rssi": round(d.rssi),
            "dist": distance_m(d.rssi), "age": round(now - d.last, 1),
            "cat": cat, "why": why,
            "trail": list(trails[d.addr]) if cat != "benign" else [],
        })
    rows += wifi_rows(now)
    order = {"glasses": 0, "unknown": 1, "other": 2, "benign": 3}
    rows.sort(key=lambda r: (order[r["cat"]], -r["rssi"]))
    return {"devices": rows, "learning": max(0, round(learn_until - now)), "learned": len(learned)}


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api"):
            self._send(json.dumps(snapshot(), ensure_ascii=False).encode(), "application/json")
        else:
            self._send(PAGE.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        global learn_until
        if self.path.startswith("/learn"):
            learned.clear()
            learn_until = time.time() + LEARN_SEC
        self._send(b"{}", "application/json")

    def log_message(self, *a):
        pass


async def scan():
    def on_adv(device, adv):
        d = devs.setdefault(device.address, Dev(device.address))
        d.update(adv.local_name or device.name or "", adv)
        if time.time() < learn_until:
            learned.add(d.fingerprint())

    async with BleakScanner(on_adv):
        while True:
            await asyncio.sleep(1)
            now = time.time()
            for addr, d in list(devs.items()):
                if d.last < now - TTL_GLASSES * 2:
                    devs.pop(addr, None)
                    trails.pop(addr, None)
                elif d.rssi is not None and now - d.last < 3:
                    trails[addr].append(distance_m(d.rssi))


PAGE = r"""<!doctype html>
<html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI 안경 레이더</title>
<style>
  :root { --bg:#0b0f14; --card:#151b23; --line:#263040; --text:#e8ecf1; --dim:#8492a6;
          --red:#ff5a5a; --org:#ff9f43; --yel:#f1c84b; --grn:#3ddc84; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font:15px/1.5 -apple-system,"Apple SD Gothic Neo",sans-serif; }
  main { max-width:1100px; margin:0 auto; padding:20px 16px; }
  header { display:flex; align-items:center; gap:14px; flex-wrap:wrap; margin-bottom:16px; }
  h1 { font-size:20px; margin:0; }
  .count { font-size:46px; font-weight:700; color:var(--red); line-height:1; min-width:1ch; }
  .count.zero { color:var(--grn); }
  .sub { color:var(--dim); font-size:13px; }
  .grow { flex:1; min-width:200px; }
  button { background:var(--card); color:var(--text); border:1px solid var(--line);
           border-radius:6px; padding:7px 12px; font:inherit; font-size:13px; cursor:pointer; }
  button:hover { border-color:var(--dim); }
  label { color:var(--dim); font-size:13px; cursor:pointer; user-select:none; }
  .wrap { display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,1fr); gap:16px; align-items:start; }
  .radar { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px; }
  canvas { width:100%; aspect-ratio:1; display:block; }
  .legend { display:flex; gap:14px; flex-wrap:wrap; color:var(--dim); font-size:12px; padding:6px 4px 2px; }
  .legend i { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; }
  .note { color:var(--dim); font-size:12px; padding:2px 4px; }
  .row { display:grid; grid-template-columns:54px 1fr auto; gap:10px; align-items:center;
         background:var(--card); border:1px solid var(--line); border-left:4px solid var(--line);
         border-radius:8px; padding:10px 12px; margin-bottom:8px; }
  .row.glasses { border-left-color:var(--red); } .row.unknown { border-left-color:var(--org); }
  .row.other { border-left-color:var(--yel); }
  .tag { font-weight:700; font-size:13px; }
  .glasses .tag { color:var(--red); } .unknown .tag { color:var(--org); } .other .tag { color:var(--yel); }
  .name { font-weight:600; overflow-wrap:anywhere; }
  .meta { color:var(--dim); font-size:12px; font-family:ui-monospace,Menlo,monospace; overflow-wrap:anywhere; }
  .rssi { text-align:right; font-variant-numeric:tabular-nums; font-size:12px; color:var(--dim); white-space:nowrap; }
  .rssi b { color:var(--text); font-size:17px; }
  .empty { color:var(--dim); text-align:center; padding:40px 0; }
  @media (max-width:760px) { .wrap { grid-template-columns:1fr; } }
</style>
<main>
  <header>
    <div class="count zero" id="count">0</div>
    <div class="grow">
      <h1>AI 안경 레이더</h1>
      <div class="sub" id="sub">스캔 중…</div>
    </div>
    <label><input type="checkbox" id="all"> 일반 기기도 표시</label>
    <button id="learn">환경 다시 학습</button>
  </header>
  <div class="wrap">
    <div class="radar">
      <canvas id="cv"></canvas>
      <div class="legend">
        <span><i style="background:var(--red)"></i>안경</span>
        <span><i style="background:var(--org)"></i>미확인 (새로 나타남)</span>
        <span><i style="background:var(--yel)"></i>카메라·기타</span>
        <span><i style="background:#4a5a70"></i>일반 기기</span>
      </div>
      <div class="note">중심이 이 노트북입니다. 중심에서의 거리만 실제 추정값이고, 각도는 기기 구분용이며 실제 방향이 아닙니다.</div>
    </div>
    <div id="list"></div>
  </div>
</main>
<script>
const COLOR = {glasses:'#ff5a5a', unknown:'#ff9f43', other:'#f1c84b', benign:'#4a5a70'};
const TAG = {glasses:'안경', unknown:'미확인', other:'', benign:''};
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const cv = document.getElementById('cv'), ctx = cv.getContext('2d');
const allBox = document.getElementById('all');
let devices = [], pos = {};            // pos: id -> 화면에 그리는 현재 거리(부드럽게 이동)
const RMIN = 0.3, RMAX = 30, RINGS = [1, 3, 10, 30];

const angleOf = id => { let h = 2166136261; for (const c of id) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
                        return ((h >>> 0) % 3600) / 3600 * Math.PI * 2; };
const rad = (d, R) => R * (Math.log10(Math.min(RMAX, Math.max(RMIN, d))) - Math.log10(RMIN))
                        / (Math.log10(RMAX) - Math.log10(RMIN));

function draw(t) {
  const dpr = window.devicePixelRatio || 1, size = cv.clientWidth;
  if (cv.width !== size * dpr) { cv.width = cv.height = size * dpr; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, size, size);
  const cx = size / 2, cy = size / 2, R = size / 2 - 22;

  // 격자
  ctx.strokeStyle = 'rgba(61,220,132,.22)'; ctx.fillStyle = 'rgba(61,220,132,.6)';
  ctx.font = '11px ui-monospace,Menlo,monospace'; ctx.lineWidth = 1;
  for (const m of RINGS) {
    ctx.beginPath(); ctx.arc(cx, cy, rad(m, R), 0, Math.PI * 2); ctx.stroke();
    ctx.fillText(m + 'm', cx + 4, cy - rad(m, R) + 13);
  }
  for (let a = 0; a < 6; a++) {
    ctx.beginPath(); ctx.moveTo(cx, cy);
    ctx.lineTo(cx + R * Math.cos(a * Math.PI / 3), cy + R * Math.sin(a * Math.PI / 3)); ctx.stroke();
  }
  // 회전 스윕
  const sweep = (t / 3000) % 1 * Math.PI * 2;
  const g = ctx.createConicGradient(sweep, cx, cy);
  g.addColorStop(0, 'rgba(61,220,132,0)'); g.addColorStop(0.85, 'rgba(61,220,132,0)');
  g.addColorStop(1, 'rgba(61,220,132,.28)');
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#3ddc84'; ctx.beginPath(); ctx.arc(cx, cy, 4, 0, Math.PI * 2); ctx.fill();

  // 기기
  const shown = devices.filter(d => d.cat !== 'benign' || allBox.checked);
  for (const d of shown.slice().reverse()) {          // 안경을 맨 위에 그림
    const a = angleOf(d.id), target = rad(d.dist, R);
    const r = pos[d.id] = pos[d.id] === undefined ? target : pos[d.id] + (target - pos[d.id]) * 0.08;
    const x = cx + r * Math.cos(a), y = cy + r * Math.sin(a), col = COLOR[d.cat];
    const fade = Math.max(0.3, 1 - d.age / (d.cat === 'glasses' ? 180 : 60));
    ctx.globalAlpha = fade;
    if (d.cat === 'benign') {
      ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, 2.2, 0, Math.PI * 2); ctx.fill();
    } else {
      // 거리 이력: 가까워지거나 멀어진 궤적
      if (d.trail.length > 1) {
        const rs = d.trail.map(v => rad(v, R));
        ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.globalAlpha = fade * 0.35;
        ctx.beginPath(); ctx.moveTo(cx + Math.min(...rs) * Math.cos(a), cy + Math.min(...rs) * Math.sin(a));
        ctx.lineTo(cx + Math.max(...rs) * Math.cos(a), cy + Math.max(...rs) * Math.sin(a)); ctx.stroke();
        ctx.globalAlpha = fade;
      }
      if (d.age < 2) {                                 // 방금 신호가 잡힌 기기는 맥동
        const p = (t % 1200) / 1200;
        ctx.strokeStyle = col; ctx.lineWidth = 1.5; ctx.globalAlpha = (1 - p) * 0.8;
        ctx.beginPath(); ctx.arc(x, y, 6 + p * 16, 0, Math.PI * 2); ctx.stroke();
        ctx.globalAlpha = fade;
      }
      ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, d.cat === 'other' ? 4.5 : 6.5, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#e8ecf1'; ctx.font = '11px -apple-system,sans-serif';
      const label = (d.model || d.name || d.vendor) + ' ' + d.dist.toFixed(1) + 'm';
      const w = ctx.measureText(label).width;
      ctx.fillText(label, x + 10 + w > size ? x - 10 - w : x + 10, y + 4);
    }
    ctx.globalAlpha = 1;
  }
  requestAnimationFrame(draw);
}

async function tick() {
  const sub = document.getElementById('sub');
  try {
    const d = await (await fetch('/api')).json();
    devices = d.devices;
    for (const id of Object.keys(pos)) if (!devices.some(x => x.id === id)) delete pos[id];
    const n = devices.filter(x => x.cat === 'glasses').length;
    const u = devices.filter(x => x.cat === 'unknown').length;
    const c = document.getElementById('count');
    c.textContent = n; c.className = 'count' + (n ? '' : ' zero');
    sub.textContent = d.learning > 0
      ? `환경 학습 중… ${d.learning}초 남음 (이 동안 보이는 기기는 원래 있던 것으로 간주)`
      : `안경 ${n} · 미확인 ${u} · 주변 기기 ${devices.length} · 학습된 유형 ${d.learned}`;
    const rows = devices.filter(x => x.cat !== 'benign' || allBox.checked);
    document.getElementById('list').innerHTML = rows.length ? rows.map(x => `
      <div class="row ${x.cat}">
        <div class="tag">${esc(TAG[x.cat] || (x.cat === 'other' ? x.why : ''))}</div>
        <div>
          <div class="name">${esc([x.model, x.name].filter(Boolean).join(' · ') || '(이름 없음)')}</div>
          <div class="meta">${esc(x.vendor)} · 서비스 ${esc(x.services || '-')}${x.cat === 'glasses' || x.cat === 'unknown' ? ' · ' + esc(x.why) : ''} · ${Math.round(x.age)}초 전</div>
        </div>
        <div class="rssi"><b>${x.dist.toFixed(1)}</b> m<br>${x.rssi} dBm</div>
      </div>`).join('') : '<div class="empty">의심 기기 없음</div>';
  } catch (e) { sub.textContent = '서버 연결 끊김'; }
}
document.getElementById('learn').onclick = () => fetch('/learn', {method:'POST'}).then(tick);
tick(); setInterval(tick, 1000); requestAnimationFrame(draw);
</script>
</html>
"""


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"http://localhost:{PORT}")
    try:
        asyncio.run(scan())
    except KeyboardInterrupt:
        pass
