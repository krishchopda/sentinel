import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { ApiError, fmtPrice, fmtUsd, type SentinelApi, type Side } from '../api';
import { Button, Card, Label } from '../components/ui';
import type { ConnState } from '../hooks';
import type { Account, BookSnapshot } from '../api';
import { colors, pnlColor } from '../theme';

interface Props {
  api: SentinelApi;
  book: BookSnapshot | null;
  conn: ConnState;
  account: Account | null;
  onOrderDone: () => void;
}

export function TradeScreen({ api, book, conn, account, onOrderDone }: Props) {
  const [qty, setQty] = useState(1);
  const [limit, setLimit] = useState<number | null>(null);   // null = market order
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; error: boolean } | null>(null);

  const send = async (side: Side) => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.placeOrder(side, qty, limit ?? undefined);
      const filled = r.fills.reduce((n, f) => n + f.qty, 0);
      const avg = filled ? r.fills.reduce((s, f) => s + f.price * f.qty, 0) / filled : 0;
      setMsg({
        error: false,
        text: filled
          ? `${side} ${filled} filled @ ${avg.toFixed(2)}${r.resting ? `, ${r.resting} resting` : ''}`
          : r.resting ? `${side} ${r.resting} resting @ ${fmtPrice(limit)}` : r.status,
      });
      onOrderDone();
    } catch (e) {
      setMsg({ error: true, text: e instanceof ApiError ? e.message : 'Could not reach the server' });
    } finally {
      setBusy(false);
    }
  };

  const asks = [...(book?.asks ?? [])].slice(0, 6).reverse();
  const bids = (book?.bids ?? []).slice(0, 6);
  const maxQty = Math.max(1, ...asks.map((l) => l.qty), ...bids.map((l) => l.qty));

  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 24 }}>
      <Card>
        <View style={styles.headRow}>
          <Text style={styles.symbol}>ES</Text>
          <Text style={styles.last}>{fmtPrice(book?.last)}</Text>
          <Text style={[styles.conn, { color: conn === 'live' ? colors.buy : colors.muted }]}>● {conn}</Text>
        </View>
        {account && (
          <View style={styles.acctRow}>
            <Stat label="Position" value={String(account.position)} />
            <Stat label="Avg" value={fmtPrice(account.avg_price)} />
            <Stat label="Open P&L" value={fmtUsd(account.unrealized)} color={pnlColor(account.unrealized)} />
            <Stat label="Net" value={fmtUsd(account.net)} color={pnlColor(account.net)} />
          </View>
        )}
      </Card>

      <Card>
        <Label>Order book · tap a price for a limit order</Label>
        {asks.map((l) => (
          <LevelRow key={`a${l.price}`} price={l.price} qty={l.qty} max={maxQty} side="Sell"
            selected={limit === l.price} onPress={() => setLimit(l.price)} />
        ))}
        <Text style={styles.spread}>
          spread {book?.best_bid != null && book?.best_ask != null
            ? (book.best_ask - book.best_bid).toFixed(2) : '—'}
        </Text>
        {bids.map((l) => (
          <LevelRow key={`b${l.price}`} price={l.price} qty={l.qty} max={maxQty} side="Buy"
            selected={limit === l.price} onPress={() => setLimit(l.price)} />
        ))}
      </Card>

      <Card>
        <View style={styles.ticketRow}>
          <Pressable onPress={() => setLimit(null)} style={[styles.chip, limit == null && styles.chipOn]}>
            <Text style={styles.chipText}>Market</Text>
          </Pressable>
          <Text style={styles.ticketType}>{limit == null ? 'at best price' : `limit @ ${fmtPrice(limit)}`}</Text>
          <View style={styles.qtyBox}>
            <Pressable onPress={() => setQty((q) => Math.max(1, q - 1))}><Text style={styles.qtyBtn}>−</Text></Pressable>
            <Text style={styles.qty}>{qty}</Text>
            <Pressable onPress={() => setQty((q) => Math.min(50, q + 1))}><Text style={styles.qtyBtn}>+</Text></Pressable>
          </View>
        </View>
        <View style={styles.btnRow}>
          <Button title={`Buy ${qty}`} color={colors.buy} onPress={() => send('Buy')} disabled={busy} />
          <Button title={`Sell ${qty}`} color={colors.sell} onPress={() => send('Sell')} disabled={busy} />
        </View>
        {msg && <Text style={[styles.msg, { color: msg.error ? colors.sell : colors.muted }]}>{msg.text}</Text>}
      </Card>

      <Card>
        <Label>Recent trades</Label>
        {(book?.trades ?? []).slice(-8).reverse().map((t, i) => (
          <View key={`${t.t}-${i}`} style={styles.tradeRow}>
            <Text style={{ color: t.aggressor === 'Buy' ? colors.buy : colors.sell, width: 70 }}>{t.price.toFixed(2)}</Text>
            <Text style={styles.muted}>{t.qty}</Text>
            <Text style={styles.muted}>{new Date(t.t * 1000).toLocaleTimeString()}</Text>
          </View>
        ))}
      </Card>
    </ScrollView>
  );
}

function Stat({ label, value, color = colors.text }: { label: string; value: string; color?: string }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={[styles.statValue, { color }]}>{value}</Text>
    </View>
  );
}

function LevelRow({ price, qty, max, side, selected, onPress }: {
  price: number; qty: number; max: number; side: Side; selected: boolean; onPress: () => void;
}) {
  const c = side === 'Buy' ? colors.buy : colors.sell;
  return (
    <Pressable onPress={onPress} style={[styles.level, selected && { borderColor: colors.accent }]}>
      <View style={[styles.depth, { width: `${(qty / max) * 100}%`, backgroundColor: c }]} />
      <Text style={[styles.levelPrice, { color: c }]}>{price.toFixed(2)}</Text>
      <Text style={styles.levelQty}>{qty}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  headRow: { flexDirection: 'row', alignItems: 'baseline', gap: 12 },
  symbol: { color: colors.muted, fontWeight: '700' },
  last: { color: colors.text, fontSize: 30, fontWeight: '800', flex: 1 },
  conn: { fontSize: 12 },
  acctRow: { flexDirection: 'row', marginTop: 12, gap: 8 },
  statLabel: { color: colors.muted, fontSize: 11 },
  statValue: { fontSize: 15, fontWeight: '700', marginTop: 2 },
  level: {
    flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 6, paddingHorizontal: 8,
    borderWidth: 1, borderColor: 'transparent', borderRadius: 6, overflow: 'hidden',
  },
  depth: { position: 'absolute', right: 0, top: 0, bottom: 0, opacity: 0.15 },
  levelPrice: { fontVariant: ['tabular-nums'], fontWeight: '600' },
  levelQty: { color: colors.text, fontVariant: ['tabular-nums'] },
  spread: { color: colors.muted, textAlign: 'center', marginVertical: 4, fontSize: 12 },
  ticketRow: { flexDirection: 'row', alignItems: 'center', marginBottom: 12, gap: 10 },
  chip: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8, borderWidth: 1, borderColor: colors.border },
  chipOn: { backgroundColor: colors.border },
  chipText: { color: colors.text },
  ticketType: { color: colors.muted, flex: 1 },
  qtyBox: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  qtyBtn: { color: colors.text, fontSize: 22, paddingHorizontal: 8 },
  qty: { color: colors.text, fontSize: 18, fontWeight: '700', minWidth: 24, textAlign: 'center' },
  btnRow: { flexDirection: 'row', gap: 10 },
  msg: { marginTop: 10 },
  tradeRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 3 },
  muted: { color: colors.muted },
});
