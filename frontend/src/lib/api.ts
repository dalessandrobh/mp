// Cliente HTTP do dashboard.
//
// A base é relativa de propósito: em produção o Traefik serve o front em / e o
// backend em /api no MESMO host, então não há origem cruzada nem CORS. No dev
// o Vite faz o mesmo desvio (ver vite.config.ts).
import { getAccessToken, signOut } from "./auth";

const API_BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(method: "GET" | "POST" | "PUT", path: string, body?: unknown): Promise<T> {
  const token = await getAccessToken();
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers: {
      Accept: "application/json",
      ...(body !== undefined && { "Content-Type": "application/json" }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });

  if ((response.status === 401 || response.status === 403) && token) {
    // 401: token recusado. 403: o e-mail saiu da lista do painel. Em ambos a sessão não vale.
    signOut();
  }
  if (!response.ok) {
    throw new ApiError(await errorMessage(response, path), response.status);
  }
  return (await response.json()) as T;
}

// O backend responde erros de regra como {error: {message}} (409 = "agora não pode").
async function errorMessage(response: Response, path: string): Promise<string> {
  try {
    const payload = await response.json();
    return payload?.error?.message ?? payload?.detail ?? `${response.status} em ${path}`;
  } catch {
    return `${response.status} em ${path}`;
  }
}

export const apiGet = <T>(path: string) => request<T>("GET", path);
export const apiPut = <T>(path: string, body?: unknown) => request<T>("PUT", path, body);
export const apiPost = <T>(path: string, body?: unknown) => request<T>("POST", path, body);

// ---------- tipos: espelham as respostas do backend ----------

// Decimais chegam como string para não perder precisão; null = dado ausente, nunca zero.
export type Decimal = string | null;

export type HealthResponse = {
  status: "ok" | "degraded";
  environment: string;
  database: "up" | "down";
  mode: {
    mock_marketplace: boolean;
    mock_ads: boolean;
    dry_run: boolean;
    ai_autonomy_level: number;
    autonomy_source: string;
    autonomy_required: { criar_campanha: number; publicar_pin_pela_api: number; mudar_portfolio_sozinho: number };
    autonomy_db_ignored: string | null;
    llm_enabled: boolean;
  };
};

export type Zone = "WINNER" | "PROMISING" | "INCONCLUSIVE" | "UNDERPERFORMER" | "NO_DATA";
export type Settlement = "PROVISIONAL" | "PARTIAL" | "SETTLED";

export type PortfolioItem = {
  product_id: number;
  title: string | null;
  state: string;
  tier: "EXPLORATION" | "EXPLOITATION";
  entered_at: string;
  allocated_daily_budget: string;
  zone: Zone;
  roi: Decimal;
  settlement: Settlement;
  clicks: number | null;
  days_in_test: number;
  last_update: string | null;
  no_data_reason: string | null;
  needs_review: boolean;
};

export type PortfolioResponse = {
  active_count: number;
  total_daily_budget: string;
  no_data_review_days: number;
  items: PortfolioItem[];
};

export type Sizing = {
  data_available: boolean;
  recommended_size: number | null;
  range_min: number;
  range_max: number;
  exploration_slots: number;
  exploitation_slots: number;
  days_to_decision: string | null;
  feasible: boolean;
  assumptions: Record<string, string | number | null>;
  warnings: string[];
};

type TierBudget = { cap: string; used: string; available: string };
export type BudgetStatus = {
  date: string;
  cap: string;
  used: string;
  available: string;
  tiers: { EXPLORATION: TierBudget; EXPLOITATION: TierBudget };
};

export type DailyRow = {
  metric_date: string;
  product_id: number;
  impressions: number | null;
  clicks: number | null;
  ad_spend: Decimal;
  conversions: number | null;
  revenue: Decimal;
  roi: Decimal;
  roas: Decimal;
  cost_data_available: boolean;
  revenue_data_available: boolean;
  settlement: Settlement;
};

