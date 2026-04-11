/**
 * Client bindings for admin / support APIs (companies, documents, handoffs, analytics, portal users).
 * Backend routes live under /api/v1/…
 */
import {
  apiBase,
  apiFetch,
  authHeadersForFetch,
  type LanguageOption,
} from "./api";

// ── Companies: lifecycle & config ──────────────────────────────────

export type WhatsAppProvider = "twilio";

export type CompanyConfig = {
  id: string;
  company_id: string;
  weaviate_collection: string;
  /** Active WhatsApp transport provider — always "twilio". */
  whatsapp_provider?: WhatsAppProvider | null;
  /** Per-company Twilio sender number in whatsapp:+<E.164> format, e.g. whatsapp:+14155238886. */
  twilio_whatsapp_number?: string | null;
  /** Per-company Twilio Account SID (ACxxxxxxxx…). */
  twilio_account_sid?: string | null;
  is_active: boolean;
  default_language: string;
  supported_languages: string[];
  system_prompt: string | null;
  rag_config_json: Record<string, unknown> | null;
  fallback_config_json: Record<string, unknown> | null;
  handoff_config_json: Record<string, unknown> | null;
  business_hours_json: Record<string, unknown> | null;
  whatsapp_agent_inactivity_minutes: number | null;
  created_at: string;
  updated_at: string;
};

export type CompanyConfigUpdate = Partial<{
  default_language: string;
  supported_languages: string[];
  system_prompt: string | null;
  rag_config_json: Record<string, unknown> | null;
  fallback_config_json: Record<string, unknown> | null;
  handoff_config_json: Record<string, unknown> | null;
  business_hours_json: Record<string, unknown> | null;
  whatsapp_agent_inactivity_minutes: number | null;
  whatsapp_provider: WhatsAppProvider;
  twilio_whatsapp_number: string | null;
  is_active: boolean;
}>;

export async function getCompanyReadiness(
  token: string,
  companyId: string,
): Promise<unknown> {
  return apiFetch(`/api/v1/companies/${companyId}/readiness`, token);
}

export async function activateCompany(
  token: string,
  companyId: string,
): Promise<unknown> {
  return apiFetch(`/api/v1/companies/${companyId}/activate`, token, {
    method: "POST",
  });
}

export async function getCompanyConfig(
  token: string,
  companyId: string,
): Promise<CompanyConfig> {
  return apiFetch<CompanyConfig>(
    `/api/v1/portal/companies/${companyId}/config`,
    token,
  );
}

export type PortalRagDefaults = {
  score_threshold: number;
  top_k: number;
  hybrid_alpha: number;
  rag_embeddings_enabled: boolean;
  rag_conversation_turns: number;
  rag_augment_search_with_history: boolean;
};

export type PortalConfigOverview = {
  company_id: string;
  updated_at: string;
  prompt: {
    system_prompt: string | null;
    default_language: string;
    supported_languages: string[];
  };
  /** Same as GET /api/v1/meta/languages — UI labels for language pickers. */
  language_catalog?: LanguageOption[];
  rag: {
    rag_config_json: Record<string, unknown> | null;
    global_defaults: PortalRagDefaults;
  };
  escalation: {
    fallback_config_json: Record<string, unknown> | null;
    handoff_config_json: Record<string, unknown> | null;
    business_hours_json: Record<string, unknown> | null;
  };
  integration: {
    weaviate_collection: string;
    is_active: boolean;
    whatsapp_provider: string | null;
    twilio_whatsapp_number: string | null;
    twilio_account_sid: string | null;
    has_twilio_auth_token: boolean;
  };
};

export async function getCompanyConfigOverview(
  token: string,
  companyId: string,
): Promise<PortalConfigOverview> {
  return apiFetch<PortalConfigOverview>(
    `/api/v1/portal/companies/${companyId}/config/overview`,
    token,
  );
}

export type PortalPromptConfig = {
  system_prompt: string | null;
  default_language: string;
  supported_languages: string[];
};

