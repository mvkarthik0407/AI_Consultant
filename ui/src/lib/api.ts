export const KB_URL = process.env.NEXT_PUBLIC_KB_URL ?? "/api/kb";
export const INBOX_URL = process.env.NEXT_PUBLIC_INBOX_URL ?? "/api/inbox";
export const SCOPE_URL = process.env.NEXT_PUBLIC_SCOPE_URL ?? "/api/scope";

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const msg =
      (data as { detail?: string; error?: string }).detail ??
      (data as { error?: string }).error ??
      `HTTP ${resp.status}`;
    throw new Error(msg);
  }
  return data as T;
}
