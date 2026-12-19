// Обёртка над fetch: подставляет токен и выкидывает на вход при 401.
const TOKEN_KEY = "crm_token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");

  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && token) {
    tokenStore.clear();
    onUnauthorized();
  }
  if (!res.ok) {
    let message = `Ошибка ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* тело не JSON */
    }
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

export type User = { id: number; email: string; full_name: string; role: string };

export type Offer = {
  supplier: string;
  base_price: string;
  currency: string;
  rate: string;
  rate_date: string | null;
  price_rub: string;
  in_stock: boolean;
  lead_time_days: number | null;
};

export type Product = {
  id: number;
  model: string;
  brand: string;
  name: string;
  category: string;
  best_price_rub: string | null;
  offers: Offer[];
  is_analog: boolean;
};

export type SearchResult = { query: string; items: Product[]; analogs: Product[] };