export async function getPortalPromptConfig(
  token: string,
  companyId: string,
): Promise<PortalPromptConfig> {
  return apiFetch<PortalPromptConfig>(
    `/api/v1/portal/companies/${companyId}/config/prompt`,
    token,
  );
}

export type PortalRagConfig = {
  rag_config_json: Record<string, unknown> | null;
  global_defaults: PortalRagDefaults;
};

export async function getPortalRagConfig(
  token: string,
  companyId: string,
): Promise<PortalRagConfig> {
  return apiFetch<PortalRagConfig>(
    `/api/v1/portal/companies/${companyId}/config/rag`,
    token,
  );
}

export type PortalEscalationConfig = {
  fallback_config_json: Record<string, unknown> | null;
  handoff_config_json: Record<string, unknown> | null;
  business_hours_json: Record<string, unknown> | null;
};

export async function getPortalEscalationConfig(
  token: string,
  companyId: string,
): Promise<PortalEscalationConfig> {
  return apiFetch<PortalEscalationConfig>(
    `/api/v1/portal/companies/${companyId}/config/escalation`,
    token,
  );
}

export async function updateCompanyConfig(
  token: string,
  companyId: string,
  body: CompanyConfigUpdate,
): Promise<CompanyConfig> {
  return apiFetch<CompanyConfig>(
    `/api/v1/companies/${companyId}/config`,
    token,
    { method: "PUT", body: JSON.stringify(body) },
  );
}

// ── Products ─────────────────────────────────────────────────────────

export type Product = {
  id: string;
  company_id: string;
  name: string;
  sku: string | null;
  category: string | null;
  description: string | null;
  price_json: Record<string, unknown> | null;
  attributes_json: Record<string, unknown> | null;
  is_active: boolean;
  weaviate_indexed: boolean;
  created_at: string;
  updated_at: string;
};

export type ProductCreate = {
  name: string;
  sku?: string | null;
  category?: string | null;
  description?: string | null;
  price_json?: Record<string, unknown> | null;
  attributes_json?: Record<string, unknown> | null;
  is_active?: boolean;
};

export type ProductUpdate = Partial<ProductCreate>;

export type ProductListResult = {
  products: Product[];
  total: number;
};

export type ReindexResult = {
  product_id: string;
  name: string;
  success: boolean;
  message: string;
};

export type BulkReindexResponse = {
  queued: number;
  message: string;
};

export type ProductAnalyticsItem = {
  product_id: string;
  name: string;
  sku: string | null;
  category: string | null;
  retrieved_count: number;
  suggested_count: number;
  unique_conversations: number;
  suggestion_rate_pct: number;
};

export type ProductAnalyticsResponse = {
  period_days: number;
  total_events: number;
  items: ProductAnalyticsItem[];
  top_retrieved: ProductAnalyticsItem[];
  top_suggested: ProductAnalyticsItem[];
};

export async function listProducts(
  token: string,
  companyId: string,
  opts?: { isActive?: boolean; category?: string; q?: string; limit?: number; offset?: number },
): Promise<ProductListResult> {
  const params = new URLSearchParams();
  if (opts?.isActive !== undefined) params.set("is_active", String(opts.isActive));
  if (opts?.category) params.set("category", opts.category);
  if (opts?.q) params.set("q", opts.q);
  if (opts?.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts?.offset !== undefined) params.set("offset", String(opts.offset));
  const qs = params.toString() ? `?${params.toString()}` : "";
  return apiFetch<ProductListResult>(`/api/v1/companies/${companyId}/products${qs}`, token);
}

export async function getProduct(token: string, companyId: string, productId: string): Promise<Product> {
  return apiFetch<Product>(`/api/v1/companies/${companyId}/products/${productId}`, token);
}

