import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import * as XLSX from "xlsx";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  getLanguageCatalog,
  listCompanies,
  type CompanySummary,
  type LanguageOption,
} from "../lib/api";
import {
  activateCompany,
  analyticsOverview,
  analyticsFallbacks,
  analyticsHandoffs,
  analyticsLanguages,
  analyticsTopQueries,
  assignHandoff,
  createProduct,
  deleteProduct,
  getCompanyConfig,
  getCompanyConfigOverview,
  getCompanyReadiness,
  getProductAnalytics,
  listCompanyHandoffs,
  listDocuments,
  listProducts,
  patchCompanyStatus,
  reindexAllProducts,
  reindexDocument,
  reindexProduct,
  requestConversationHandoff,
  resolveHandoff,
  resumeConversationBot,
  updateProduct,
  type BulkReindexResponse,
  type CompanyConfig,
  type CompanyLifecycleStatus,
  type PortalConfigOverview,
  type Product,
  type ProductAnalyticsResponse,
  type ProductCreate,
  updateCompanyConfig,
  saveTwilioConfig,
  uploadDocument,
  weaviateEnsureCollection,
  type WeaviateEnsureResult,
  type HandoffRow,
} from "../lib/supportApi";
import { PageLoader, Spinner } from "../components/Spinner";

/** If overview + meta catalog both fail (offline), still allow saving known codes. */
const FALLBACK_LANGUAGE_CATALOG: LanguageOption[] = [
  {
    code: "english",
    label: "English",
    description: "Formal or casual replies in English.",
  },
  {
    code: "hindi",
    label: "Hindi (Devanagari)",
    description: "Replies in Hindi using देवनागरी script.",
  },
  {
    code: "hinglish",
    label: "Hinglish (Roman Hindi)",
    description: "Roman-script Hindi mixed with English (typical WhatsApp style).",
  },
];

type SupportTab = "overview" | "config" | "documents" | "products" | "whatsapp" | "handoffs" | "analytics";

const TABS: { id: SupportTab; label: string }[] = [
  { id: "overview",   label: "Overview" },
  { id: "config",     label: "Config" },
  { id: "documents",  label: "Documents" },
  { id: "products",   label: "Products" },
  { id: "whatsapp",   label: "WhatsApp" },
  { id: "handoffs",   label: "Handoffs" },
  { id: "analytics",  label: "Analytics" },
];

type Props = { accessToken: string };

function jsonPretty(v: unknown): string {
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
}

/** Keys that should not appear in portal JSON views (legacy infra). */
const INTERNAL_SESSION_KEY_RE = /^waha_/i;

function omitInternalSessionKeysDeep(v: unknown): unknown {
  if (v === null || typeof v !== "object") return v;
  if (Array.isArray(v)) return v.map(omitInternalSessionKeysDeep);
  const o = v as Record<string, unknown>;
  const out: Record<string, unknown> = {};
  for (const [k, val] of Object.entries(o)) {
    if (INTERNAL_SESSION_KEY_RE.test(k)) continue;
    if (k === "whatsapp_provider" && typeof val === "string" && val.toLowerCase() === "waha") {
      continue;
    }
    out[k] = omitInternalSessionKeysDeep(val);
  }
  return out;
}

function jsonPrettyUi(v: unknown): string {
  return jsonPretty(omitInternalSessionKeysDeep(v));
}

