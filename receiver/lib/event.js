import crypto from 'node:crypto';

export const str = (v, n = 4000) => (v == null || v === '' ? null : String(v).slice(0, n));
export const num = (v) => (v == null || v === '' || Number.isNaN(Number(v)) ? null : Number(v));

function dec(v) {
  try { return v ? decodeURIComponent(v) : null; } catch { return v; }
}

// AI 서비스가 링크를 열 때 붙이는 User-Agent 이름표 → 표시 이름
const AI_AGENTS = [
  [/ChatGPT-User|OAI-SearchBot|GPTBot|OpenAI/i, 'ChatGPT'],
  [/Claude-User|Claude-SearchBot|ClaudeBot|Claude-Web|anthropic-ai|Anthropic/i, 'Claude'],
  [/Perplexity/i, 'Perplexity'],
  [/Gemini|Google-Extended|GoogleOther|Google-InspectionTool/i, 'Gemini'],
  [/Copilot|BingPreview|bingbot/i, 'Copilot'],
  [/meta-externalagent|meta-externalfetcher|facebookexternalhit/i, 'Meta AI'],
  [/Bytespider|DuckAssistBot|cohere-ai|YouBot|MistralAI|Applebot-Extended/i, 'AI 기타'],
  [/python-requests|python-urllib|httpx|aiohttp|node-fetch|undici|axios|Go-http-client|okhttp|curl|wget|headless/i, '스크립트/자동화'],
];

export function aiAgent(ua) {
  if (!ua) return null;
  for (const [re, name] of AI_AGENTS) if (re.test(ua)) return name;
  return null;
}

// 요청자(안경/AI 에이전트/스캐너)의 네트워크 정보
export function requester(req) {
  const h = req.headers;
  return {
    ip: (h['x-forwarded-for'] || '').split(',')[0].trim() || h['x-real-ip'] || null,
    ua: str(h['user-agent'], 500),
    ai: aiAgent(h['user-agent']),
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
