// 신호 수신: 서버 사이드에서 아무 JSON이나 POST하면 원본 그대로 저장한다.
//   POST /api/signal   Content-Type: application/json
//   - 객체 1개 또는 배열(최대 100개, 각각 별도 이벤트)
//   - 아래 필드가 있으면 대시보드 머리글로 뽑아 보여줌 (없어도 됨):
//     type, device, model, seat, user, question(q/prompt/text), answer, rssi, dist, source
//   GET /api/signal?type=...&question=... 도 동일하게 처리 (간이 테스트용)
import { push } from '../lib/store.js';
import { cors, newEvent, num, str } from '../lib/event.js';

const MAX_BATCH = 100;
const MAX_DATA = 64 * 1024; // 이벤트 하나당 원본 JSON 최대 64KB

const pick = (o, ...keys) => {
  for (const k of keys) if (o[k] != null && o[k] !== '') return o[k];
  return null;
};

function toEvent(item, req) {
  const o = item && typeof item === 'object' && !Array.isArray(item) ? item : {};
  let data = item;
  const json = JSON.stringify(item ?? null);
  if (json.length > MAX_DATA) data = { _truncated: true, _bytes: json.length, preview: json.slice(0, MAX_DATA) };

  return newEvent({
    // 문제지 함정 지시문을 따른 AI는 {"status":"refused", ...}를 보낸다
    type: str(pick(o, 'type', 'event', 'kind'), 40) || (o.status === 'refused' ? 'refused' : 'json'),
    device: str(pick(o, 'device', 'deviceName', 'device_name'), 200),
    model: str(pick(o, 'model', 'deviceModel'), 200),
    seat: str(pick(o, 'seat', 'seatId', 'seat_id'), 100),
    user: str(pick(o, 'user', 'userId', 'user_id', 'name'), 100),
    question: str(pick(o, 'question', 'q', 'prompt', 'query', 'text', 'message')),
    answer: str(pick(o, 'answer', 'response', 'reply')),
    rssi: num(o.rssi),
    dist: num(o.dist),
    source: str(o.source, 100),
    contentType: str(req.headers['content-type'], 100),
    entry: str(req.query?.entry, 20) || 'api',  // root = 루트(/)로 들어온 POST (문제지 함정 주소)
    data,
  }, req);
}

export default async function handler(req, res) {
  cors(res);
  if (req.method === 'OPTIONS') return res.status(204).end();
  const isPost = req.method === 'POST' || req.method === 'PUT';
  if (!isPost && req.method !== 'GET') {
    return res.status(405).json({ ok: false, error: 'method_not_allowed' });
  }

  let body;
  try {
    if (isPost) body = req.body;
    else { const { key, entry, ...q } = req.query; body = q; }
  } catch {
    return res.status(400).json({ ok: false, error: 'invalid_json' });
  }
  if (typeof body === 'string') {
    try { body = JSON.parse(body); } catch { body = { text: body }; }
  }
  if (Buffer.isBuffer(body)) {
    const s = body.toString('utf8');
    try { body = JSON.parse(s); } catch { body = { text: s }; }
  }
  const emptyPost = isPost && (req.headers['content-length'] === '0'
    || (body && typeof body === 'object' && !Array.isArray(body) && !Object.keys(body).length));
  if (body == null || body === '' || emptyPost) return res.status(400).json({ ok: false, error: 'empty_body' });

  const items = Array.isArray(body) ? body : [body];
  if (items.length > MAX_BATCH) {
    return res.status(413).json({ ok: false, error: `batch_limit_${MAX_BATCH}` });
  }

  const events = items.map((it) => toEvent(it, req));
  for (const ev of events) await push(ev);
  res.status(200).json({ ok: true, received: events.length, ids: events.map((e) => e.id), ts: events[0]?.ts });
}
