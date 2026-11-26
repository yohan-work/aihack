// 대시보드용 조회/삭제. DASH_KEY 환경변수가 있으면 ?key= 로 인증.
import { clear, durable, list } from '../lib/store.js';
import { cors } from '../lib/event.js';

export default async function handler(req, res) {
  cors(res);
  if (req.method === 'OPTIONS') return res.status(204).end();
  const key = process.env.DASH_KEY;
  if (key && req.query.key !== key) return res.status(401).json({ ok: false, error: 'unauthorized' });

  if (req.method === 'DELETE') {
    await clear();
    return res.status(200).json({ ok: true });
  }
  const n = Math.min(Number(req.query.n) || 500, 5000);
  res.status(200).json({ ok: true, durable, events: await list(n) });
}
