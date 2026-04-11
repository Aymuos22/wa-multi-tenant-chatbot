/**
 * Base URL for FastAPI. Use a **path** (e.g. `/api/mindorax`) so the browser stays
 * same-origin: Vite dev proxy, Vercel serverless proxy, or nginx on the static host.
 * Only use an absolute `http(s)://…` URL if the API sends matching CORS headers.
 */
export function apiBase(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL ?? "").trim();
  if (raw) return raw.replace(/\/$/, "");
  if (import.meta.env.DEV) return "/api/mindorax";
  return "";
}

/** Authorization + optional X-Admin-Key for API calls (JSON or multipart). */
export function authHeadersForFetch(accessToken: string): Record<string, string> {
  const key = (
    import.meta.env.VITE_ADMIN_API_KEY as string | undefined
  )?.trim();
  return {
    Authorization: `Bearer ${accessToken}`,
    ...(key ? { "X-Admin-Key": key } : {}),
  };
}

type ApiOk<T> = { success: true; data: T; message?: string };
type ApiErr = { success: false; error: string; code?: string };

export async function apiFetch<T>(
  path: string,
  accessToken: string,
  init?: RequestInit,
): Promise<T> {
  const isFormData =
    typeof FormData !== "undefined" && init?.body instanceof FormData;
  const res = await fetch(`${apiBase()}${path}`, {
    ...init,
    headers: {
      ...authHeadersForFetch(accessToken),
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok || !body || typeof body !== "object") {
    const d = body as { detail?: unknown; error?: string } | null;
    const msg =
      (typeof d?.error === "string" && d.error) ||
      (typeof d?.detail === "string" && d.detail) ||
      `HTTP ${res.status}`;
    throw new Error(msg);
  }
  const b = body as ApiOk<T> | ApiErr | { detail?: string };
  if ("success" in b && b.success === false) {
    throw new Error((b as ApiErr).error || "Request failed");
  }
  if ("success" in b && b.success && "data" in b) {
    return (b as ApiOk<T>).data;
  }
  if ("detail" in b && typeof b.detail === "string") {
    throw new Error(b.detail);
  }
  throw new Error("Unexpected response shape");
}

export type CompanySummary = {
  id: string;
  name: string;
  display_name: string;
  status: string;
};

export async function listCompanies(token: string): Promise<CompanySummary[]> {
  return apiFetch<CompanySummary[]>("/api/v1/portal/admin/companies", token);
}

/** Row from GET /api/v1/meta/languages (no auth). */
export type LanguageOption = {
  code: string;
  label: string;
  description: string;
};

/**
 * Languages the backend accepts for `supported_languages` / `default_language`.
 * Public endpoint — same catalog as portal config overview `language_catalog`.
 */
export async function getLanguageCatalog(): Promise<LanguageOption[]> {
  const res = await fetch(`${apiBase()}/api/v1/meta/languages`, {
    headers: { Accept: "application/json" },
  });
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok || !body || typeof body !== "object") {
    throw new Error(`HTTP ${res.status}`);
  }
  const b = body as { success?: boolean; data?: LanguageOption[] };
  if (!b.success || !Array.isArray(b.data)) {
    throw new Error("Unexpected language catalog response");
  }
  return b.data;
}

export type OnboardBody = {
  company_name: string;
  display_name: string;
  phone_number: string;
  default_language?: string;
  supported_languages?: string[];
};

export async function fullOnboard(
  token: string,
  body: OnboardBody,
): Promise<unknown> {
  return apiFetch("/api/v1/onboarding/company/full", token, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export type RagSourceItem = {
  file_name: string;
  document_id?: string | null;
  chunk_index?: number | null;
  score?: number | null;
};

export type ChatReply = {
  answer: string;
  response_type: string;
  language: string;
  detected_language: string;
  top_score?: number | null;
  sources?: RagSourceItem[] | null;
};

export type PortalChatTurn = {
  role: "user" | "assistant";
  content: string;
};

export async function portalChat(
  token: string,
  companyId: string,
  message: string,
  history?: PortalChatTurn[],
): Promise<ChatReply> {
  const body: Record<string, unknown> = { company_id: companyId, message };
  if (history && history.length > 0) {
    body.history = history;
  }
  return apiFetch<ChatReply>("/api/v1/portal/chat", token, {
    method: "POST",
    body: JSON.stringify(body),
  });
}
