// Typed client for the Sentinel gateway (REST + WebSocket).

export type Side = 'Buy' | 'Sell';

export interface BookLevel { price: number; qty: number; orders: number }
export interface TradePrint { t: number; price: number; qty: number; aggressor: Side }
export interface BookSnapshot {
  type: 'book';
  t: number;
  symbol: string;
  bids: BookLevel[];
  asks: BookLevel[];
  best_bid: number | null;
  best_ask: number | null;
  last: number | null;
  trades: TradePrint[];
}

export interface Account {
  trader: number;
  position: number;
  avg_price: number | null;
  realized: number;
  unrealized: number;
  fees: number;
  net: number;
}

export type RiskLevel = 'calm' | 'caution' | 'tilt';
export interface RiskAlert { rule: string; severity: number; message: string; evidence: Record<string, unknown> }
export interface RiskReport {
  type?: 'risk';
  level: RiskLevel;
  score: number;
  alerts: RiskAlert[];
  stats: { day_pnl: number; loss_streak: number; orders_today: number; closed_trades: number };
  cooldown_seconds_left: number;
}

export interface CopilotAnswer {
  text: string;
  tool_calls: { tool: string; input: unknown; error?: string }[];
  input_tokens: number;
  output_tokens: number;
  stopped_early: boolean;
}

export interface OrderResult {
  id: number;
  status: string;
  fills: { price: number; qty: number }[];
  resting: number;
  cancelled: number;
  risk?: RiskReport;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export class SentinelApi {
  constructor(public baseUrl: string, public trader: number) {}

  private url(path: string) { return `${this.baseUrl.replace(/\/$/, '')}${path}`; }

  wsUrl(path: string) { return this.url(path).replace(/^http/, 'ws'); }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(this.url(path), {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = (body as { detail?: unknown }).detail;
      const msg = typeof d === 'string' ? d
        : d && typeof d === 'object' && 'message' in d ? String((d as { message: unknown }).message)
        : `Request failed (${res.status})`;
      throw new ApiError(res.status, msg);
    }
    return body as T;
  }

  placeOrder(side: Side, qty: number, price?: number) {
    return this.request<OrderResult>('/orders', {
      method: 'POST',
      body: JSON.stringify({ trader: this.trader, side, qty, ...(price ? { price } : {}) }),
    });
  }

  account() { return this.request<Account>(`/accounts/${this.trader}`); }

  risk() { return this.request<RiskReport>(`/risk/${this.trader}`); }

  settings() {
    return this.request<{ daily_loss_limit: number; cooldown_enabled: boolean; cooldown_minutes: number }>(
      `/risk/${this.trader}/settings`);
  }

  updateSettings(s: { daily_loss_limit?: number; cooldown_enabled?: boolean; cooldown_minutes?: number }) {
    return this.request<Record<string, unknown>>(`/risk/${this.trader}/settings`, {
      method: 'PUT', body: JSON.stringify(s),
    });
  }

  ask(question: string) {
    return this.request<CopilotAnswer>(`/copilot/${this.trader}`, {
      method: 'POST', body: JSON.stringify({ question }),
    });
  }
}

export const fmtPrice = (p: number | null | undefined) => (p == null ? '—' : p.toFixed(2));
export const fmtUsd = (v: number) =>
  `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
