import { useCallback, useEffect, useRef, useState } from 'react';

import type { Account, BookSnapshot, CopilotAnswer, RiskReport, SentinelApi } from './api';

export type ConnState = 'connecting' | 'live' | 'reconnecting';

/** A WebSocket that reconnects with backoff and hands each JSON message to onMessage. */
function useLiveSocket<T>(url: string, onMessage: (msg: T) => void): ConnState {
  const [state, setState] = useState<ConnState>('connecting');
  const handler = useRef(onMessage);
  handler.current = onMessage;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(url);
      ws.onopen = () => { retry = 0; setState('live'); };
      ws.onmessage = (e) => {
        try { handler.current(JSON.parse(String(e.data)) as T); } catch { /* ignore bad frames */ }
      };
      ws.onclose = () => {
        if (closed) return;
        setState('reconnecting');
        timer = setTimeout(connect, Math.min(5000, 500 * 2 ** retry++));
      };
      ws.onerror = () => ws?.close();
    };
    connect();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, [url]);

  return state;
}

export function useMarket(api: SentinelApi) {
  const [book, setBook] = useState<BookSnapshot | null>(null);
  const conn = useLiveSocket<BookSnapshot>(api.wsUrl('/ws/market'), (m) => {
    if (m.type === 'book') setBook(m);
  });
  return { book, conn };
}

export interface Nudge { text: string; at: number }

/** Messages on /ws/alerts: a risk report, or a proactive copilot nudge. */
type AlertMessage = (RiskReport & { type: 'risk' }) | (CopilotAnswer & { type: 'copilot' });

/** Live risk reports plus proactive copilot nudges, both pushed by the server. */
export function useRisk(api: SentinelApi) {
  const [risk, setRisk] = useState<RiskReport | null>(null);
  const [nudge, setNudge] = useState<Nudge | null>(null);
  useLiveSocket<AlertMessage>(
    api.wsUrl(`/ws/alerts/${api.trader}`),
    (m) => {
      if (m.type === 'risk') setRisk(m);
      else if (m.type === 'copilot' && m.text) setNudge({ text: m.text, at: Date.now() });
    },
  );
  return { risk, setRisk, nudge, dismissNudge: () => setNudge(null) };
}

/** Account refreshes every second and immediately after each order. */
export function useAccount(api: SentinelApi) {
  const [account, setAccount] = useState<Account | null>(null);
  const refresh = useCallback(() => { api.account().then(setAccount).catch(() => {}); }, [api]);
  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 1000);
    return () => clearInterval(id);
  }, [refresh]);
  return { account, refresh };
}

/** Counts a cooldown down locally between server updates. */
export function useCountdown(seconds: number) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    setLeft(seconds);
    if (seconds <= 0) return;
    const id = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(id);
  }, [seconds]);
  return left;
}