export type PerformanceSummary = {
  window_days: number;
  rows: number;
  measured_rows: number;
  ad_spend: Decimal;
  revenue: Decimal;
  profit: Decimal;
  roi: Decimal;
  settled_rows: number;
};

export type Recommendation = {
  id: number;
  decision_type: string;
  subject_type: string;
  subject_id: string | null;
  subject_title: string | null;
  rationale: {
    action?: string;
    what?: string;
    why?: string;
    diagnosis?: string;
    replacement_hint?: string;
    data_used?: Record<string, unknown>;
    expired_reason?: string;
  };
  status: string;
  created_at: string;
};

export type Decision = {
  id: number;
  mode: "RECOMMEND" | "EXECUTE";
  decision_type: string;
  autonomy_level: number;
  dry_run: boolean;
  product_in: number | null;
  product_out: number | null;
  payload: { what?: string; why?: string; actor?: string; human_approved?: boolean };
  created_at: string;
};

export const getHealth = () => apiGet<HealthResponse>("/health");
export const getPortfolio = () => apiGet<PortfolioResponse>("/portfolio");
export const getSizing = () => apiGet<Sizing>("/portfolio/sizing");
export const getBudget = () => apiGet<BudgetStatus>("/budget/status");
export const getSummary = (days: number) =>
  apiGet<PerformanceSummary>(`/performance/summary?days=${days}`);
export const getDaily = (days: number) =>
  apiGet<{ items: DailyRow[] }>(`/performance/daily?days=${days}`);
export const getRecommendations = () =>
  apiGet<{ items: Recommendation[] }>("/recommendations?status=PENDING");
export const getDecisions = () => apiGet<{ items: Decision[] }>("/decisions?limit=30");
export const approveRecommendation = (id: number) =>
  apiPost<{ executed: boolean }>(`/recommendations/${id}/approve`);
export const rejectRecommendation = (id: number, reason?: string) =>
  apiPost<{ status: string }>(`/recommendations/${id}/reject`, { reason });

export type CampaignRow = {
  id: number;
  name: string;
  external_id: string | null;
  status: string;
  review_status: "UNREVIEWED" | "APPROVED" | "REJECTED" | "ARCHIVED";
  daily_budget: Decimal;
  reviewed_by: string | null;
  created_at: string;
};

export const getCampaigns = (reviewStatus?: string) =>
  apiGet<{ items: CampaignRow[] }>(
    `/campaigns${reviewStatus ? `?review_status=${reviewStatus}` : ""}`,
  );
export const reviewCampaign = (id: number, decision: "APPROVED" | "REJECTED") =>
  apiPost<{ review_status: string }>(`/campaigns/${id}/review`, { decision });

// ---------- fila de aprovação de pins ----------

export type PublishStatus =
  | "PENDING"
  | "APPROVED"
  | "REJECTED"
  | "PUBLISHED"
  | "BLOCKED"
  | "FAILED"
  | "SHEET_ERROR";

export type UnifiedStatus = "PENDENTE" | "APROVADO" | "PUBLICADO" | "ERRO" | "REJEITADO";

export type QueueItem = {
  creative_id: number;
  product_id: number;
  title: string | null;
  price: Decimal;
  commission_value: Decimal;
  image_url: string | null;
  headline: string | null;
  caption: string | null;
  created_at: string;
  status: PublishStatus;
  risk_blocked: boolean;
  risk_reason: string | null;
  unified_status: UnifiedStatus;
  unified_label: string;
  post_url: string | null;
  sheet_note: string | null;
  commission: string | null;
  priority: boolean;
  eligible: boolean;
  ineligible_reason: string | null;
  possible_duplicate: string | null;
};

export type QueueBatch = {
  eligible_pending: number;
  ineligible_pending: number;
  commission_sum: string;
  commission_mean: string | null;
  warning: string | null;
};
export type PublishingQueue = {
  window_days: number;
  awaiting: number;
  batch: QueueBatch;
  items: QueueItem[];
};

