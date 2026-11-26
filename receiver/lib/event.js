import crypto from 'node:crypto';

export const str = (v, n = 4000) => (v == null || v === '' ? null : String(v).slice(0, n));
export const num = (v) => (v == null || v === '' || Number.isNaN(Number(v)) ? null : Number(v));

function dec(v) {
  try { return v ? decodeURIComponent(v) : null; } catch { return v; }
}

// 요청자(안경/AI 에이전트/스캐너)의 네트워크 정보
export function requester(req) {
  const h = req.headers;
  return {
    ip: (h['x-forwarded-for'] || '').split(',')[0].trim() || h['x-real-ip'] || null,
    ua: str(h['user-agent'], 500),
    country: h['x-vercel-ip-country'] || null,
    city: dec(h['x-vercel-ip-city']),
    referer: str(h.referer, 500),
    lang: str(h['accept-language'], 100),
  };
}

export function newEvent(fields, req) {
  return { id: crypto.randomUUID(), ts: new Date().toISOString(), ...fields, net: requester(req) };
}

export function cors(res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,POST,DELETE,OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
  res.setHeader('Cache-Control', 'no-store');
}
