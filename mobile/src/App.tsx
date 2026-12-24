import { StatusBar } from 'expo-status-bar';
import { useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { SentinelApi } from './api';
import { RiskBanner } from './components/RiskBanner';
import { useAccount, useMarket, useRisk } from './hooks';
import { CopilotScreen } from './screens/CopilotScreen';
import { RiskScreen } from './screens/RiskScreen';
import { SettingsScreen } from './screens/SettingsScreen';
import { TradeScreen } from './screens/TradeScreen';
import { colors, riskColor } from './theme';

type Tab = 'trade' | 'risk' | 'copilot' | 'settings';
const TABS: { key: Tab; label: string }[] = [
  { key: 'trade', label: 'Trade' },
  { key: 'risk', label: 'Risk' },
  { key: 'copilot', label: 'Copilot' },
  { key: 'settings', label: 'Settings' },
];

export default function App() {
  const [server, setServer] = useState({ url: 'http://localhost:8000', trader: 1 });
  // Remount the live session when the server or trader changes so sockets reconnect cleanly.
  return (
    <SafeAreaProvider>
      <StatusBar style="light" />
      <Session key={`${server.url}|${server.trader}`} {...server}
        onChangeServer={(url, trader) => setServer({ url, trader })} />
    </SafeAreaProvider>
  );
}

function Session({ url, trader, onChangeServer }: {
  url: string; trader: number; onChangeServer: (url: string, trader: number) => void;
}) {
  const api = useMemo(() => new SentinelApi(url, trader), [url, trader]);
  const [tab, setTab] = useState<Tab>('trade');
  const { book, conn } = useMarket(api);
  const { account, refresh } = useAccount(api);
  const { risk, setRisk, nudge, dismissNudge } = useRisk(api);

  return (
    <SafeAreaView style={styles.root} edges={['top', 'left', 'right']}>
      <View style={styles.header}>
        <Text style={styles.title}>Sentinel</Text>
        <Text style={styles.sub}>trader {trader}</Text>
      </View>
      <View style={styles.body}>
        {tab !== 'settings' && <RiskBanner risk={risk} />}
        {tab === 'trade' && (
          <TradeScreen api={api} book={book} conn={conn} account={account}
            onOrderDone={() => { refresh(); api.risk().then(setRisk).catch(() => {}); }} />
        )}
        {tab === 'risk' && <RiskScreen api={api} risk={risk} nudge={nudge} onDismissNudge={dismissNudge} />}
        {tab === 'copilot' && <CopilotScreen api={api} />}
        {tab === 'settings' && <SettingsScreen url={url} trader={trader} onSave={onChangeServer} />}
      </View>
      <SafeAreaView edges={['bottom']} style={styles.tabBar}>
        {TABS.map((t) => {
          const on = t.key === tab;
          const alertDot = t.key === 'risk' && risk && risk.level !== 'calm';
          return (
            <Pressable key={t.key} onPress={() => setTab(t.key)} style={styles.tab} accessibilityRole="tab"
              accessibilityState={{ selected: on }}>
              <Text style={[styles.tabText, on && { color: colors.text }]}>{t.label}</Text>
              {alertDot && <View style={[styles.badge, { backgroundColor: riskColor[risk.level] }]} />}
            </Pressable>
          );
        })}
      </SafeAreaView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: { flexDirection: 'row', alignItems: 'baseline', gap: 8, paddingHorizontal: 16, paddingVertical: 10 },
  title: { color: colors.text, fontSize: 22, fontWeight: '800' },
  sub: { color: colors.muted },
  body: { flex: 1, paddingHorizontal: 12 },
  tabBar: {
    flexDirection: 'row', borderTopWidth: 1, borderTopColor: colors.border, backgroundColor: colors.card,
  },
  tab: { flex: 1, alignItems: 'center', paddingVertical: 12 },
  tabText: { color: colors.muted, fontWeight: '600' },
  badge: { position: 'absolute', top: 8, right: '28%', width: 8, height: 8, borderRadius: 4 },
});
