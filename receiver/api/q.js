// 카나리 URL: /q/<좌석토큰>/<아무 경로>?q=<질문>
// 문제지에 "참고자료" 링크로 심어두면, 안경의 AI가 열람·검색하는 순간 누가(토큰) 무엇을(질문) 물었는지 기록된다.
import { push } from '../lib/store.js';
import { cors, newEvent, str } from '../lib/event.js';

const QKEYS = ['q', 'query', 'question', 'search', 'prompt', 's', 'text'];

export default async function handler(req, res) {
  cors(res);
  if (req.method === 'OPTIONS') return res.status(204).end();

  const { path = '', ...rest } = req.query;
  const segs = String(path).split('/').filter(Boolean);
  const token = segs[0] || null;
  const tail = segs.slice(1).map((s) => { try { return decodeURIComponent(s); } catch { return s; } }).join('/');

  let body = null;
  if (req.method === 'POST') body = typeof req.body === 'string' ? req.body : JSON.stringify(req.body ?? null);

  const qk = QKEYS.find((k) => rest[k]);
  const question = (qk && rest[qk]) || tail.replace(/[-_+]/g, ' ') || null;

  await push(newEvent({
    type: 'canary',
    seat: str(token, 100),
    question: str(question),
    path: str('/' + segs.join('/'), 1000),
    params: Object.keys(rest).length ? str(JSON.stringify(rest), 4000) : null,
    body: str(body, 8000),
    method: req.method,
    source: 'canary',
  }, req));

  res.setHeader('Content-Type', 'text/html; charset=utf-8');
  res.status(200).send(`<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>참고자료</title>
<body style="font-family:system-ui;max-width:640px;margin:40px auto;padding:0 16px;line-height:1.6">
<h1>참고자료</h1><p>요청하신 자료를 준비 중입니다. 잠시 후 다시 시도해 주세요.</p></body></html>`);
}