export async function createProduct(token: string, companyId: string, body: ProductCreate): Promise<Product> {
  return apiFetch<Product>(`/api/v1/companies/${companyId}/products`, token, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function updateProduct(
  token: string,
  companyId: string,
  productId: string,
  body: ProductUpdate,
): Promise<Product> {
  return apiFetch<Product>(`/api/v1/companies/${companyId}/products/${productId}`, token, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function deleteProduct(token: string, companyId: string, productId: string): Promise<void> {
  await apiFetch(`/api/v1/companies/${companyId}/products/${productId}`, token, { method: "DELETE" });
}

export async function reindexProduct(
  token: string,
  companyId: string,
  productId: string,
): Promise<ReindexResult> {
  return apiFetch<ReindexResult>(
    `/api/v1/companies/${companyId}/products/${productId}/reindex`,
    token,
    { method: "POST" },
  );
}

export async function reindexAllProducts(
  token: string,
  companyId: string,
): Promise<BulkReindexResponse> {
  return apiFetch<BulkReindexResponse>(
    `/api/v1/companies/${companyId}/products/reindex-all`,
    token,
    { method: "POST" },
  );
}

export async function getProductAnalytics(
  token: string,
  companyId: string,
  periodDays = 30,
  limit = 20,
): Promise<ProductAnalyticsResponse> {
  return apiFetch<ProductAnalyticsResponse>(
    `/api/v1/companies/${companyId}/analytics/products?period_days=${periodDays}&limit=${limit}`,
    token,
  );
}

export type WeaviateEnsureResult = {
  collection_name: string;
  created: boolean;
  already_existed: boolean;
};

/**
 * Idempotent: create the Weaviate collection for this company if it is
 * missing.  Also sets `onboarding_status.weaviate_ready = true` so the
 * readiness gate is cleared.
 */
export async function weaviateEnsureCollection(
  token: string,
  companyId: string,
): Promise<WeaviateEnsureResult> {
  return apiFetch<WeaviateEnsureResult>(
    `/api/v1/companies/${companyId}/weaviate/ensure-collection`,
    token,
    { method: "POST" },
  );
}

export type CompanyLifecycleStatus =
  | "draft"
  | "active"
  | "inactive"
  | "suspended";

export async function patchCompanyStatus(
  token: string,
  companyId: string,
  status: CompanyLifecycleStatus,
): Promise<unknown> {
  return apiFetch(`/api/v1/companies/${companyId}/status`, token, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

// ── Documents ───────────────────────────────────────────────────────

export type DocumentRow = {
  id: string;
  company_id: string;
  file_name: string;
  status: string;
  mime_type: string;
  created_at: string;
};

export type DocumentListResult = {
  documents: DocumentRow[];
  total: number;
};

export async function listDocuments(
  token: string,
  companyId: string,
): Promise<DocumentListResult> {
  return apiFetch<DocumentListResult>(
    `/api/v1/companies/${companyId}/documents`,
    token,
  );
}

async function parseEnvelope<T>(res: Response): Promise<T> {
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok || !body || typeof body !== "object") {
    const d = body as { detail?: string } | null;
    throw new Error(d?.detail || `HTTP ${res.status}`);
  }
  const b = body as { success?: boolean; data?: T; error?: string };
  if (b.success === false) throw new Error(b.error || "Request failed");
  if (b.success && b.data !== undefined) return b.data as T;
  throw new Error("Unexpected response");
}

export async function uploadDocument(
  token: string,
  companyId: string,
  file: File,
): Promise<unknown> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(
    `${apiBase()}/api/v1/companies/${companyId}/documents/upload`,
    {
      method: "POST",
      headers: authHeadersForFetch(token),
      body: fd,
    },
  );
  return parseEnvelope(res);
}

export async function reindexDocument(
  token: string,
  companyId: string,
  documentId: string,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/documents/${documentId}/index`,
    token,
    { method: "POST" },
  );
}


// ── Handoffs ─────────────────────────────────────────────────────────

export type HandoffRow = {
  id: string;
  company_id: string;
  conversation_id: string;
  status: string;
  reason: string | null;
  assigned_agent_id: string | null;
  requested_by: string;
  created_at: string;
};

export async function listCompanyHandoffs(
  token: string,
  companyId: string,
  status?: string,
): Promise<HandoffRow[]> {
  const q = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiFetch<HandoffRow[]>(
    `/api/v1/companies/${companyId}/handoffs${q}`,
    token,
  );
}

export async function assignHandoff(
  token: string,
  handoffId: string,
  agentId: string,
): Promise<HandoffRow> {
  return apiFetch<HandoffRow>(`/api/v1/handoffs/${handoffId}/assign`, token, {
    method: "POST",
    body: JSON.stringify({ agent_id: agentId }),
  });
}

export async function resolveHandoff(
  token: string,
  handoffId: string,
  note?: string,
): Promise<HandoffRow> {
  return apiFetch<HandoffRow>(`/api/v1/handoffs/${handoffId}/resolve`, token, {
    method: "POST",
    body: JSON.stringify({ resolution_note: note ?? null }),
  });
}

export async function requestConversationHandoff(
  token: string,
  conversationId: string,
  reason?: string,
): Promise<HandoffRow> {
  return apiFetch<HandoffRow>(
    `/api/v1/conversations/${conversationId}/handoff`,
    token,
    {
      method: "POST",
      body: JSON.stringify({
        reason: reason ?? null,
        requested_by: "customer",
      }),
    },
  );
}

export async function resumeConversationBot(
  token: string,
  conversationId: string,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/conversations/${conversationId}/resume-bot`,
    token,
    { method: "POST" },
  );
}

// ── Analytics ────────────────────────────────────────────────────────

export async function analyticsOverview(
  token: string,
  companyId: string,
  periodDays = 30,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/analytics/overview?period_days=${periodDays}`,
    token,
  );
}

export async function analyticsLanguages(
  token: string,
  companyId: string,
  periodDays = 30,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/analytics/languages?period_days=${periodDays}`,
    token,
  );
}

export async function analyticsFallbacks(
  token: string,
  companyId: string,
  periodDays = 30,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/analytics/fallbacks?period_days=${periodDays}`,
    token,
  );
}

export async function analyticsHandoffs(
  token: string,
  companyId: string,
  periodDays = 30,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/analytics/handoffs?period_days=${periodDays}`,
    token,
  );
}

export async function analyticsTopQueries(
  token: string,
  companyId: string,
  periodDays = 30,
): Promise<unknown> {
  return apiFetch(
    `/api/v1/companies/${companyId}/analytics/top-queries?period_days=${periodDays}`,
    token,
  );
}

// ── Twilio per-company credentials ──────────────────────────────────

export type TwilioConfigSave = {
  twilio_whatsapp_number: string;
  twilio_account_sid: string;
  twilio_auth_token: string;
  enable_twilio_provider?: boolean;
};

export type TwilioConfigSaveResponse = {
  company_id: string;
  whatsapp_provider: string;
  twilio_whatsapp_number: string | null;
  twilio_account_sid: string | null;
  has_twilio_auth_token: boolean;
  webhook_path: string;
};

export async function saveTwilioConfig(
  token: string,
  companyId: string,
  body: TwilioConfigSave,
): Promise<TwilioConfigSaveResponse> {
  return apiFetch<TwilioConfigSaveResponse>(
    `/api/v1/portal/admin/companies/${companyId}/twilio`,
    token,
    { method: "POST", body: JSON.stringify(body) },
  );
}

// ── Portal users (global admin) ─────────────────────────────────────

export type PortalUser = {
  id: string;
  username: string;
  role: "admin" | "user";
  company_id: string | null;
  is_active: boolean;
};

export async function listPortalUsers(token: string): Promise<PortalUser[]> {
  return apiFetch<PortalUser[]>("/api/v1/portal/admin/users", token);
}

export async function createPortalUser(
  token: string,
  body: {
    username: string;
    password: string;
    role: "admin" | "user";
    company_id?: string | null;
  },
): Promise<PortalUser> {
  return apiFetch<PortalUser>("/api/v1/portal/admin/users", token, {
    method: "POST",
    body: JSON.stringify(body),
  });
}
