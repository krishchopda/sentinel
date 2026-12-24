import { useRef, useState } from 'react';
import { ActivityIndicator, FlatList, KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { ApiError, type SentinelApi } from '../api';
import { colors } from '../theme';

interface Msg { id: number; from: 'you' | 'sentinel'; text: string; meta?: string; error?: boolean }

const SUGGESTIONS = ['Why am I on tilt?', 'How did my last 3 trades go?', 'How wide is the spread?'];

export function CopilotScreen({ api }: { api: SentinelApi }) {
  const [msgs, setMsgs] = useState<Msg[]>([{
    id: 0, from: 'sentinel',
    text: "I'm Sentinel. I can look at your account, trades, risk and the live market. I can't place orders.",
  }]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const nextId = useRef(1);

  const ask = async (q: string) => {
    const question = q.trim();
    if (!question || busy) return;
    setInput('');
    setMsgs((m) => [...m, { id: nextId.current++, from: 'you', text: question }]);
    setBusy(true);
    try {
      const a = await api.ask(question);
      const tools = a.tool_calls.map((c) => c.tool.replace('get_', '')).join(', ') || 'no tools';
      setMsgs((m) => [...m, {
        id: nextId.current++, from: 'sentinel', text: a.text,
        meta: `checked: ${tools} · ${a.input_tokens + a.output_tokens} tokens`,
      }]);
    } catch (e) {
      const text = e instanceof ApiError && e.status === 503
        ? 'The copilot is off: the server needs ANTHROPIC_API_KEY.'
        : 'Could not reach the copilot.';
      setMsgs((m) => [...m, { id: nextId.current++, from: 'sentinel', text, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <FlatList
        data={msgs}
        keyExtractor={(m) => String(m.id)}
        contentContainerStyle={{ paddingBottom: 12 }}
        renderItem={({ item }) => (
          <View style={[styles.bubble, item.from === 'you' ? styles.mine : styles.theirs,
            item.error && { borderColor: colors.sell }]}>
            <Text style={styles.text}>{item.text}</Text>
            {item.meta && <Text style={styles.meta}>{item.meta}</Text>}
          </View>
        )}
        ListFooterComponent={busy ? <ActivityIndicator color={colors.accent} style={{ marginTop: 8 }} /> : undefined}
      />
      <View style={styles.suggestRow}>
        {SUGGESTIONS.map((s) => (
          <Pressable key={s} onPress={() => ask(s)} style={styles.suggest}>
            <Text style={styles.suggestText}>{s}</Text>
          </Pressable>
        ))}
      </View>
      <View style={styles.inputRow}>
        <TextInput
          value={input}
          onChangeText={setInput}
          onSubmitEditing={() => ask(input)}
          placeholder="Ask about your trading…"
          placeholderTextColor={colors.muted}
          style={styles.input}
          returnKeyType="send"
        />
        <Pressable onPress={() => ask(input)} style={styles.send} disabled={busy}>
          <Text style={styles.sendText}>Send</Text>
        </Pressable>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  bubble: { maxWidth: '85%', borderRadius: 14, padding: 12, marginBottom: 8, borderWidth: 1 },
  mine: { alignSelf: 'flex-end', backgroundColor: '#1E3A5F', borderColor: '#1E3A5F' },
  theirs: { alignSelf: 'flex-start', backgroundColor: colors.card, borderColor: colors.border },
  text: { color: colors.text, fontSize: 15, lineHeight: 21 },
  meta: { color: colors.muted, fontSize: 11, marginTop: 6 },
  suggestRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginBottom: 8 },
  suggest: { borderWidth: 1, borderColor: colors.border, borderRadius: 16, paddingHorizontal: 10, paddingVertical: 6 },
  suggestText: { color: colors.muted, fontSize: 12 },
  inputRow: { flexDirection: 'row', gap: 8 },
  input: {
    flex: 1, color: colors.text, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border,
    borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, fontSize: 15,
  },
  send: { backgroundColor: colors.accent, borderRadius: 12, paddingHorizontal: 16, justifyContent: 'center' },
  sendText: { color: '#fff', fontWeight: '700' },
});
