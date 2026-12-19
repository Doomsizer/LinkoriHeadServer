export interface PublicPlan {
  id: number;
  code: string;
  name: string;
  description: string;
  duration_days: number;
  price_kopeks: number;
  original_price_kopeks?: number;
  discount_percent?: number;
  discount_label?: string;
  discount_ends_at?: string | null;
  max_devices: number;
  traffic_limit_gb: number | null;
  is_trial: boolean;
}

export interface PublicHoliday {
  active: boolean;
  name?: string;
  theme_enabled: boolean;
  banner_title: string;
  banner_text: string;
  discount_percent: number;
  discount_label: string;
  starts_at?: string | null;
  ends_at?: string | null;
}

export interface LegalDocumentItem {
  title: string;
  url: string;
  text: string;
}

export interface LegalDocsResponse {
  updated_at: string;
  support_telegram: string;
  support_email: string;
  max_transaction_rub: number;
  privacy_policy: LegalDocumentItem;
  terms_of_service: LegalDocumentItem;
}

const FALLBACK_PLANS: PublicPlan[] = [
  {
    id: 1,
    code: "1",
    name: "Ежемесячный",
    description: "",
    duration_days: 30,
    price_kopeks: 15000,
    max_devices: 10,
    traffic_limit_gb: null,
    is_trial: false,
  },
  {
    id: 2,
    code: "2",
    name: "Трехмесячный",
    description: "",
    duration_days: 90,
    price_kopeks: 39000,
    max_devices: 10,
    traffic_limit_gb: null,
    is_trial: false,
  },
  {
    id: 3,
    code: "3",
    name: "Годичный",
    description: "",
    duration_days: 365,
    price_kopeks: 120000,
    max_devices: 10,
    traffic_limit_gb: null,
    is_trial: false,
  },
  {
    id: 4,
    code: "trial_3d",
    name: "Пробный — 3 дня",
    description: "Только для новых пользователей. Попробуйте функционал нашего сервиса за символическую сумму :)",
    duration_days: 3,
    price_kopeks: 1000,
    max_devices: 3,
    traffic_limit_gb: null,
    is_trial: true,
  },
];

export function getInternalApiBase(): string {
  return (process.env.INTERNAL_API_URL || "http://django:8000").replace(/\/$/, "");
}

// Публичные данные меняются редко: кэшируем на 5 минут, чтобы главная
// отдавалась статически и не ждала Django на каждый запрос.
const PUBLIC_DATA_REVALIDATE_SECONDS = 300;

export async function fetchPublicPlans(): Promise<PublicPlan[]> {
  try {
    const res = await fetch(`${getInternalApiBase()}/api/billing/plans/`, {
      next: { revalidate: PUBLIC_DATA_REVALIDATE_SECONDS },
    });
    if (!res.ok) return FALLBACK_PLANS;
    const data = (await res.json()) as PublicPlan[];
    return Array.isArray(data) && data.length > 0 ? data : FALLBACK_PLANS;
  } catch {
    return FALLBACK_PLANS;
  }
}

export async function fetchLegalDocs(): Promise<LegalDocsResponse | null> {
  try {
    const res = await fetch(`${getInternalApiBase()}/api/billing/legal/`, {
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as LegalDocsResponse;
  } catch {
    return null;
  }
}

export interface PublicServerLocation {
  country_code: string;
  country_name?: string;
  servers: number;
  configs: number;
  latency_ms: number | null;
  lat?: number | null;
  lon?: number | null;
}

export interface PublicServerStats {
  total_servers: number;
  total_locations: number;
  has_latency: boolean;
  locations: PublicServerLocation[];
}

export async function fetchPublicServerStats(): Promise<PublicServerStats | null> {
  try {
    const res = await fetch(`${getInternalApiBase()}/api/nodes/`, {
      next: { revalidate: PUBLIC_DATA_REVALIDATE_SECONDS },
    });
    if (!res.ok) return null;
    const data = (await res.json()) as PublicServerStats;
    return Array.isArray(data.locations) ? data : null;
  } catch {
    return null;
  }
}