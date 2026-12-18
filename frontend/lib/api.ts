export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api<T = unknown>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = typeof FormData !== "undefined" && body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: { "X-Chitti": "1", ...(body && !form ? { "Content-Type": "application/json" } : {}) },
      body: body ? (form ? (body as FormData) : JSON.stringify(body)) : undefined,
    });
  } catch {
    throw new ApiError("Network error. Is the server running?", 0);
  }
  if (!res.ok) throw new ApiError(await errorText(res), res.status);
  return res.json() as Promise<T>;
}

async function errorText(res: Response) {
  const data = await res.json().catch(() => null);
  if (typeof data?.detail === "string") return data.detail;
  if (Array.isArray(data?.detail)) return data.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`).join("; ");
  return `Request failed (${res.status}).`;
}

/** Parse complete SSE blocks out of a buffer; returns the unparsed remainder. */
export function parseSSE(buffer: string, emit: (event: string, data: any) => void): string {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    const event = /^event: (.*)$/m.exec(block)?.[1];
    const data = /^data: (.*)$/m.exec(block)?.[1];
    if (event && data) emit(event, JSON.parse(data));
  }
  return rest;
}

export async function streamChat(cid: string, body: object, signal: AbortSignal, emit: (event: string, data: any) => void) {
  const res = await fetch(`/api/conversations/${cid}/chat`, {
    method: "POST", signal, headers: { "X-Chitti": "1", "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok || !res.body) throw new ApiError(await errorText(res), res.status);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer = parseSSE(buffer + decoder.decode(value, { stream: true }), emit);
  }
}