export const getPublishingQueue = () => apiGet<PublishingQueue>("/publishing/queue");
export const decidePublishing = (creativeIds: number[], decision: "APPROVED" | "REJECTED") =>
  apiPost<{ recorded: number; unchanged: number; already_posted: number }>(
    "/publishing/decisions",
    { creative_ids: creativeIds, decision },
  );

// ---------- parâmetros ----------

export type ParameterItem = {
  key: string;
  label: string;
  value: string;
  source: "banco" | "ambiente";
  note: string | null;
};
export type ParameterGroup = { title: string; items: ParameterItem[] };

export const getParameters = () => apiGet<{ groups: ParameterGroup[] }>("/parameters");

// ---------- produtos ----------

export type ProductSnapshot = {
  captured_at: string;
  price: Decimal;
  commission_rate: Decimal;
  commission_value: Decimal;
  rating: Decimal;
  rating_count: number | null;
  sales_volume: number | null;
  stock: number | null;
  // campo -> a API informou? É daqui que sai o "—" honesto: sem dado não é zero.
  data_available: Record<string, boolean>;
};

export type OpportunityScore = {
  score: Decimal;
  data_available: boolean;
  missing_fields: string[];
  algorithm_version: string;
  computed_at: string;
  components?: Record<
    string,
    { value: string | null; weight: string; available: boolean; note?: string; reason?: string }
  >;
};

/** Receita esperada por clique: comissão em dinheiro x taxa de conversão estimada.
 *  `data_available: false` significa que ainda é prior — nenhum clique próprio por trás. */
export type ExpectedValue = {
  ev_per_click: string;
  commission_value: string;
  cvr_estimate: string;
  cvr_lower: string;
  cvr_upper: string;
  clicks: number;
  conversions: number;
  momentum: string | null;
  prior_source: string;
  data_available: boolean;
  algorithm_version: string;
  computed_at: string;
  components?: Record<string, unknown>;
};

export type ProductRow = {
  id: number;
  title: string;
  product_url: string;
  image_url: string | null;
  marketplace: string;
  category: { id: string; name: string; named: boolean } | null;
  state: string;
  state_since: string;
  last_reason_code: string | null;
  last_actor: string | null;
  snapshot: ProductSnapshot | null;
  opportunity: OpportunityScore | null;
  expected_value: ExpectedValue | null;
};

export type ProductList = {
  total: number;
  counts: Record<string, number>;
  categories: { id: string; name: string; named: boolean; count: number }[];
  items: ProductRow[];
};

export type ProductDetail = {
  id: number;
  title: string;
  product_url: string;
  image_url: string | null;
  marketplace: string | null;
  category_path: string[] | null;
  category: { id: string; name: string; named: boolean } | null;
  first_seen_at: string;
  last_seen_at: string;
  state: string | null;
  state_since: string | null;
  history: {
    from_state: string | null;
    to_state: string;
    reason_code: string;
    reason_detail: string | null;
    actor: string;
    metrics_used: Record<string, unknown> | null;
    created_at: string;
  }[];
  snapshots: ProductSnapshot[];
  scores: OpportunityScore[];
  expected_values: ExpectedValue[];
  links: { sub_id: string; short_url: string | null; channel: string }[];
};

export type ProductQuery = {
  state?: string;
  q?: string;
  category?: string;
  sort: "ev" | "score" | "recent" | "commission" | "sales";
  limit: number;
  offset: number;
};

