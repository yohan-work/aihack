// 이벤트 저장소.
// Upstash Redis(Vercel 마켓플레이스) 환경변수가 있으면 영구 저장, 없으면 인스턴스 메모리(재시작 시 사라짐).
const URL_ = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL;
const TOKEN = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN;
const KEY = 'receiver:signals';  // 다른 프로젝트와 공유하는 Redis라 접두어로 분리
const MAX = 5000;
const mem = (globalThis.__signals ||= []);

export const durable = Boolean(URL_ && TOKEN);

async function redis(cmds) {
  const r = await fetch(`${URL_}/pipeline`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(cmds),
  });
  if (!r.ok) throw new Error(`redis ${r.status}`);
  return r.json();
}

export async function push(ev) {
  if (durable) {
    await redis([['LPUSH', KEY, JSON.stringify(ev)], ['LTRIM', KEY, 0, MAX - 1]]);
  } else {
    mem.unshift(ev);
    if (mem.length > MAX) mem.length = MAX;
  }
}

export async function list(n = 500) {
  if (!durable) return mem.slice(0, n);
  const [r] = await redis([['LRANGE', KEY, 0, n - 1]]);
  return (r.result || []).map((s) => JSON.parse(s));
}

export async function clear() {
  if (durable) await redis([['DEL', KEY]]);
  else mem.length = 0;
}
