import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Switch, Text, TextInput, View } from 'react-native';

import { fmtUsd, type RiskReport, type SentinelApi } from '../api';
import { Button, Card, Label } from '../components/ui';
import type { Nudge } from '../hooks';
import { colors, pnlColor, riskColor } from '../theme';

export function RiskScreen({ api, risk, nudge, onDismissNudge }: {
  api: SentinelApi; risk: RiskReport | null; nudge: Nudge | null; onDismissNudge: () => void;
}) {
  const [limit, setLimit] = useState('500');
  const [cooldown, setCooldown] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  // Show the trader's real settings, not hard-coded defaults.
  useEffect(() => {
    api.settings().then((s) => {
      setLimit(String(s.daily_loss_limit));
      setCooldown(s.cooldown_enabled);
    }).catch(() => {});
  }, [api]);

  const save = async () => {
    const n = Number(limit);
    if (!Number.isFinite(n) || n <= 0) { setSaved('Enter a positive dollar amount.'); return; }
    try {
      await api.updateSettings({ daily_loss_limit: n, cooldown_enabled: cooldown });
      setSaved('Saved.');
    } catch {
      setSaved('Could not save. Is the server running?');
    }
  };

  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 24 }}>
      {nudge && (
        <Card style={{ borderColor: colors.accent }}>
          <Label>Sentinel noticed</Label>
          <Text style={styles.body}>{nudge.text}</Text>
          <Text style={styles.link} onPress={onDismissNudge}>Dismiss</Text>
        </Card>
      )}

      <Card>
        <Label>Today</Label>
        {risk ? (
          <View style={styles.statsRow}>
            <Stat label="Realized P&L" value={fmtUsd(risk.stats.day_pnl)} color={pnlColor(risk.stats.day_pnl)} />
            <Stat label="Losing streak" value={String(risk.stats.loss_streak)} />
            <Stat label="Orders" value={String(risk.stats.orders_today)} />
          </View>
        ) : <Text style={styles.muted}>Waiting for data…</Text>}
      </Card>

      <Card>
        <Label>What the tilt engine sees</Label>
        {!risk || risk.alerts.length === 0
          ? <Text style={styles.muted}>No warning signs. Nice, steady trading.</Text>
          : risk.alerts.map((a) => (
            <View key={a.rule} style={styles.alert}>
              <View style={[styles.sev, { backgroundColor: a.severity >= 35 ? riskColor.tilt : riskColor.caution }]} />
              <View style={{ flex: 1 }}>
                <Text style={styles.body}>{a.message}</Text>
                <Text style={styles.rule}>{a.rule.replace(/_/g, ' ')} · +{a.severity}</Text>
              </View>
            </View>
          ))}
      </Card>

      <Card>
        <Label>Your rules</Label>
        <Text style={styles.body}>Daily loss limit ($)</Text>
        <TextInput value={limit} onChangeText={setLimit} keyboardType="numeric" style={styles.input}
          placeholderTextColor={colors.muted} />
        <View style={styles.switchRow}>
          <View style={{ flex: 1 }}>
            <Text style={styles.body}>Cooldown when on tilt</Text>
            <Text style={styles.muted}>Blocks new positions for 10 minutes. Closing trades always allowed.</Text>
          </View>
          <Switch value={cooldown} onValueChange={setCooldown} />
        </View>
        <View style={{ flexDirection: 'row' }}><Button title="Save rules" onPress={save} /></View>
        {saved && <Text style={[styles.muted, { marginTop: 8 }]}>{saved}</Text>}
      </Card>
    </ScrollView>
  );
}

function Stat({ label, value, color = colors.text }: { label: string; value: string; color?: string }) {
  return (
    <View style={{ flex: 1 }}>
      <Text style={styles.muted}>{label}</Text>
      <Text style={[styles.big, { color }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  body: { color: colors.text, fontSize: 15, lineHeight: 21 },
  muted: { color: colors.muted, fontSize: 13 },
  link: { color: colors.accent, marginTop: 10, fontWeight: '600' },
  statsRow: { flexDirection: 'row', gap: 8 },
  big: { fontSize: 18, fontWeight: '800', marginTop: 4 },
  alert: { flexDirection: 'row', gap: 10, marginBottom: 12 },
  sev: { width: 4, borderRadius: 2 },
  rule: { color: colors.muted, fontSize: 12, marginTop: 2 },
  input: {
    color: colors.text, borderWidth: 1, borderColor: colors.border, borderRadius: 10,
    padding: 10, marginTop: 6, marginBottom: 14, fontSize: 16,
  },
  switchRow: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 14 },
});