function downloadXlsx(filename: string, sheets: Record<string, unknown>) {
  const wb = XLSX.utils.book_new();
  for (const [name, data] of Object.entries(sheets)) {
    const text = jsonPrettyUi(data);
    const rows = [
      ["section", "json"],
      [name, text],
    ];
    const ws = XLSX.utils.aoa_to_sheet(rows);
    XLSX.utils.book_append_sheet(wb, ws, name.slice(0, 31) || "sheet");
  }
  const bytes = XLSX.write(wb, { bookType: "xlsx", type: "array" });
  const blob = new Blob([bytes], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function n(v: unknown, fallback = 0): number {
  const x = typeof v === "number" ? v : Number(v);
  return Number.isFinite(x) ? x : fallback;
}

const PIE_COLORS = ["#0f766e", "#2563eb", "#7c3aed", "#f59e0b", "#ef4444", "#10b981"];

export default function CompanySupport({ accessToken }: Props) {
  const { companyId = "" } = useParams<{ companyId: string }>();
  const [tab, setTab] = useState<SupportTab>("overview");

  const [meta, setMeta] = useState<CompanySummary | null>(null);
  const [readiness, setReadiness] = useState<unknown>(null);
  const [config, setConfig] = useState<CompanyConfig | null>(null);
  /** Read-only snapshot from GET /portal/companies/.../config/overview */
  const [portalOverview, setPortalOverview] = useState<PortalConfigOverview | null>(null);
  const [systemPrompt, setSystemPrompt] = useState("");
  // ── RAG config form ────────────────────────────────────────────────
  const [ragTopK, setRagTopK] = useState<number | "">("");
  const [ragScoreThreshold, setRagScoreThreshold] = useState<number | "">("");
  const [ragHybridAlpha, setRagHybridAlpha] = useState<number | "">("");
  const [ragStrategy, setRagStrategy] = useState("top");
  // ── Fallback config form ───────────────────────────────────────────
  const [fallbackEnglish, setFallbackEnglish] = useState("");
  const [fallbackHindi, setFallbackHindi] = useState("");
  const [fallbackHinglish, setFallbackHinglish] = useState("");
  // ── Handoff config form ────────────────────────────────────────────
  const [handoffKeywordsStr, setHandoffKeywordsStr] = useState("");
  const [handoffOnLowConf, setHandoffOnLowConf] = useState(false);
  const [handoffLowConfThreshold, setHandoffLowConfThreshold] = useState<number | "">("");
  const [handoffAckEnglish, setHandoffAckEnglish] = useState("");
  const [handoffAckHindi, setHandoffAckHindi] = useState("");
  const [handoffAckHinglish, setHandoffAckHinglish] = useState("");
  // ── Business hours form ────────────────────────────────────────────
  const [bhTimezone, setBhTimezone] = useState("Asia/Kolkata");
  const [bhSchedule, setBhSchedule] = useState<Record<string, { open: string; close: string; enabled: boolean }>>({
    monday:    { open: "09:00", close: "18:00", enabled: true },
    tuesday:   { open: "09:00", close: "18:00", enabled: true },
    wednesday: { open: "09:00", close: "18:00", enabled: true },
    thursday:  { open: "09:00", close: "18:00", enabled: true },
    friday:    { open: "09:00", close: "18:00", enabled: true },
    saturday:  { open: "10:00", close: "14:00", enabled: false },
    sunday:    { open: "10:00", close: "14:00", enabled: false },
  });
  const [bhOutOfHoursMsg, setBhOutOfHoursMsg] = useState("");
  // ── Twilio credentials form ────────────────────────────────────────
  const [twilioAccountSid, setTwilioAccountSid] = useState("");
  const [twilioAuthToken, setTwilioAuthToken] = useState("");
  const [twilioHasSavedToken, setTwilioHasSavedToken] = useState(false);
  const [twilioCredBusy, setTwilioCredBusy] = useState(false);
  const [twilioCredOk, setTwilioCredOk] = useState<string | null>(null);
  const [twilioCredErr, setTwilioCredErr] = useState<string | null>(null);

  const [langs, setLangs] = useState<string[]>(["english"]);
  const [defaultLang, setDefaultLang] = useState("english");
  const [langCatalog, setLangCatalog] = useState<LanguageOption[]>(FALLBACK_LANGUAGE_CATALOG);
  const [agentInactivityMinutes, setAgentInactivityMinutes] = useState<number | "">("");
  const [configActive, setConfigActive] = useState(true);
  const [lifecycle, setLifecycle] = useState<CompanyLifecycleStatus>("active");
  const [twilioWhatsAppNumber, setTwilioWhatsAppNumber] = useState("");
  const [docs, setDocs] = useState<{ documents: { id: string; file_name: string; status: string }[]; total: number } | null>(null);
  const [handoffs, setHandoffs] = useState<HandoffRow[]>([]);
  const [weaviateResult, setWeaviateResult] = useState<WeaviateEnsureResult | null>(null);
  // Products state
  const [products, setProducts] = useState<Product[]>([]);
  const [productTotal, setProductTotal] = useState(0);
  const [productAnalytics, setProductAnalytics] = useState<ProductAnalyticsResponse | null>(null);
  const [productForm, setProductForm] = useState<ProductCreate & { id?: string }>({ name: "", is_active: true });
  const [productFormOpen, setProductFormOpen] = useState(false);
  const [productPriceStr, setProductPriceStr] = useState("{}");
  const [productAttrsStr, setProductAttrsStr] = useState("{}");
  const [periodDays, setPeriodDays] = useState(30);
  const [overview, setOverview] = useState<unknown>(null);
  const [analyticsLang, setAnalyticsLang] = useState<unknown>(null);
  const [analyticsFb, setAnalyticsFb] = useState<unknown>(null);
  const [analyticsHo, setAnalyticsHo] = useState<unknown>(null);
  const [analyticsTQ, setAnalyticsTQ] = useState<unknown>(null);
  const [assignByHandoff, setAssignByHandoff] = useState<Record<string, string>>({});
  const [convIdHandoff, setConvIdHandoff] = useState("");
  const [convIdResume, setConvIdResume] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** First fetch for this company (full-page loader). */
  const [initialLoading, setInitialLoading] = useState(() => !!companyId);
  /** Analytics panel refresh (inline loaders). */
  const [analyticsLoading, setAnalyticsLoading] = useState(false);

  const flash = (message: string) => {
    setOk(message);
    setTimeout(() => setOk(null), 4000);
  };

  const run = async (fn: () => Promise<void>) => {
    setErr(null);
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy(false);
    }
  };

  const loadAnalytics = useCallback(async () => {
    if (!companyId) return;
    setAnalyticsLoading(true);
    try {
      const [o, l, f, ho, tq, pa] = await Promise.all([
        analyticsOverview(accessToken, companyId, periodDays),
        analyticsLanguages(accessToken, companyId, periodDays),
        analyticsFallbacks(accessToken, companyId, periodDays),
        analyticsHandoffs(accessToken, companyId, periodDays),
        analyticsTopQueries(accessToken, companyId, periodDays),
        getProductAnalytics(accessToken, companyId, periodDays).catch(() => null),
      ]);
      setOverview(o);
      setAnalyticsLang(l);
      setAnalyticsFb(f);
      setAnalyticsHo(ho);
      setAnalyticsTQ(tq);
      setProductAnalytics(pa as ProductAnalyticsResponse | null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Analytics failed");
    } finally {
      setAnalyticsLoading(false);
    }
  }, [accessToken, companyId, periodDays]);

  useEffect(() => {
    if (langs.length > 0 && !langs.includes(defaultLang)) {
      setDefaultLang(langs[0]!);
    }
  }, [langs, defaultLang]);

  const loadAll = useCallback(async () => {
    if (!companyId) return;
    setErr(null);
    try {
      // listCompanies is admin-only – non-fatal so non-admin users can still
      // view and edit their company's config.
      const metaCompany = await listCompanies(accessToken)
        .then((list) => list.find((c) => c.id === companyId) ?? null)
        .catch(() => null);
      setMeta(metaCompany);
      setLifecycle((metaCompany?.status as CompanyLifecycleStatus) ?? "active");

      const [r, c, d, h, ov] = await Promise.all([
        getCompanyReadiness(accessToken, companyId).catch(() => null),
        getCompanyConfig(accessToken, companyId),
        listDocuments(accessToken, companyId).catch(() => ({ documents: [], total: 0 })),
        listCompanyHandoffs(accessToken, companyId).catch(() => []),
        getCompanyConfigOverview(accessToken, companyId).catch(() => null),
      ]);
      setReadiness(r);
      setConfig(c);
      setPortalOverview(ov);
      if (ov?.integration?.has_twilio_auth_token) setTwilioHasSavedToken(true);
      if (ov?.integration?.twilio_account_sid) setTwilioAccountSid(ov.integration.twilio_account_sid);
      setSystemPrompt(c.system_prompt ?? "");

      // ── Hydrate RAG form ─────────────────────────────────────────
      const rag = (c.rag_config_json ?? {}) as Record<string, unknown>;
      setRagTopK(typeof rag.top_k === "number" ? rag.top_k : "");
      setRagScoreThreshold(typeof rag.score_threshold === "number" ? rag.score_threshold : "");
      setRagHybridAlpha(typeof rag.hybrid_alpha === "number" ? rag.hybrid_alpha : "");
      setRagStrategy(typeof rag.confidence_strategy === "string" ? rag.confidence_strategy : "top");

      // ── Hydrate fallback form ────────────────────────────────────
      const fb = (c.fallback_config_json ?? {}) as Record<string, unknown>;
      setFallbackEnglish(typeof fb.english === "string" ? fb.english : "");
      setFallbackHindi(typeof fb.hindi === "string" ? fb.hindi : "");
      setFallbackHinglish(typeof fb.hinglish === "string" ? fb.hinglish : "");

      // ── Hydrate handoff form ─────────────────────────────────────
      const ho = (c.handoff_config_json ?? {}) as Record<string, unknown>;
      setHandoffKeywordsStr(
        Array.isArray(ho.human_request_keywords)
          ? (ho.human_request_keywords as string[]).join(", ")
          : "",
      );
      setHandoffOnLowConf(Boolean(ho.handoff_on_low_confidence));
      setHandoffLowConfThreshold(
        typeof ho.low_confidence_handoff_threshold === "number"
          ? ho.low_confidence_handoff_threshold
          : "",
      );
      const hoAck = (typeof ho.handoff_acknowledgement === "object" && ho.handoff_acknowledgement !== null
        ? ho.handoff_acknowledgement
        : {}) as Record<string, unknown>;
      setHandoffAckEnglish(typeof hoAck.english === "string" ? hoAck.english : "");
      setHandoffAckHindi(typeof hoAck.hindi === "string" ? hoAck.hindi : "");
      setHandoffAckHinglish(typeof hoAck.hinglish === "string" ? hoAck.hinglish : "");

      // ── Hydrate business hours form ──────────────────────────────
      const bh = (c.business_hours_json ?? {}) as Record<string, unknown>;
      setBhTimezone(typeof bh.timezone === "string" ? bh.timezone : "Asia/Kolkata");
      setBhOutOfHoursMsg(typeof bh.out_of_hours_message === "string" ? bh.out_of_hours_message : "");
      const _defaultSched: Record<string, { open: string; close: string; enabled: boolean }> = {
        monday:    { open: "09:00", close: "18:00", enabled: true },
        tuesday:   { open: "09:00", close: "18:00", enabled: true },
        wednesday: { open: "09:00", close: "18:00", enabled: true },
        thursday:  { open: "09:00", close: "18:00", enabled: true },
        friday:    { open: "09:00", close: "18:00", enabled: true },
        saturday:  { open: "10:00", close: "14:00", enabled: false },
        sunday:    { open: "10:00", close: "14:00", enabled: false },
      };
      const loadedSched = { ..._defaultSched };
      for (const day of Object.keys(_defaultSched)) {
        const d = bh[day] as Record<string, unknown> | undefined;
        if (d && typeof d === "object") {
          loadedSched[day] = {
            open:    typeof d.open    === "string"  ? d.open    : _defaultSched[day]!.open,
            close:   typeof d.close   === "string"  ? d.close   : _defaultSched[day]!.close,
            enabled: typeof d.enabled === "boolean" ? d.enabled : _defaultSched[day]!.enabled,
          };
        }
      }
      setBhSchedule(loadedSched);

      // ── Hydrate Twilio credentials state ─────────────────────────
      setTwilioAccountSid(c.twilio_account_sid ?? "");
      setTwilioAuthToken("");
      // has_twilio_auth_token lives in the portal overview integration object
      setTwilioHasSavedToken(false); // will be updated when overview loads below

      setAgentInactivityMinutes(
        typeof c.whatsapp_agent_inactivity_minutes === "number"
          ? c.whatsapp_agent_inactivity_minutes
          : ""
      );
      setTwilioWhatsAppNumber(c.twilio_whatsapp_number ?? "");
      setConfigActive(c.is_active ?? true);
      setLangs([...(c.supported_languages ?? ["english"])]);
      setDefaultLang(c.default_language ?? "english");
      const cat =
        ov?.language_catalog && ov.language_catalog.length > 0
          ? ov.language_catalog
          : await getLanguageCatalog().catch(() => []);
      setLangCatalog(cat.length > 0 ? cat : FALLBACK_LANGUAGE_CATALOG);
      setDocs(d);
      setHandoffs(Array.isArray(h) ? h : []);
      // Load products
      const pl = await listProducts(accessToken, companyId).catch(() => ({ products: [], total: 0 }));
      setProducts(pl.products);
      setProductTotal(pl.total);
      await loadAnalytics();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load company config");
    } finally {
      setInitialLoading(false);
    }
  }, [accessToken, companyId, loadAnalytics]);

  useEffect(() => {
    if (companyId) setInitialLoading(true);
  }, [companyId]);

  useEffect(() => { void loadAll(); }, [loadAll]);

  async function saveConfig(e: FormEvent) {
    e.preventDefault();
    if (langs.length === 0) {
      setErr("Select at least one supported language.");
      return;
    }
    if (!langs.includes(defaultLang)) {
      setErr("Default language must be one of the supported languages.");
      return;
    }
    // Build RAG config from form fields
    const rag: Record<string, unknown> | null = (() => {
      const r: Record<string, unknown> = {};
      if (ragTopK !== "") r.top_k = Number(ragTopK);
      if (ragScoreThreshold !== "") r.score_threshold = Number(ragScoreThreshold);
      if (ragHybridAlpha !== "") r.hybrid_alpha = Number(ragHybridAlpha);
      if (ragStrategy && ragStrategy !== "top") r.confidence_strategy = ragStrategy;
      return Object.keys(r).length > 0 ? r : null;
    })();
    // Build fallback config from form fields
    const fb: Record<string, unknown> | null = (() => {
      const f: Record<string, unknown> = {};
      if (fallbackEnglish.trim()) f.english = fallbackEnglish.trim();
      if (fallbackHindi.trim()) f.hindi = fallbackHindi.trim();
      if (fallbackHinglish.trim()) f.hinglish = fallbackHinglish.trim();
      return Object.keys(f).length > 0 ? f : null;
    })();
    // Build handoff config from form fields
    const ho: Record<string, unknown> | null = (() => {
      const h: Record<string, unknown> = {};
      const kws = handoffKeywordsStr.split(",").map((s) => s.trim()).filter(Boolean);
      if (kws.length > 0) h.human_request_keywords = kws;
      if (handoffOnLowConf) h.handoff_on_low_confidence = true;
      if (handoffLowConfThreshold !== "") h.low_confidence_handoff_threshold = Number(handoffLowConfThreshold);
      const ack: Record<string, string> = {};
      if (handoffAckEnglish.trim()) ack.english = handoffAckEnglish.trim();
      if (handoffAckHindi.trim()) ack.hindi = handoffAckHindi.trim();
      if (handoffAckHinglish.trim()) ack.hinglish = handoffAckHinglish.trim();
      if (Object.keys(ack).length > 0) h.handoff_acknowledgement = ack;
      return Object.keys(h).length > 0 ? h : null;
    })();
    // Build business hours from form fields
    const bh: Record<string, unknown> | null = (() => {
      const b: Record<string, unknown> = {};
      if (bhTimezone.trim()) b.timezone = bhTimezone.trim();
      if (bhOutOfHoursMsg.trim()) b.out_of_hours_message = bhOutOfHoursMsg.trim();
      for (const [day, val] of Object.entries(bhSchedule)) b[day] = val;
      return Object.keys(b).length > 1 ? b : null;
    })();
    await run(async () => {
      const updated = await updateCompanyConfig(accessToken, companyId, {
        system_prompt: systemPrompt || null,
        default_language: defaultLang,
        supported_languages: langs,
        rag_config_json: rag,
        fallback_config_json: fb,
        handoff_config_json: ho,
        business_hours_json: bh,
        whatsapp_agent_inactivity_minutes:
          agentInactivityMinutes === "" ? null : Number(agentInactivityMinutes),
        whatsapp_provider: "twilio",
        twilio_whatsapp_number: twilioWhatsAppNumber.trim() ? twilioWhatsAppNumber.trim() : null,
        is_active: configActive,
      });
      setConfig(updated);
      try {
        setPortalOverview(await getCompanyConfigOverview(accessToken, companyId));
      } catch {
        /* overview is optional */
      }
      flash("Configuration saved.");
    });
  }

  if (!companyId) {
    return (
      <div className="card">
        <p className="error">Missing company id.</p>
        <Link to="/admin">← Back</Link>
      </div>
    );
  }

  if (initialLoading) {
    return (
      <div className="dashboard-shell dashboard-shell--loading">
        <PageLoader message="Loading company…" />
      </div>
    );
  }

  const r = readiness as { is_ready_to_activate?: boolean; blocking_reasons?: string[] } | null;
  const ready = r?.is_ready_to_activate === true;
  const blocking = r?.blocking_reasons ?? [];
  const companyName = meta?.display_name ?? meta?.name ?? companyId;

  return (
    <div className="stack dashboard-shell">
      {/* ── Page header ── */}
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "1rem", flexWrap: "wrap" }}>
        <div>
          <Link to="/admin" style={{ fontSize: "0.85rem", display: "inline-flex", alignItems: "center", gap: "0.35rem", marginBottom: "0.5rem" }}>
            ← All companies
          </Link>
          <h1 className="page-title">{companyName}</h1>
          <p className="page-header-meta">
            <code style={{ fontSize: "0.8rem" }}>{companyId}</code>
            {meta && (
              <span className={`badge badge--${meta.status.toLowerCase() === "active" ? "active" : meta.status.toLowerCase() === "draft" ? "draft" : "inactive"}`}>
                {meta.status}
              </span>
            )}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button type="button" className="secondary" disabled={busy} onClick={() => void loadAll()}>
            Refresh
          </button>
        </div>
      </div>

      {err && <p className="error">{err}</p>}
      {ok && <p className="success-inline">{ok}</p>}

      {/* ── Tabs ── */}
      <div className="card card--wide" style={{ padding: "1.5rem 1.75rem" }}>
        <div className="tabs">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`tab-btn${tab === t.id ? " tab-btn--active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* ── Overview ── */}
        {tab === "overview" && (
          <div className="tab-panel">
            <section>
              <h2 style={{ margin: "0 0 0.75rem", fontSize: "1.05rem", fontWeight: 700 }}>Readiness</h2>
              <pre className="support-pre">{jsonPrettyUi(readiness)}</pre>
              {blocking.length > 0 && (
                <ul style={{ margin: "0.75rem 0 0", paddingLeft: "1.25rem", color: "var(--danger)", fontSize: "0.9rem" }}>
                  {blocking.map((b) => <li key={b}>{b}</li>)}
                </ul>
              )}
              <div style={{ marginTop: "1rem" }}>
                <button
                  type="button"
                  className="primary"
                  disabled={busy || !ready}
                  title={ready ? "" : "Readiness gates not satisfied"}
                  onClick={() => void run(async () => {
                    await activateCompany(accessToken, companyId);
                    flash("Activate requested.");
                    await loadAll();
                  })}
                >
                  Activate company
                </button>
              </div>
            </section>

            {portalOverview && (
              <section>
                <h2 style={{ margin: "0 0 0.75rem", fontSize: "1.05rem", fontWeight: 700 }}>Configuration snapshot</h2>
                <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.88rem" }}>
                  RAG defaults (env): <code>top_k={portalOverview.rag.global_defaults.top_k}</code>
                  {" · "}
                  <code>score_threshold={portalOverview.rag.global_defaults.score_threshold}</code>
                  {" · "}
                  embeddings{" "}
                  <strong>{portalOverview.rag.global_defaults.rag_embeddings_enabled ? "on" : "off"}</strong>
                </p>
                <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.88rem" }}>
                  Weaviate <code>{portalOverview.integration.weaviate_collection}</code>
                  {" · "}
                  languages: {portalOverview.prompt.supported_languages.join(", ")}
                </p>
                <button type="button" className="secondary" onClick={() => setTab("config")}>
                  View full config &amp; edit
                </button>
              </section>
            )}

            <section>
              <h2 style={{ margin: "0 0 0.75rem", fontSize: "1.05rem", fontWeight: 700 }}>Lifecycle status</h2>
              <div className="support-row" style={{ gap: "0.75rem" }}>
                <select
                  value={lifecycle}
                  style={{ width: "auto" }}
                  onChange={(e) => setLifecycle(e.target.value as CompanyLifecycleStatus)}
                >
                  {(["draft", "active", "inactive", "suspended"] as const).map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void run(async () => {
                    await patchCompanyStatus(accessToken, companyId, lifecycle);
                    flash("Status updated.");
                    await loadAll();
                  })}
                >
                  Save status
                </button>
              </div>
            </section>
          </div>
        )}

        {/* ── Config ── */}
        {tab === "config" && (
          <div className="tab-panel">
            {portalOverview ? (
              <section
                style={{
                  marginBottom: "1.5rem",
                  padding: "1rem 1.15rem",
                  background: "var(--bg-base)",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-md)",
                }}
              >
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
                  <div>
                    <h2 style={{ margin: "0 0 0.35rem", fontSize: "1.05rem", fontWeight: 700 }}>
                      Live config (portal API)
                    </h2>
                    <p className="lead" style={{ margin: 0, fontSize: "0.82rem" }}>
                      From <code style={{ fontSize: "0.78rem" }}>/portal/companies/…/config/overview</code>
                      {" · "}
                      Updated{" "}
                      <time dateTime={portalOverview.updated_at}>
                        {new Date(portalOverview.updated_at).toLocaleString()}
                      </time>
                    </p>
                  </div>
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                    gap: "1rem",
                    marginTop: "1rem",
                  }}
                >
                  <div>
                    <h3 className="support-subhead" style={{ marginTop: 0 }}>Integration</h3>
                    <ul style={{ margin: 0, paddingLeft: "1.1rem", fontSize: "0.88rem", lineHeight: 1.5 }}>
                      <li>
                        Weaviate: <code>{portalOverview.integration.weaviate_collection}</code>
                      </li>
                      <li>
                        Config active:{" "}
                        <span className={portalOverview.integration.is_active ? "badge badge--active" : "badge badge--inactive"}>
                          {portalOverview.integration.is_active ? "yes" : "no"}
                        </span>
                      </li>
                      {portalOverview.integration.whatsapp_provider?.toLowerCase() === "twilio" && (
                        <li>
                          WhatsApp (Twilio):{" "}
                          <code>{portalOverview.integration.twilio_whatsapp_number ?? "—"}</code>
                          {portalOverview.integration.has_twilio_auth_token && (
                            <span style={{ marginLeft: "0.4em", color: "var(--success, #065f46)", fontSize: "0.8rem" }}>✓ token saved</span>
                          )}
                        </li>
                      )}
                    </ul>
                  </div>
                  <div>
                    <h3 className="support-subhead" style={{ marginTop: 0 }}>Prompt &amp; languages</h3>
                    <p style={{ margin: "0 0 0.35rem", fontSize: "0.88rem" }}>
                      Default: <strong>{portalOverview.prompt.default_language}</strong>
                      {" · "}
                      Supported: {portalOverview.prompt.supported_languages.join(", ")}
                    </p>
                    <p className="lead" style={{ margin: 0, fontSize: "0.82rem", maxHeight: "4.5rem", overflow: "auto" }}>
                      {(portalOverview.prompt.system_prompt || "(empty system prompt)").slice(0, 400)}
                      {(portalOverview.prompt.system_prompt?.length ?? 0) > 400 ? "…" : ""}
                    </p>
                  </div>
                  <div>
                    <h3 className="support-subhead" style={{ marginTop: 0 }}>RAG — server defaults</h3>
                    <pre className="support-pre" style={{ margin: 0, fontSize: "0.75rem", maxHeight: "9rem", overflow: "auto" }}>
                      {jsonPrettyUi(portalOverview.rag.global_defaults)}
                    </pre>
                  </div>
                </div>

                <details style={{ marginTop: "1rem" }}>
                  <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.9rem" }}>
                    Tenant JSON (RAG, fallback, handoff, business hours)
                  </summary>
                  <div style={{ display: "grid", gap: "0.75rem", marginTop: "0.75rem" }}>
                    <div>
                      <span className="support-subhead" style={{ display: "block", marginBottom: "0.35rem" }}>
                        rag_config_json
                      </span>
                      <pre className="support-pre" style={{ margin: 0, fontSize: "0.75rem", maxHeight: "10rem", overflow: "auto" }}>
                        {jsonPrettyUi(portalOverview.rag.rag_config_json ?? {})}
                      </pre>
                    </div>
                    <div>
                      <span className="support-subhead" style={{ display: "block", marginBottom: "0.35rem" }}>
                        fallback_config_json
                      </span>
                      <pre className="support-pre" style={{ margin: 0, fontSize: "0.75rem", maxHeight: "8rem", overflow: "auto" }}>
                        {jsonPrettyUi(portalOverview.escalation.fallback_config_json ?? {})}
                      </pre>
                    </div>
                    <div>
                      <span className="support-subhead" style={{ display: "block", marginBottom: "0.35rem" }}>
                        handoff_config_json
                      </span>
                      <pre className="support-pre" style={{ margin: 0, fontSize: "0.75rem", maxHeight: "8rem", overflow: "auto" }}>
                        {jsonPrettyUi(portalOverview.escalation.handoff_config_json ?? {})}
                      </pre>
                    </div>
                    <div>
                      <span className="support-subhead" style={{ display: "block", marginBottom: "0.35rem" }}>
                        business_hours_json
                      </span>
                      <pre className="support-pre" style={{ margin: 0, fontSize: "0.75rem", maxHeight: "6rem", overflow: "auto" }}>
                        {jsonPrettyUi(portalOverview.escalation.business_hours_json ?? {})}
                      </pre>
                    </div>
                  </div>
                </details>
              </section>
            ) : (
              <p className="lead" style={{ marginBottom: "1rem", fontSize: "0.88rem", color: "var(--text-secondary)" }}>
                Overview API unavailable (check auth). You can still edit and save below.
              </p>
            )}

            <form className="stack" onSubmit={(e) => void saveConfig(e)}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
                <label>
                  <span>Default language</span>
                  <select value={defaultLang} onChange={(e) => setDefaultLang(e.target.value)}>
                    {langCatalog
                      .filter((o) => langs.includes(o.code))
                      .map((o) => (
                        <option key={o.code} value={o.code}>
                          {o.label}
                        </option>
                      ))}
                  </select>
                </label>
                <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.5rem 0.75rem" }}>
                  <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                    Supported reply languages
                  </legend>
                  <p className="lead" style={{ margin: "0 0 0.5rem", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                    Bot may answer in any language you enable. Detection picks the closest match; users typing Roman Hindi need Hindi or Hinglish enabled.
                  </p>
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem", paddingTop: "0.25rem" }}>
                    {langCatalog.map((o) => (
                      <label
                        key={o.code}
                        className="support-inline"
                        style={{
                          fontWeight: "normal",
                          fontSize: "0.9rem",
                          alignItems: "flex-start",
                          display: "flex",
                          gap: "0.5rem",
                          cursor: "pointer",
                        }}
                        title={o.description}
                      >
                        <input
                          type="checkbox"
                          style={{ marginTop: "0.2rem" }}
                          checked={langs.includes(o.code)}
                          onChange={() =>
                            setLangs((prev) => {
                              if (prev.includes(o.code)) {
                                if (prev.length <= 1) return prev;
                                return prev.filter((x) => x !== o.code);
                              }
                              return [...prev, o.code];
                            })
                          }
                        />
                        <span>
                          <strong style={{ display: "block" }}>{o.label}</strong>
                          <span style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                            {o.description}
                          </span>
                        </span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              </div>

              <label>
                <span>System prompt</span>
                <textarea
                  rows={5}
                  value={systemPrompt}
                  onChange={(e) => setSystemPrompt(e.target.value)}
                  placeholder="Instructions for the model…"
                />
              </label>

              {/* ── RAG retrieval settings ── */}
              <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.75rem 0.9rem" }}>
                <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  RAG retrieval settings
                </legend>
                {portalOverview && (
                  <p style={{ margin: "0 0 0.75rem", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                    Server defaults — top_k: <strong>{portalOverview.rag.global_defaults.top_k}</strong> · score_threshold: <strong>{portalOverview.rag.global_defaults.score_threshold}</strong> · hybrid_alpha: <strong>{portalOverview.rag.global_defaults.hybrid_alpha}</strong>. Leave blank to use server default.
                  </p>
                )}
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "0.75rem" }}>
                  <label>
                    <span>Top K results</span>
                    <input
                      type="number" min={1} max={20} step={1}
                      placeholder={String(portalOverview?.rag.global_defaults.top_k ?? 5)}
                      value={ragTopK}
                      onChange={(e) => setRagTopK(e.target.value === "" ? "" : Number(e.target.value))}
                    />
                  </label>
                  <label>
                    <span>Score threshold (0–1)</span>
                    <input
                      type="number" min={0} max={1} step={0.05}
                      placeholder={String(portalOverview?.rag.global_defaults.score_threshold ?? 0.4)}
                      value={ragScoreThreshold}
                      onChange={(e) => setRagScoreThreshold(e.target.value === "" ? "" : Number(e.target.value))}
                    />
                  </label>
                  <label>
                    <span>Hybrid alpha (0=BM25 · 1=vector)</span>
                    <input
                      type="number" min={0} max={1} step={0.1}
                      placeholder={String(portalOverview?.rag.global_defaults.hybrid_alpha ?? 0.5)}
                      value={ragHybridAlpha}
                      onChange={(e) => setRagHybridAlpha(e.target.value === "" ? "" : Number(e.target.value))}
                    />
                  </label>
                </div>
                <label style={{ marginTop: "0.75rem", display: "block" }}>
                  <span>Confidence strategy</span>
                  <select value={ragStrategy} onChange={(e) => setRagStrategy(e.target.value)}>
                    <option value="top">top — fallback if best score is below threshold (default)</option>
                    <option value="avg_top_k">avg_top_k — fallback if average of top-k is below threshold</option>
                    <option value="any_above">any_above — proceed if any score meets the threshold</option>
                  </select>
                </label>
              </fieldset>

              {/* ── Fallback messages ── */}
              <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.75rem 0.9rem" }}>
                <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  Fallback messages (when bot has no answer)
                </legend>
                <p style={{ margin: "0 0 0.75rem", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                  Sent when retrieval confidence is too low. Leave blank to use built-in defaults.
                </p>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
                  <label>
                    <span>English</span>
                    <textarea rows={2} value={fallbackEnglish} onChange={(e) => setFallbackEnglish(e.target.value)} placeholder="I'm sorry, I couldn't find relevant information to answer your question." />
                  </label>
                  <label>
                    <span>Hindi (हिंदी)</span>
                    <textarea rows={2} value={fallbackHindi} onChange={(e) => setFallbackHindi(e.target.value)} placeholder="माफ करें, मुझे आपके प्रश्न का उत्तर देने के लिए पर्याप्त जानकारी नहीं मिली।" />
                  </label>
                  <label>
                    <span>Hinglish</span>
                    <textarea rows={2} value={fallbackHinglish} onChange={(e) => setFallbackHinglish(e.target.value)} placeholder="Sorry, aapke question ka jawab dene ke liye relevant information nahi mili." />
                  </label>
                </div>
              </fieldset>

              {/* ── Handoff / escalation settings ── */}
              <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.75rem 0.9rem" }}>
                <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  Handoff / escalation settings
                </legend>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
                  <label>
                    <span>Human-request keywords <span style={{ fontWeight: 400, color: "var(--text-secondary)" }}>(comma-separated, added on top of built-in phrases)</span></span>
                    <input
                      type="text"
                      placeholder="escalate, speak to human, agent please"
                      value={handoffKeywordsStr}
                      onChange={(e) => setHandoffKeywordsStr(e.target.value)}
                    />
                  </label>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem", alignItems: "end" }}>
                    <label
                      style={{ display: "flex", gap: "0.6rem", alignItems: "flex-start", cursor: "pointer", userSelect: "none", fontWeight: "normal" }}
                    >
                      <input
                        type="checkbox"
                        checked={handoffOnLowConf}
                        onChange={(e) => setHandoffOnLowConf(e.target.checked)}
                        style={{ marginTop: "0.2rem", width: 16, height: 16, flexShrink: 0 }}
                      />
                      <span>
                        <strong>Escalate on low confidence</strong>
                        <span style={{ display: "block", fontSize: "0.8rem", color: "var(--text-secondary)", fontWeight: "normal" }}>
                          Trigger a handoff when the RAG score falls below the threshold.
                        </span>
                      </span>
                    </label>
                    <label>
                      <span>Low-confidence threshold (0–1)</span>
                      <input
                        type="number" min={0} max={1} step={0.05}
                        placeholder="0.2"
                        value={handoffLowConfThreshold}
                        disabled={!handoffOnLowConf}
                        onChange={(e) => setHandoffLowConfThreshold(e.target.value === "" ? "" : Number(e.target.value))}
                      />
                    </label>
                  </div>
                  <div>
                    <p style={{ margin: "0 0 0.5rem", fontSize: "0.82rem", fontWeight: 600 }}>
                      Handoff acknowledgement messages <span style={{ fontWeight: 400, color: "var(--text-secondary)" }}>(sent to customer when escalation is created)</span>
                    </p>
                    <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                      <label>
                        <span>English</span>
                        <input type="text" value={handoffAckEnglish} onChange={(e) => setHandoffAckEnglish(e.target.value)} placeholder="I'm connecting you to a human agent. Please wait a moment." />
                      </label>
                      <label>
                        <span>Hindi (हिंदी)</span>
                        <input type="text" value={handoffAckHindi} onChange={(e) => setHandoffAckHindi(e.target.value)} placeholder="मैं आपको एक मानव एजेंट से जोड़ रहा हूँ।" />
                      </label>
                      <label>
                        <span>Hinglish</span>
                        <input type="text" value={handoffAckHinglish} onChange={(e) => setHandoffAckHinglish(e.target.value)} placeholder="Aapko ek human agent se connect kar raha hoon." />
                      </label>
                    </div>
                  </div>
                </div>
              </fieldset>

              {/* ── Business hours ── */}
              <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.75rem 0.9rem" }}>
                <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  Business hours
                </legend>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem", marginBottom: "0.75rem" }}>
                  <label>
                    <span>Timezone</span>
                    <input type="text" placeholder="Asia/Kolkata" value={bhTimezone} onChange={(e) => setBhTimezone(e.target.value)} />
                  </label>
                  <label>
                    <span>Out-of-hours message</span>
                    <input type="text" placeholder="We're closed. We'll respond during business hours." value={bhOutOfHoursMsg} onChange={(e) => setBhOutOfHoursMsg(e.target.value)} />
                  </label>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
                  {(["monday","tuesday","wednesday","thursday","friday","saturday","sunday"] as const).map((day) => {
                    const d = bhSchedule[day]!;
                    return (
                      <div key={day} style={{ display: "grid", gridTemplateColumns: "130px 110px 110px auto", gap: "0.5rem", alignItems: "center" }}>
                        <label style={{ display: "flex", gap: "0.45rem", alignItems: "center", cursor: "pointer", userSelect: "none", fontWeight: d.enabled ? 600 : 400, margin: 0 }}>
                          <input
                            type="checkbox"
                            checked={d.enabled}
                            onChange={(e) => setBhSchedule((prev) => ({ ...prev, [day]: { ...prev[day]!, enabled: e.target.checked } }))}
                            style={{ width: 14, height: 14, flexShrink: 0 }}
                          />
                          <span style={{ textTransform: "capitalize" }}>{day}</span>
                        </label>
                        <label style={{ margin: 0 }}>
                          <span style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>Open</span>
                          <input
                            type="time" value={d.open} disabled={!d.enabled}
                            onChange={(e) => setBhSchedule((prev) => ({ ...prev, [day]: { ...prev[day]!, open: e.target.value } }))}
                            style={{ padding: "0.2rem 0.4rem", fontSize: "0.82rem" }}
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          <span style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>Close</span>
                          <input
                            type="time" value={d.close} disabled={!d.enabled}
                            onChange={(e) => setBhSchedule((prev) => ({ ...prev, [day]: { ...prev[day]!, close: e.target.value } }))}
                            style={{ padding: "0.2rem 0.4rem", fontSize: "0.82rem" }}
                          />
                        </label>
                        {!d.enabled && <span style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>Closed</span>}
                      </div>
                    );
                  })}
                </div>
              </fieldset>

              <label>
                <span>WhatsApp: auto-resume after manual messaging (minutes)</span>
                <input
                  type="number"
                  min={0}
                  max={1440}
                  value={agentInactivityMinutes}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === "") {
                      setAgentInactivityMinutes("");
                      return;
                    }
                    const n = Number(v);
                    if (Number.isFinite(n)) setAgentInactivityMinutes(n);
                  }}
                  placeholder="15"
                />
                <p className="lead" style={{ marginTop: "0.35rem", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                  When you message customers from the connected WhatsApp number, the bot pauses. After this many minutes without any further manual messages, it resumes replying automatically.
                </p>
              </label>

              {/* ── Twilio WhatsApp ── */}
              <fieldset style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", padding: "0.75rem 0.9rem" }}>
                <legend style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text-secondary)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  Twilio WhatsApp
                </legend>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
                  <label>
                    <span>WhatsApp sender number</span>
                    <input
                      type="text"
                      placeholder="whatsapp:+14155238886"
                      value={twilioWhatsAppNumber}
                      onChange={(e) => setTwilioWhatsAppNumber(e.target.value)}
                    />
                    <span style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
                      Twilio sender number in <code>whatsapp:+&lt;E.164&gt;</code> format (e.g. <code>whatsapp:+14155238886</code> for the Sandbox, or your verified Business number).
                    </span>
                  </label>

                  <div style={{ padding: "0.6rem 0.75rem", background: "var(--bg-muted, #f9fafb)", borderRadius: "var(--radius-xs, 4px)", border: "1px solid var(--border)" }}>
                    <p style={{ margin: "0 0 0.3rem", fontSize: "0.8rem", fontWeight: 600 }}>
                      Configure in Twilio Console:
                    </p>
                    <p style={{ margin: "0 0 0.35rem", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                      In your Twilio WhatsApp Sandbox (or phone number) settings, set <strong>When a message comes in</strong> to:
                    </p>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                      <code style={{ fontSize: "0.77rem", wordBreak: "break-all", flex: 1 }}>
                        https://yourdomain.com/api/v1/webhooks/twilio/messages
                      </code>
                      <button
                        type="button"
                        style={{ flexShrink: 0, fontSize: "0.75rem", padding: "0.2rem 0.5rem" }}
                        onClick={() => {
                          void navigator.clipboard.writeText("https://yourdomain.com/api/v1/webhooks/twilio/messages");
                          flash("Webhook URL copied.");
                        }}
                      >
                        Copy
                      </button>
                    </div>
                    <p style={{ margin: "0.4rem 0 0", fontSize: "0.77rem", color: "var(--text-secondary)" }}>
                      HTTP method: <strong>POST</strong>. Each company uses its own Twilio account — set credentials below.
                    </p>
                  </div>

                  {/* ── Per-company Twilio credentials ── */}
                  <div style={{ padding: "0.75rem 0.9rem", background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: "var(--radius-sm)" }}>
                    <p style={{ margin: "0 0 0.25rem", fontSize: "0.88rem", fontWeight: 700 }}>
                      Twilio credentials
                      {twilioHasSavedToken && (
                        <span style={{ marginLeft: "0.6em", fontWeight: 400, fontSize: "0.8rem", color: "var(--success, #065f46)" }}>
                          ✓ Auth token saved
                        </span>
                      )}
                    </p>
                    <p style={{ margin: "0 0 0.75rem", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                      Account SID and Auth Token are stored encrypted per-company. Required to send and receive messages.
                    </p>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
                      <label>
                        <span>Account SID</span>
                        <input
                          type="text"
                          placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                          value={twilioAccountSid}
                          onChange={(e) => setTwilioAccountSid(e.target.value)}
                          autoComplete="off"
                        />
                      </label>
                      <label>
                        <span>Auth Token</span>
                        <input
                          type="password"
                          placeholder={twilioHasSavedToken ? "(stored — paste new value to replace)" : "your_auth_token"}
                          value={twilioAuthToken}
                          onChange={(e) => setTwilioAuthToken(e.target.value)}
                          autoComplete="new-password"
                        />
                      </label>
                    </div>
                    {twilioCredErr && <p className="error" style={{ marginTop: "0.5rem" }}>{twilioCredErr}</p>}
                    {twilioCredOk && <p className="success-inline" style={{ marginTop: "0.5rem" }}>{twilioCredOk}</p>}
                    <button
                      type="button"
                      className="primary"
                      disabled={twilioCredBusy || !twilioAccountSid.trim() || !twilioAuthToken.trim() || !twilioWhatsAppNumber.trim()}
                      style={{ marginTop: "0.75rem" }}
                      title={!twilioWhatsAppNumber.trim() ? "Fill in the sender number above first" : undefined}
                      onClick={() => {
                        setTwilioCredBusy(true);
                        setTwilioCredErr(null);
                        setTwilioCredOk(null);
                        void (async () => {
                          try {
                            const result = await saveTwilioConfig(accessToken, companyId, {
                              twilio_whatsapp_number: twilioWhatsAppNumber.trim(),
                              twilio_account_sid: twilioAccountSid.trim(),
                              twilio_auth_token: twilioAuthToken,
                              enable_twilio_provider: true,
                            });
                            setTwilioHasSavedToken(result.has_twilio_auth_token);
                            setTwilioAccountSid(result.twilio_account_sid ?? "");
                            setTwilioAuthToken("");
                            setTwilioCredOk("Twilio credentials saved and encrypted.");
                          } catch (e) {
                            setTwilioCredErr(e instanceof Error ? e.message : "Save failed");
                          } finally {
                            setTwilioCredBusy(false);
                          }
                        })();
                      }}
                    >
                      {twilioCredBusy ? "Saving…" : "Save Twilio credentials"}
                    </button>
                  </div>
                </div>
              </fieldset>

              <label
                className="support-inline"
                style={{ display: "flex", alignItems: "center", gap: "0.6rem", cursor: "pointer", userSelect: "none" }}
              >
                <input
                  type="checkbox"
                  checked={configActive}
                  onChange={(e) => setConfigActive(e.target.checked)}
                  style={{ width: 16, height: 16 }}
                />
                <span>
                  <strong>Config active</strong>
                  <span style={{ display: "block", fontSize: "0.8rem", color: "var(--text-secondary)", fontWeight: "normal" }}>
                    Uncheck to pause the bot for this company without deactivating the company account.
                  </span>
                </span>
              </label>

              {config && (
                <p className="lead" style={{ fontSize: "0.82rem" }}>
                  Provider: <code style={{ background: "var(--accent-soft, #eff6ff)", color: "var(--accent)", padding: "0.1em 0.35em", borderRadius: "3px" }}>Twilio</code>
                  {" · "}Weaviate: <code>{config.weaviate_collection}</code>
                  {(config.twilio_whatsapp_number || twilioWhatsAppNumber) && (
                    <> · Number: <code>{config.twilio_whatsapp_number || twilioWhatsAppNumber}</code></>
                  )}
                </p>
              )}

              <div>
                <button className="primary" type="submit" disabled={busy}>
                  Save configuration
                </button>
              </div>
            </form>
          </div>
        )}

        {/* ── Documents ── */}
        {tab === "documents" && (
          <div className="tab-panel">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
              <p className="lead" style={{ margin: 0 }}>
                {docs ? `${docs.total} document${docs.total !== 1 ? "s" : ""}` : "Loading…"}
              </p>
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.5rem",
                  padding: "0.55rem 1rem",
                  background: "var(--accent)",
                  color: "#fff",
                  borderRadius: "var(--radius-sm)",
                  cursor: busy ? "not-allowed" : "pointer",
                  fontWeight: 600,
                  fontSize: "0.9rem",
                  opacity: busy ? 0.55 : 1,
                }}
              >
                Upload file
                <input
                  type="file"
                  disabled={busy}
                  style={{ display: "none" }}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    void run(async () => {
                      await uploadDocument(accessToken, companyId, f);
                      flash("Uploaded successfully.");
                      await loadAll();
                      e.target.value = "";
                    });
                  }}
                />
              </label>
            </div>

            {docs && docs.documents.length === 0 && (
              <p className="lead" style={{ textAlign: "center", padding: "2rem" }}>No documents yet. Upload a file to get started.</p>
            )}

            {docs && docs.documents.length > 0 && (
              <div className="table-scroll">
              <table className="companies">
                <thead>
                  <tr>
                    <th>File name</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {docs.documents.map((d) => (
                    <tr key={d.id}>
                      <td style={{ fontWeight: 500 }}>{d.file_name}</td>
                      <td>
                        <span className={`badge ${d.status === "indexed" ? "badge--active" : d.status === "pending" ? "badge--draft" : "badge--inactive"}`}>
                          {d.status}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy}
                          onClick={() => void run(async () => {
                            await reindexDocument(accessToken, companyId, d.id);
                            flash("Re-index queued.");
                            await loadAll();
                          })}
                        >
                          Re-index
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </div>
        )}

        {/* ── Products ── */}
        {tab === "products" && (
          <div className="tab-panel">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
              <p className="lead" style={{ margin: 0 }}>
                {productTotal} product{productTotal !== 1 ? "s" : ""}
              </p>
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void run(async () => {
                    const res = await reindexAllProducts(accessToken, companyId) as BulkReindexResponse;
                    flash(res.message);
                    const pl = await listProducts(accessToken, companyId);
                    setProducts(pl.products);
                    setProductTotal(pl.total);
                  })}
                >
                  Reindex all
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => {
                    setProductForm({ name: "", is_active: true });
                    setProductPriceStr("{}");
                    setProductAttrsStr("{}");
                    setProductFormOpen(true);
                  }}
                >
                  + Add product
                </button>
              </div>
            </div>

            {/* Create / edit form */}
            {productFormOpen && (
              <div
                style={{
                  marginTop: "1rem",
                  padding: "1.25rem",
                  background: "var(--bg-base)",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-md)",
                }}
              >
                <h3 style={{ margin: "0 0 1rem", fontSize: "1rem", fontWeight: 700 }}>
                  {productForm.id ? "Edit product" : "New product"}
                </h3>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
                  <label>
                    <span>Name *</span>
                    <input
                      type="text"
                      value={productForm.name}
                      onChange={(e) => setProductForm((p) => ({ ...p, name: e.target.value }))}
                      placeholder="Product name"
                    />
                  </label>
                  <label>
                    <span>SKU</span>
                    <input
                      type="text"
                      value={productForm.sku ?? ""}
                      onChange={(e) => setProductForm((p) => ({ ...p, sku: e.target.value || null }))}
                      placeholder="ACC-001"
                    />
                  </label>
                  <label>
                    <span>Category</span>
                    <input
                      type="text"
                      value={productForm.category ?? ""}
                      onChange={(e) => setProductForm((p) => ({ ...p, category: e.target.value || null }))}
                      placeholder="Electronics, Accessories…"
                    />
                  </label>
                  <label className="support-inline" style={{ alignItems: "center", gap: "0.5rem", display: "flex", cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={productForm.is_active ?? true}
                      onChange={(e) => setProductForm((p) => ({ ...p, is_active: e.target.checked }))}
                      style={{ width: 16, height: 16 }}
                    />
                    <span>Active</span>
                  </label>
                </div>
                <label style={{ marginTop: "0.75rem", display: "block" }}>
                  <span>Description (gets embedded for RAG search)</span>
                  <textarea
                    rows={4}
                    value={productForm.description ?? ""}
                    onChange={(e) => setProductForm((p) => ({ ...p, description: e.target.value || null }))}
                    placeholder="Full product description…"
                  />
                </label>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem", marginTop: "0.75rem" }}>
                  <label>
                    <span>Price JSON</span>
                    <textarea
                      rows={3}
                      className="support-mono"
                      value={productPriceStr}
                      onChange={(e) => setProductPriceStr(e.target.value)}
                      placeholder='{"amount": 999, "currency": "INR"}'
                    />
                  </label>
                  <label>
                    <span>Attributes JSON</span>
                    <textarea
                      rows={3}
                      className="support-mono"
                      value={productAttrsStr}
                      onChange={(e) => setProductAttrsStr(e.target.value)}
                      placeholder='{"color": "Silver", "warranty": "1 year"}'
                    />
                  </label>
                </div>
                <div style={{ display: "flex", gap: "0.5rem", marginTop: "1rem" }}>
                  <button
                    type="button"
                    className="primary"
                    disabled={busy || !productForm.name.trim()}
                    onClick={() => void run(async () => {
                      let price: Record<string, unknown> | null = null;
                      let attrs: Record<string, unknown> | null = null;
                      try {
                        price = productPriceStr.trim() && productPriceStr !== "{}" ? JSON.parse(productPriceStr) as Record<string, unknown> : null;
                        attrs = productAttrsStr.trim() && productAttrsStr !== "{}" ? JSON.parse(productAttrsStr) as Record<string, unknown> : null;
                      } catch {
                        setErr("Invalid JSON in price or attributes.");
                        return;
                      }
                      if (productForm.id) {
                        await updateProduct(accessToken, companyId, productForm.id, {
                          ...productForm,
                          price_json: price,
                          attributes_json: attrs,
                        });
                      } else {
                        // Backend auto-indexes on create; no separate reindex call needed
                        await createProduct(accessToken, companyId, {
                          ...productForm,
                          price_json: price,
                          attributes_json: attrs,
                        });
                      }
                      const pl = await listProducts(accessToken, companyId);
                      setProducts(pl.products);
                      setProductTotal(pl.total);
                      setProductFormOpen(false);
                      flash(productForm.id ? "Product updated." : "Product created (auto-indexed).");
                    })}
                  >
                    {productForm.id ? "Save changes" : "Create & index"}
                  </button>
                  <button type="button" className="secondary" onClick={() => setProductFormOpen(false)}>
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {/* Product list */}
            {products.length === 0 && !productFormOpen && (
              <p className="lead" style={{ textAlign: "center", padding: "2rem" }}>
                No products yet. Click <strong>+ Add product</strong> to get started.
              </p>
            )}
            {products.length > 0 && (
              <div className="table-scroll table-scroll--wide" style={{ marginTop: "1rem" }}>
              <table className="companies">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>SKU</th>
                    <th>Category</th>
                    <th>Price</th>
                    <th>Indexed</th>
                    <th>Active</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {products.map((p) => (
                    <tr key={p.id}>
                      <td style={{ fontWeight: 500 }}>{p.name}</td>
                      <td><code style={{ fontSize: "0.78rem" }}>{p.sku ?? "—"}</code></td>
                      <td>{p.category ?? "—"}</td>
                      <td style={{ fontSize: "0.82rem" }}>
                        {p.price_json
                          ? `${(p.price_json as Record<string, unknown>)["currency"] ?? ""} ${(p.price_json as Record<string, unknown>)["amount"] ?? ""}`.trim()
                          : "—"}
                      </td>
                      <td>
                        <span className={`badge ${p.weaviate_indexed ? "badge--active" : "badge--draft"}`}>
                          {p.weaviate_indexed ? "yes" : "no"}
                        </span>
                      </td>
                      <td>
                        <span className={`badge ${p.is_active ? "badge--active" : "badge--inactive"}`}>
                          {p.is_active ? "active" : "inactive"}
                        </span>
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => {
                              setProductForm({
                                id: p.id,
                                name: p.name,
                                sku: p.sku,
                                category: p.category,
                                description: p.description,
                                is_active: p.is_active,
                              });
                              setProductPriceStr(jsonPretty(p.price_json ?? {}));
                              setProductAttrsStr(jsonPretty(p.attributes_json ?? {}));
                              setProductFormOpen(true);
                            }}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => void run(async () => {
                              const res = await reindexProduct(accessToken, companyId, p.id);
                              flash(res.success ? `Indexed: ${p.name}` : `Failed: ${res.message}`);
                              const pl = await listProducts(accessToken, companyId);
                              setProducts(pl.products);
                              setProductTotal(pl.total);
                            })}
                          >
                            Reindex
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            style={{ color: "var(--danger)" }}
                            onClick={() => void run(async () => {
                              if (!confirm(`Delete product "${p.name}"?`)) return;
                              await deleteProduct(accessToken, companyId, p.id);
                              flash(`Deleted: ${p.name}`);
                              const pl = await listProducts(accessToken, companyId);
                              setProducts(pl.products);
                              setProductTotal(pl.total);
                            })}
                          >
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </div>
        )}

        {/* ── WhatsApp ── */}
        {tab === "whatsapp" && (
          <div className="tab-panel">

            {/* ── Twilio WhatsApp ── */}
            <div
              style={{
                background: "var(--bg-base)",
                border: "1px solid var(--border)",
                borderRadius: "var(--radius-md)",
                padding: "1rem 1.15rem",
                marginBottom: "1.5rem",
              }}
            >
              <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.05rem", fontWeight: 700 }}>
                Twilio WhatsApp
              </h2>
              <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.88rem", color: "var(--text-secondary)" }}>
                Twilio delivers messages via the Twilio REST API — no QR code required. Configure the webhook URL in your Twilio console to start receiving messages.
              </p>

              {/* Sender number */}
              <div style={{ marginBottom: "0.85rem" }}>
                <p style={{ margin: "0 0 0.25rem", fontSize: "0.85rem", fontWeight: 600 }}>Sender number</p>
                <code style={{ fontSize: "0.9rem", userSelect: "all" }}>
                  {config?.twilio_whatsapp_number || twilioWhatsAppNumber || "(not set — configure in the Config tab)"}
                </code>
                <p style={{ margin: "0.3rem 0 0", fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                  Update in the <strong>Config</strong> tab under <em>Twilio WhatsApp</em>.
                </p>
              </div>

              {/* Inbound webhook URL */}
              <div style={{ padding: "0.75rem", background: "var(--bg-muted, #f9fafb)", border: "1px solid var(--border)", borderRadius: "var(--radius-xs, 4px)" }}>
                <p style={{ margin: "0 0 0.4rem", fontSize: "0.83rem", fontWeight: 700 }}>
                  Twilio Console → Sandbox / Phone number settings
                </p>
                <p style={{ margin: "0 0 0.4rem", fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                  Set <strong>When a message comes in</strong> to:
                </p>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <code style={{ fontSize: "0.8rem", wordBreak: "break-all", flex: 1 }}>
                    https://yourdomain.com/api/v1/webhooks/twilio/messages
                  </code>
                  <button
                    type="button"
                    style={{ flexShrink: 0, fontSize: "0.75rem", padding: "0.25rem 0.55rem" }}
                    onClick={() => {
                      void navigator.clipboard.writeText("https://yourdomain.com/api/v1/webhooks/twilio/messages");
                      flash("Webhook URL copied.");
                    }}
                  >
                    Copy
                  </button>
                </div>
                <p style={{ margin: "0.45rem 0 0", fontSize: "0.77rem", color: "var(--text-secondary)" }}>
                  HTTP method: <strong>POST</strong>.
                  Sandbox: join the sandbox on{" "}
                  <a href="https://console.twilio.com/us1/develop/sms/try-it-out/whatsapp-learn" target="_blank" rel="noreferrer" style={{ color: "var(--accent)" }}>
                    console.twilio.com
                  </a>{" "}
                  first. For a Business number, verify it and configure the webhook in your Twilio phone number's messaging settings.
                </p>
              </div>
            </div>

            {/* ── Weaviate collection ── */}
            <div
              style={{
                background: "var(--bg-base)",
                border: "1px solid var(--border)",
                borderRadius: "var(--radius-md)",
                padding: "1rem 1.15rem",
                marginBottom: "1.5rem",
              }}
            >
              <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.05rem", fontWeight: 700 }}>
                Weaviate vector collection
              </h2>
              <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.88rem" }}>
                Collection name:{" "}
                <code style={{ userSelect: "all" }}>
                  {config?.weaviate_collection ?? portalOverview?.integration.weaviate_collection ?? "—"}
                </code>
              </p>
              <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                Click <strong>Ensure collection</strong> to create the Weaviate collection if it is
                missing (safe to call even if it already exists). This also marks the readiness gate as
                satisfied. You need to do this before uploading documents if onboarding failed.
              </p>
              <p className="lead" style={{ margin: "0 0 0.75rem", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                To create manually in Weaviate, use class name above with properties:{" "}
                <code>document_id, company_id, chunk_index (int), chunk_text, file_name, s3_key</code>
                {" "}— all text unless noted.
              </p>
              <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      const res = await weaviateEnsureCollection(accessToken, companyId);
                      setWeaviateResult(res);
                      flash(res.created ? "Collection created." : "Collection already existed.");
                      await loadAll();
                    })
                  }
                >
                  Ensure collection
                </button>
                {weaviateResult && (
                  <span
                    style={{
                      fontSize: "0.87rem",
                      padding: "0.3rem 0.65rem",
                      borderRadius: "var(--radius-sm)",
                      background: weaviateResult.created ? "var(--success-bg, #d1fae5)" : "var(--bg-raised)",
                      color: weaviateResult.created ? "var(--success, #065f46)" : "var(--text-secondary)",
                    }}
                  >
                    {weaviateResult.created
                      ? `✓ Created: ${weaviateResult.collection_name}`
                      : `Already existed: ${weaviateResult.collection_name}`}
                  </span>
                )}
              </div>
            </div>
          </div>
        )}

        {/* ── Handoffs ── */}
        {tab === "handoffs" && (
          <div className="tab-panel">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap" }}>
              <p className="lead" style={{ margin: 0 }}>
                {handoffs.length} handoff{handoffs.length !== 1 ? "s" : ""}
              </p>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void run(async () => {
                  setHandoffs(await listCompanyHandoffs(accessToken, companyId));
                })}
              >
                Refresh handoffs
              </button>
            </div>

            {handoffs.length === 0 && (
              <p className="lead" style={{ textAlign: "center", padding: "2rem" }}>No handoffs.</p>
            )}

            {handoffs.length > 0 && (
              <div className="table-scroll">
              <table className="companies">
                <thead>
                  <tr>
                    <th>Status</th>
                    <th>Conversation</th>
                    <th>Assign agent</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {handoffs.map((h) => (
                    <tr key={h.id}>
                      <td>
                        <span className={`badge ${h.status === "open" ? "badge--draft" : h.status === "assigned" ? "badge--active" : "badge--inactive"}`}>
                          {h.status}
                        </span>
                      </td>
                      <td><code style={{ fontSize: "0.78rem" }}>{h.conversation_id.slice(0, 13)}…</code></td>
                      <td>
                        <input
                          type="text"
                          placeholder="agent_id"
                          style={{ width: "100%", minWidth: 120 }}
                          value={assignByHandoff[h.id] ?? ""}
                          onChange={(e) => setAssignByHandoff((prev) => ({ ...prev, [h.id]: e.target.value }))}
                        />
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => void run(async () => {
                              const aid = assignByHandoff[h.id]?.trim();
                              if (!aid) return;
                              await assignHandoff(accessToken, h.id, aid);
                              flash("Assigned.");
                              setHandoffs(await listCompanyHandoffs(accessToken, companyId));
                            })}
                          >
                            Assign
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => void run(async () => {
                              await resolveHandoff(accessToken, h.id);
                              flash("Resolved.");
                              setHandoffs(await listCompanyHandoffs(accessToken, companyId));
                            })}
                          >
                            Resolve
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}

            <div style={{ background: "var(--bg-base)", borderRadius: "var(--radius-md)", padding: "1.25rem", border: "1px solid var(--border)", marginTop: "0.5rem" }}>
              <h3 style={{ margin: "0 0 1rem", fontSize: "1rem", fontWeight: 700 }}>Conversation actions</h3>
              <div className="grid-responsive">
                <div className="stack" style={{ gap: "0.5rem" }}>
                  <label>
                    <span>Request handoff for conversation</span>
                    <input
                      type="text"
                      value={convIdHandoff}
                      onChange={(e) => setConvIdHandoff(e.target.value)}
                      placeholder="conversation UUID"
                    />
                  </label>
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy || !convIdHandoff.trim()}
                    onClick={() => void run(async () => {
                      await requestConversationHandoff(accessToken, convIdHandoff.trim());
                      flash("Handoff created.");
                      setHandoffs(await listCompanyHandoffs(accessToken, companyId));
                    })}
                  >
                    Request handoff
                  </button>
                </div>
                <div className="stack" style={{ gap: "0.5rem" }}>
                  <label>
                    <span>Resume bot for conversation</span>
                    <input
                      type="text"
                      value={convIdResume}
                      onChange={(e) => setConvIdResume(e.target.value)}
                      placeholder="conversation UUID"
                    />
                  </label>
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy || !convIdResume.trim()}
                    onClick={() => void run(async () => {
                      await resumeConversationBot(accessToken, convIdResume.trim());
                      flash("Bot mode resumed.");
                    })}
                  >
                    Resume bot
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ── Analytics ── */}
        {tab === "analytics" && (
          <div className="tab-panel">
            <div style={{ display: "flex", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
              <label className="support-inline" style={{ gap: "0.5rem" }}>
                <span className="support-period-label">Period:</span>
                <select
                  value={periodDays}
                  style={{ width: "auto" }}
                  onChange={(e) => setPeriodDays(Number(e.target.value))}
                >
                  <option value={7}>7 days</option>
                  <option value={30}>30 days</option>
                  <option value={90}>90 days</option>
                </select>
              </label>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void loadAnalytics()}
              >
                Refresh analytics
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => {
                  const ts = new Date().toISOString().replaceAll(":", "-");
                  downloadXlsx(`analytics-${companyId}-${periodDays}d-${ts}.xlsx`, {
                    overview,
                    languages: analyticsLang,
                    fallbacks: analyticsFb,
                    handoffs: analyticsHo,
                    top_queries: analyticsTQ,
                    products: productAnalytics,
                  });
                }}
              >
                Download XLSX
              </button>
            </div>

            {analyticsLoading && (
              <p className="analytics-updating-hint">
                <Spinner size="sm" label="Updating" />
                <span>Updating analytics…</span>
              </p>
            )}

            {/* Overview KPIs */}
            {overview && typeof overview === "object" ? (
              <div style={{ marginTop: "1rem" }}>
                <h3 className="support-subhead">Overview</h3>
                {(() => {
                  const o = overview as Record<string, unknown>;
                  const kpis = [
                    { label: "Customer msgs", value: n(o.total_customer_messages) },
                    { label: "Bot msgs", value: n(o.total_bot_messages) },
                    { label: "Fallbacks", value: n(o.total_fallback_messages) },
                    { label: "Handoffs", value: n(o.total_handoffs) },
                    { label: "Active convs", value: n(o.active_conversations) },
                    { label: "Fallback rate", value: `${(n(o.fallback_rate) * 100).toFixed(1)}%` },
                    { label: "Handoff rate", value: `${(n(o.handoff_rate) * 100).toFixed(1)}%` },
                  ];
                  return (
                    <div className="kpi-grid">
                      {kpis.map((k) => (
                        <div key={k.label} className="kpi-tile">
                          <div className="kpi-tile__label">{k.label}</div>
                          <div className="kpi-tile__value">{String(k.value)}</div>
                        </div>
                      ))}
                    </div>
                  );
                })()}
              </div>
            ) : analyticsLoading ? (
              <div style={{ marginTop: "1rem" }}>
                <h3 className="support-subhead">Overview</h3>
                <div className="section-loader">
                  <Spinner size="md" label="Loading overview" />
                  <span>Loading overview…</span>
                </div>
              </div>
            ) : (
              <div style={{ marginTop: "1rem" }}>
                <h3 className="support-subhead">Overview</h3>
                <pre className="support-pre">{overview == null ? "— no data —" : jsonPrettyUi(overview)}</pre>
              </div>
            )}

            {/* Languages */}
            <div style={{ marginTop: "1rem" }}>
              <h3 className="support-subhead">Languages</h3>
              {analyticsLang && typeof analyticsLang === "object" ? (
                (() => {
                  const a = analyticsLang as Record<string, unknown>;
                  const breakdown = Array.isArray(a.breakdown) ? (a.breakdown as Array<Record<string, unknown>>) : [];
                  const pieData = breakdown.map((b) => ({
                    name: String(b.language ?? "unknown"),
                    value: n(b.count),
                    pct: n(b.percentage),
                  }));
                  return (
                    <div className="analytics-split">
                      <div className="chart-card chart-card--tall" style={{ height: 260 }}>
                        <ResponsiveContainer width="100%" height="100%">
                          <PieChart>
                            <Tooltip />
                            <Legend />
                            <Pie data={pieData} dataKey="value" nameKey="name" outerRadius={90} label>
                              {pieData.map((_, i) => (
                                <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                              ))}
                            </Pie>
                          </PieChart>
                        </ResponsiveContainer>
                      </div>
                      <div className="table-scroll" style={{ border: "none", background: "var(--bg-base)" }}>
                        <table className="companies" style={{ fontSize: "0.86rem" }}>
                          <thead>
                            <tr><th>Language</th><th>Count</th><th>%</th></tr>
                          </thead>
                          <tbody>
                            {pieData.length === 0 ? (
                              <tr><td colSpan={3} style={{ color: "var(--text-secondary)" }}>—</td></tr>
                            ) : pieData.map((r) => (
                              <tr key={r.name}>
                                <td style={{ fontWeight: 600 }}>{r.name}</td>
                                <td>{r.value}</td>
                                <td>{(r.pct * 100).toFixed(1)}%</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })()
              ) : analyticsLoading ? (
                <div className="section-loader">
                  <Spinner size="md" label="Loading languages" />
                  <span>Loading languages…</span>
                </div>
              ) : (
                <pre className="support-pre">{analyticsLang == null ? "— no data —" : jsonPrettyUi(analyticsLang)}</pre>
              )}
            </div>

            {/* Fallbacks */}
            <div style={{ marginTop: "1rem" }}>
              <h3 className="support-subhead">Fallbacks</h3>
              {analyticsFb && typeof analyticsFb === "object" ? (
                (() => {
                  const f = analyticsFb as Record<string, unknown>;
                  const top = Array.isArray(f.top_fallback_queries) ? (f.top_fallback_queries as Array<Record<string, unknown>>) : [];
                  // repo returns list[dict], likely {query,count}. tolerate other keys.
                  const rows = top
                    .map((x) => ({
                      query: String((x.query ?? x.normalized_query ?? x.text ?? "unknown") as unknown),
                      count: n(x.count),
                    }))
                    .slice(0, 10);
                  return (
                    <div className="chart-card chart-card--tall" style={{ height: 280 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={rows} margin={{ left: 10, right: 10 }}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="query" hide />
                          <YAxis />
                          <Tooltip />
                          <Bar dataKey="count" fill="#ef4444" />
                        </BarChart>
                      </ResponsiveContainer>
                      <p className="lead" style={{ margin: "0.5rem 0 0", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                        Showing top fallback-triggering queries (top 10).
                      </p>
                    </div>
                  );
                })()
              ) : analyticsLoading ? (
                <div className="section-loader">
                  <Spinner size="md" label="Loading fallbacks" />
                  <span>Loading fallbacks…</span>
                </div>
              ) : (
                <pre className="support-pre">{analyticsFb == null ? "— no data —" : jsonPrettyUi(analyticsFb)}</pre>
              )}
            </div>

            {/* Handoffs */}
            <div style={{ marginTop: "1rem" }}>
              <h3 className="support-subhead">Handoffs</h3>
              {analyticsHo && typeof analyticsHo === "object" ? (
                (() => {
                  const h = analyticsHo as Record<string, unknown>;
                  const data = [
                    { name: "Pending", value: n(h.pending_count) },
                    { name: "Resolved", value: n(h.resolved_count) },
                    { name: "Cancelled", value: n(h.cancelled_count) },
                  ];
                  return (
                    <div className="chart-card" style={{ height: 240 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={data}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="name" />
                          <YAxis allowDecimals={false} />
                          <Tooltip />
                          <Bar dataKey="value" fill="#2563eb" />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  );
                })()
              ) : analyticsLoading ? (
                <div className="section-loader">
                  <Spinner size="md" label="Loading handoffs" />
                  <span>Loading handoffs…</span>
                </div>
              ) : (
                <pre className="support-pre">{analyticsHo == null ? "— no data —" : jsonPrettyUi(analyticsHo)}</pre>
              )}
            </div>

            {/* Top queries */}
            <div style={{ marginTop: "1rem" }}>
              <h3 className="support-subhead">Top queries</h3>
              {analyticsTQ && typeof analyticsTQ === "object" ? (
                (() => {
                  const t = analyticsTQ as Record<string, unknown>;
                  const top = Array.isArray(t.top_queries) ? (t.top_queries as Array<Record<string, unknown>>) : [];
                  const rows = top.slice(0, 10).map((x) => ({
                    query: String(x.query ?? "unknown"),
                    count: n(x.count),
                  }));
                  return (
                    <div className="chart-card chart-card--tall" style={{ height: 280 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={rows}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="query" hide />
                          <YAxis allowDecimals={false} />
                          <Tooltip />
                          <Bar dataKey="count" fill="#10b981" />
                        </BarChart>
                      </ResponsiveContainer>
                      <p className="lead" style={{ margin: "0.5rem 0 0", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                        Showing top customer queries (top 10).
                      </p>
                    </div>
                  );
                })()
              ) : analyticsLoading ? (
                <div className="section-loader">
                  <Spinner size="md" label="Loading top queries" />
                  <span>Loading top queries…</span>
                </div>
              ) : (
                <pre className="support-pre">{analyticsTQ == null ? "— no data —" : jsonPrettyUi(analyticsTQ)}</pre>
              )}
            </div>

            {/* Product analytics */}
            <div>
              <h3 className="support-subhead">Products — RAG interactions</h3>
              {analyticsLoading && !productAnalytics ? (
                <div className="section-loader" style={{ marginTop: "0.5rem" }}>
                  <Spinner size="md" label="Loading product analytics" />
                  <span>Loading product analytics…</span>
                </div>
              ) : !productAnalytics || productAnalytics.total_events === 0 ? (
                <p className="lead" style={{ fontSize: "0.88rem" }}>
                  No product events yet. Products must be indexed and queried via RAG to appear here.
                </p>
              ) : (
                <div className="grid-responsive" style={{ gap: "1rem" }}>
                  <div>
                    <h4 style={{ margin: "0 0 0.5rem", fontSize: "0.9rem", fontWeight: 600 }}>
                      Most asked about (retrieved)
                    </h4>
                    <div className="table-scroll">
                    <table className="companies" style={{ fontSize: "0.82rem" }}>
                      <thead>
                        <tr><th>Product</th><th>Retrieved</th><th>Convs</th></tr>
                      </thead>
                      <tbody>
                        {productAnalytics.top_retrieved.slice(0, 10).map((item) => (
                          <tr key={item.product_id}>
                            <td>{item.name}{item.sku ? <span style={{ color: "var(--text-secondary)", marginLeft: "0.35rem" }}>({item.sku})</span> : null}</td>
                            <td style={{ fontWeight: 600 }}>{item.retrieved_count}</td>
                            <td>{item.unique_conversations}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    </div>
                  </div>
                  <div>
                    <h4 style={{ margin: "0 0 0.5rem", fontSize: "0.9rem", fontWeight: 600 }}>
                      Most suggested by bot
                    </h4>
                    <div className="table-scroll">
                    <table className="companies" style={{ fontSize: "0.82rem" }}>
                      <thead>
                        <tr><th>Product</th><th>Suggested</th><th>Rate</th></tr>
                      </thead>
                      <tbody>
                        {productAnalytics.top_suggested.slice(0, 10).map((item) => (
                          <tr key={item.product_id}>
                            <td>{item.name}</td>
                            <td style={{ fontWeight: 600 }}>{item.suggested_count}</td>
                            <td style={{ color: item.suggestion_rate_pct >= 50 ? "var(--success, #065f46)" : "var(--text-secondary)" }}>
                              {item.suggestion_rate_pct}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
