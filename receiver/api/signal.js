// 신호 수신: 스캐너·시험 페이지·안경 앱 등 어디서든 POST(JSON) 또는 GET(쿼리)으로 전송.
//   type      glasses | question | canary | 자유
//   device    기기 이름 (예: Glasses_7752, Ray-Ban Meta)
//   model     추정 모델 (예: Rokid, Meta)
//   seat/user 좌석·응시자 식별자
//   question  안경/AI가 던진 질문 텍스트
//   rssi, dist, source, extra(객체)
import { push } from '../lib/store.js';
import { cors, newEvent, num, str } from '../lib/event.js';

export default async function handler(req, res) {
  cors(res);
  if (req.method === 'OPTIONS') return res.status(204).end();
  if (req.method !== 'POST' && req.method !== 'GET') return res.status(405).json({ ok: false });

  let b = req.method === 'POST' ? req.body : req.query;
  if (typeof b === 'string') {
    try { b = JSON.parse(b); } catch { b = { question: b }; }
  }
  b ||= {};

  const extra = b.extra && typeof b.extra === 'object' ? str(JSON.stringify(b.extra), 8000) : str(b.extra);
  const ev = newEvent({
    type: str(b.type, 40) || 'signal',
    device: str(b.device, 200),
    model: str(b.model, 200),
    seat: str(b.seat, 100),
    user: str(b.user, 100),
    question: str(b.question ?? b.q ?? b.prompt ?? b.text),
    answer: str(b.answer),
    rssi: num(b.rssi),
    dist: num(b.dist),
    source: str(b.source, 100),
    extra,
  }, req);

  await push(ev);
  res.status(200).json({ ok: true, id: ev.id });
}
