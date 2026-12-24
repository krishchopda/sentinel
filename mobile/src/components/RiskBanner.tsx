import { StyleSheet, Text, View } from 'react-native';

import type { RiskReport } from '../api';
import { useCountdown } from '../hooks';
import { colors, riskColor } from '../theme';

/** Compact risk meter shown at the top of every screen. */
export function RiskBanner({ risk }: { risk: RiskReport | null }) {
  const left = useCountdown(Math.round(risk?.cooldown_seconds_left ?? 0));
  if (!risk) return null;
  const c = riskColor[risk.level];
  return (
    <View style={[styles.wrap, { borderColor: c }]}>
      <View style={styles.row}>
        <View style={[styles.dot, { backgroundColor: c }]} />
        <Text style={[styles.level, { color: c }]}>{risk.level.toUpperCase()}</Text>
        <View style={styles.bar}>
          <View style={[styles.fill, { width: `${risk.score}%`, backgroundColor: c }]} />
        </View>
        <Text style={styles.score}>{risk.score}</Text>
      </View>
      {left > 0 && (
        <Text style={styles.cooldown}>
          Cooldown: {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')} left. You can still close positions.
        </Text>
      )}
      {risk.alerts.slice(0, 2).map((a) => (
        <Text key={a.rule} style={styles.alert}>• {a.message}</Text>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { borderWidth: 1, borderRadius: 12, padding: 10, marginBottom: 12, backgroundColor: colors.card },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  dot: { width: 10, height: 10, borderRadius: 5 },
  level: { fontWeight: '800', fontSize: 13, width: 70 },
  bar: { flex: 1, height: 6, borderRadius: 3, backgroundColor: colors.border, overflow: 'hidden' },
  fill: { height: 6 },
  score: { color: colors.muted, width: 28, textAlign: 'right' },
  cooldown: { color: colors.text, marginTop: 8, fontWeight: '600' },
  alert: { color: colors.text, marginTop: 6, fontSize: 13 },
});
