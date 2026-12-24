import type { RiskLevel } from './api';

export const colors = {
  bg: '#0B0F17',
  card: '#141A24',
  border: '#232B38',
  text: '#E6EAF2',
  muted: '#8A94A6',
  buy: '#22C55E',
  sell: '#EF4444',
  accent: '#60A5FA',
};

export const riskColor: Record<RiskLevel, string> = {
  calm: '#22C55E',
  caution: '#F59E0B',
  tilt: '#EF4444',
};

export const pnlColor = (v: number) => (v > 0 ? colors.buy : v < 0 ? colors.sell : colors.text);
