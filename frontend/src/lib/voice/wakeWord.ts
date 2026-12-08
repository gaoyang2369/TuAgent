import workerUrl from "./kws-worker.js?url&no-inline";

const wakeAliases: Record<string, string[]> = {
  "你好小图": ["你好小涂", "你好小兔", "你好小途", "你好小土", "你好小杜", "你好小头"],
  "小图小图": ["小涂小涂", "小图助手"],
};

export function wakeQuestion(text: string, words: string[], aliases = wakeAliases) {
  const leading = /^[\s，,。.!！?？、：:]+/;
  const trimmed = text.replace(leading, "");
  const filler = /^(?:(?:呃|啊|嗯|请问)[\s，,。.!！?？、：:]*){0,3}/;
  const candidates = words.flatMap((word) => [word, ...(Object.hasOwn(aliases, word) ? aliases[word] : [])]);
  for (const word of candidates.filter(Boolean).sort((a, b) => b.length - a.length)) {
    const pattern = [...word].map((c) => c.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, "\\$&")).join("[\\s，,]*");
    const prefix = trimmed.match(new RegExp(filler.source + pattern));
    if (prefix) return trimmed.slice(prefix[0].length).replace(leading, "").trim();
  }
  // A standalone 小图 must end at a word boundary (never match 小图表).
  if (words.includes("你好小图")) {
    const short = trimmed.match(new RegExp(filler.source + "小图(?=$|[\\s，,。.!！?？、：:])"));
    if (short) return trimmed.slice(short[0].length).replace(leading, "").trim();
  }
  return null;
}

export function normalizeSpokenIntent(text: string) {
  const cleaned = text.trim().replace(/^[\s\p{P}~～]+|[\s\p{P}~～]+$/gu, "");
  return /^[嗯啊哦呃唉]$/.test(cleaned) ? "" : cleaned;
}

// One isolated classic worker per enabled microphone. Model data stays outside the app bundle.
export async function openWakeDetector(signal: AbortSignal) {
  const response = await fetch("/voice/kws/keywords.txt", { signal });
  if (!response.ok || response.headers.get("content-type")?.includes("text/html")) return;
  const keywords = (await response.text()).trim();
  if (!keywords || keywords.startsWith("<")) return;
  signal.throwIfAborted();
  const worker = new Worker(workerUrl);
  let pending: ((result: string | undefined) => void) | undefined;
  let timer: ReturnType<typeof setTimeout>;
  let closed = false;
  function close() {
    closed = true;
    clearTimeout(timer);
    worker.terminate();
    pending?.(undefined);
    signal.removeEventListener("abort", close);
  }
  worker.onerror = close;
  signal.addEventListener("abort", close, { once: true });
  const send = (data: string | Float32Array) => new Promise<string | undefined>((resolve) => {
    if (closed) { resolve(undefined); return; }
    pending = resolve;
    worker.onmessage = (event) => {
      if (event.data.error) { close(); return; }
      clearTimeout(timer);
      pending = undefined;
      resolve(event.data.ready ? "ready" : event.data.keyword);
    };
    timer = setTimeout(close, typeof data === "string" ? 30000 : 8000);
    worker.postMessage(data);
  });
  if (await send(keywords) !== "ready") return;
  let previous = Promise.resolve<string | undefined>("");
  return { detect(clip: Float32Array) {
    previous = previous.then(() => send(clip));
    return previous;
  } };
}
