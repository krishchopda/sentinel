import { useState } from 'react';
import { StyleSheet, Text, TextInput } from 'react-native';

import { Button, Card, Label } from '../components/ui';
import { colors } from '../theme';

export function SettingsScreen({ url, trader, onSave }: {
  url: string; trader: number; onSave: (url: string, trader: number) => void;
}) {
  const [u, setU] = useState(url);
  const [t, setT] = useState(String(trader));
  const valid = /^https?:\/\/.+/.test(u) && Number(t) >= 1 && Number(t) < 1000;
  return (
    <Card>
      <Label>Server</Label>
      <Text style={styles.help}>
        On a phone, use your computer's local IP (for example http://192.168.1.20:8000), not localhost.
      </Text>
      <TextInput value={u} onChangeText={setU} autoCapitalize="none" autoCorrect={false} style={styles.input} />
      <Label>Trader ID (1–999)</Label>
      <TextInput value={t} onChangeText={setT} keyboardType="number-pad" style={styles.input} />
      <Button title="Connect" disabled={!valid} onPress={() => onSave(u.trim(), Number(t))} />
    </Card>
  );
}

const styles = StyleSheet.create({
  help: { color: colors.muted, marginBottom: 8, lineHeight: 19 },
  input: {
    color: colors.text, borderWidth: 1, borderColor: colors.border, borderRadius: 10,
    padding: 10, marginBottom: 14, fontSize: 16,
  },
});