export const getProducts = (query: ProductQuery) => {
  const params = new URLSearchParams({
    sort: query.sort,
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.state) params.set("state", query.state);
  if (query.q) params.set("q", query.q);
  if (query.category) params.set("category", query.category);
  return apiGet<ProductList>(`/products?${params}`);
};
export const getProduct = (id: number) => apiGet<ProductDetail>(`/products/${id}`);

// ---------- link rastreado para divulgação manual ----------

export interface ManualLink {
  product_id: number;
  title: string | null;
  channel: string;
  sub_id: string;
  tracked_url: string;
}

export const createManualLink = (ref: string, channel: string) =>
  apiPost<ManualLink>("/links/manual", { ref, channel });

// Baixa a lista da vitrine como arquivo: precisa do token, então não dá para ser um <a href>.
export async function downloadShowcaseCsv(limit = 50): Promise<void> {
  const token = await getAccessToken();
  const response = await fetch(`${API_BASE}/links/showcase.csv?limit=${limit}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: "same-origin",
  });
  if ((response.status === 401 || response.status === 403) && token) signOut();
  if (!response.ok) {
    throw new ApiError(await errorMessage(response, "/links/showcase.csv"), response.status);
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = "vitrine.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export type PinCard = {
  creative_id: number;
  product_id: number;
  title: string;
  board: string | null;
  description: string;
  link: string;
  image_url: string;
  pin_it_url: string;
  posted: boolean;
  created_at: string;
  unified_status: UnifiedStatus;
  unified_label: string;
  post_url: string | null;
  sheet_note: string | null;
  commission: string | null;
  theme: string;
  price: string | null;
  title_before: string;
  image_original_url: string;
  image_price_url: string;
};

export type PinMeasurementRow = {
  key: string | number;
  label: string;
  pins: number;
  est_commission: string;
  outbound_clicks: number | null;
  sales: number | null;
  real_commission: string | null;
  epc: string | null;
};

export const getPins = () =>
  apiGet<{
    items: PinCard[];
    pending: number;
    pending_commission_sum: string;
    price_banner_enabled: boolean;
    calibration: {
      factor: string;
      source: string;
      orders: number;
      matched_orders: number;
      provisional: boolean;
      cap: string | null;
      observed_rate: string | null;
      catalog_median_rate: string | null;
    };
  }>("/pins/today");
export const getPinMeasurement = (by: "theme" | "product") =>
  apiGet<{ by: string; items: PinMeasurementRow[] }>(`/pins/measurement?by=${by}`);
export const syncPinsSheet = () =>
  apiPost<{ rows: number; matched: number; approved: number; published: number; unmatched: number; warnings: string[]; error: string | null }>("/pins/sync-sheet");
export const markPinPosted = (creativeId: number) =>
  apiPost<{ creative_id: number; marked: boolean }>(`/pins/${creativeId}/posted`);

export type AmazonPinsResult = {
  written: number;
  duplicates: number;
  errors: string[];
  sheet_error: string | null;
  preview: { title: string; description: string; board: string; link: string }[];
};

export const sendAmazonPins = (text: string, write: boolean) =>
  apiPost<AmazonPinsResult>("/amazon/pins", { text, write });

export type EarningsDay = {
  date: string;
  clicks: number | null;
  orders: number | null;
  order_value: string | null;
  commission_estimated: string | null;
  commission_settled: string | null;
  commission_unattributed: string | null;
  ad_spend: string | null;
  roi: string | null;
  covered: boolean;
};

export const getEarnings = (days: number) =>
  apiGet<{ items: EarningsDay[] }>(`/performance/earnings?days=${days}`);

// ---------- esteira de teste paga ----------

export type PaidCandidate = {
  candidate_id: number;
  marketplace: "mercadolivre" | "amazon";
  marketplace_label: string;
  title: string;
  category: string;
  reference_price: string;
  commission_pct: string;
  est_commission: string;
  estimate_note: string;
  priority: boolean;
  affiliate_url: string;
  image_url: string | null;
  rating: string | null;
  rating_count: number | null;
  discount_pct: number | null;
  learning_adjust: number;
  learning_note: string | null;
  score: number;
  text_rule: string | null;
};
export type PaidCandidates = {
  candidates: PaidCandidate[];
  total: number;
  excluded: Record<string, number>;
  floor: string;
  priority_from: string;
  warning: string | null;
};
export type PaidCandidateInput = {
  marketplace: string;
  title: string;
  category: string | null;
  reference_price: number;
  affiliate_url: string;
  commission_pct: number | null;
  image_url: string | null;
};
export type PaidFinanceDay = {
  date: string;
  marketplaces: Record<
    string,
    { label: string; spend: string | null; clicks: number | null; sales: number | null; real_commission: string | null }
  >;
};
export type PaidDaily = {
  day: string;
  impressions: number;
  spend: string;
  clicks: number;
  sales: number;
  real_commission: string | null;
};
export type PaidItem = {
  item_id: number;
  candidate_id: number | null;
  marketplace: string | null;
  marketplace_label: string | null;
  title: string | null;
  category: string | null;
  affiliate_url: string | null;
  spend_alert: string | null;
  status: string;
  started_on: string;
  est_commission: string | null;
  days: number;
  impressions: number;
  spend: string;
  clicks: number;
  sales: number;
  cpc: string | null;
  breakeven_cvr: string | null;
  real_commission: string | null;
  roi: string | null;
  out_of_stock: boolean;
  price_increased: boolean;
  recommendation: { code: string; label: string; reason: string };
  owner_decision: string | null;
  decision_reason: string | null;
  daily: PaidDaily[];
};
export type PaidRound = {
  id: number;
  name: string;
  started_on: string;
  ended_on: string | null;
  status: string;
  target_size: number;
  items: PaidItem[];
};
export type PaidRoundSummary = Omit<PaidRound, "items">;
export type PaidLearning = {
  marketplace_label: string;
  category: string;
  items: number;
  clicks: number;
  spend: string;
  sales: number;
  real_commission: string;
  roi: string | null;
  score_adjust: number;
  note: string;
};

export const getPaidCandidates = () => apiGet<PaidCandidates>("/paid-tests/candidates?limit=20");
export const getPaidRounds = () => apiGet<{ rounds: PaidRoundSummary[] }>("/paid-tests/rounds");
export const getPaidRound = (id: number) => apiGet<PaidRound>(`/paid-tests/rounds/${id}`);
export const createPaidRound = (name: string, started_on: string) =>
  apiPost<PaidRound>("/paid-tests/rounds", { name, started_on, target_size: 10 });
export const addPaidItems = (id: number, candidate_ids: number[]) =>
  apiPost<PaidRound>(`/paid-tests/rounds/${id}/items`, { candidate_ids });
export const registerPaidCandidate = (body: PaidCandidateInput) =>
  apiPost<PaidCandidate>("/paid-tests/candidates", body);
export const getPaidFinance = (days: number) =>
  apiGet<{ items: PaidFinanceDay[] }>(`/paid-tests/finance?days=${days}`);
export const getPaidReplacement = (id: number) =>
  apiGet<{ needed: number; proposed: PaidCandidate[] }>(`/paid-tests/rounds/${id}/replacement`);
export const closePaidRound = (id: number) => apiPost<PaidRound>(`/paid-tests/rounds/${id}/close`);
export const putPaidDaily = (itemId: number, body: Omit<PaidDaily, "spend" | "real_commission"> & {
  spend: number;
  real_commission: number | null;
}) => apiPut<PaidItem>(`/paid-tests/items/${itemId}/daily`, body);
export const putPaidFlags = (
  itemId: number,
  body: { out_of_stock?: boolean; price_increased?: boolean },
) => apiPut<PaidItem>(`/paid-tests/items/${itemId}/flags`, body);
export const decidePaidItem = (itemId: number, decision: string, reason: string) =>
  apiPost<PaidItem>(`/paid-tests/items/${itemId}/decision`, { decision, reason });
export const getPaidLearning = () => apiGet<{ categories: PaidLearning[] }>("/paid-tests/learning");

// KPI semanal (fase A): cliques de saída por canal e importação do relatório da Shopee.
export interface KpiChannelRow {
  channel: string;
  label: string;
  exit_clicks: number | null;
  mp_clicks: number | null;
  report_clicks: number | null;
  orders: number | null;
  commission: string | null;
}
export interface KpiWeek {
  week_start: string;
  exit_clicks: number | null;
  orders: number | null;
  commission: string | null;
  conversion: number | null;
  avg_commission: string | null;
  channels: KpiChannelRow[];
}
export interface KpiWeekly {
  weeks: KpiWeek[];
  ladder: number[];
  latest_exit_clicks: number | null;
  next_step: number;
  pct_of_next_step: number | null;
  last_report_day: string | null;
}
export interface ShopeeReportResult {
  dry_run: boolean;
  rows: number;
  inserted: number;
  updated: number;
  errors: string[];
  clicks: number;
  orders: number;
  commission: string;
  unattributed_rows: number;
  first_day: string | null;
  last_day: string | null;
}
export const getKpiWeekly = (weeks = 8) => apiGet<KpiWeekly>(`/kpi/weekly?weeks=${weeks}`);
export const importShopeeReport = (csv: string, dry_run: boolean) =>
  apiPost<ShopeeReportResult>("/kpi/shopee-report", { csv, dry_run });

// Hub de achadinhos (fase B).
export interface HubOffer {
  id: number;
  marketplace: string;
  source: string;
  title: string;
  category: string | null;
  price: string | null;
  rating: string | null;
  image_url: string | null;
  affiliate_url: string;
  est_commission: string | null;
  status: string;
  hold_reason: string | null;
  checked_at: string | null;
  expires_on: string | null;
}
export interface HubStatsDay {
  day: string;
  views: number;
  visitors: number;
  exit_clicks: number;
  exit_rate: number | null;
}
export interface HubStats {
  days: HubStatsDay[];
  top_offers: { offer_id: number; title: string; marketplace: string; exit_clicks: number }[];
}
export interface HubOfferInput {
  marketplace: string;
  title: string;
  category: string | null;
  price: number;
  affiliate_url: string;
  rating: number | null;
  image_url: string | null;
  expires_on: string | null;
}
export interface HubRefreshResult {
  selected: number;
  created: number;
  updated: number;
  expired: number;
  held: number;
  out_of_stock: number;
  manual_expired: number;
  warnings: string[];
}
export const getHubOffers = () => apiGet<{ items: HubOffer[] }>("/hub/offers");
export const getHubStats = () => apiGet<HubStats>("/hub/stats?days=14");
export const registerHubOffer = (body: HubOfferInput) => apiPost<HubOffer>("/hub/offers", body);
export const checkHubOffer = (
  id: number,
  body: { price: number | null; rating: number | null; in_stock: boolean },
) => apiPost<HubOffer>(`/hub/offers/${id}/check`, body);
export const releaseHubOffer = (id: number, price: number | null) =>
  apiPost<HubOffer>(`/hub/offers/${id}/release`, { price, rating: null });
export const removeHubOffer = (id: number) => apiPost<HubOffer>(`/hub/offers/${id}/remove`);
export const refreshHub = () => apiPost<HubRefreshResult>("/hub/refresh");

// Teste direto × hub (fase C).
export interface AbGroup {
  posts: number;
  exit_clicks: number | null;
  clicks_per_post: number | null;
  orders: number | null;
  commission: string | null;
}
export interface AbReport {
  test: {
    id: number;
    name: string;
    family: string;
    status: string;
    started_on: string;
    min_days: number;
    days_with_pair: number;
  };
  groups: { direto: AbGroup; hub: AbGroup };
  verdict: string;
  pairs: {
    day: string;
    group: string;
    title: string;
    theme: string;
    price: string | null;
    quality: string;
    link: string | null;
    on_sheet: boolean;
  }[];
}
export interface AbRunResult {
  notes: string[];
  sheet: { written?: number; duplicates?: number; error?: string };
  hub_selected: number;
  report: AbReport;
}
export const getAbTests = () => apiGet<{ items: AbReport[] }>("/ab-tests");
export const startAbTest = (min_days: number) =>
  apiPost<AbReport>("/ab-tests", { name: "Direto × hub no Instagram", family: "ig", min_days });
export const closeAbTest = (id: number) => apiPost<AbReport>(`/ab-tests/${id}/close`);
export const runAbToday = (id: number) => apiPost<AbRunResult>(`/ab-tests/${id}/run-today`);
