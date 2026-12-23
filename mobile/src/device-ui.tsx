import React, { createContext, useContext } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';

export function Button({ text, onPress, disabled = false, secondary = false }: { text: string; onPress: () => void; disabled?: boolean; secondary?: boolean }) {
  const ui = useDeviceUI();
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={[ui.button, secondary && ui.secondaryButton, disabled && ui.disabled]}>
    <Text style={[ui.buttonText, secondary && ui.secondaryText]}>{text}</Text>
  </Pressable>;
}
export const DeviceTheme = createContext(false);
// The site's colours (app/static/css/theme.css), light → dark: the native screens look like the web pages around them
// (owner, 21 Dec 2026: « Uniformise tout »). surface, ink, gray-700, gray-500, accent, line, soft, danger.
const colors: Record<string, string> = {
  '#fff': '#18181b', '#0b1a1f': '#f4f4f6', '#3a3a40': '#d2d2d7', '#63636a': '#a6a6ad',
  '#0b5f6e': '#5cc3d1', '#e4ebed': '#2c2c31', '#f2f6f7': '#1e1e22', '#bf2a22': '#f88074',
};
export function darkStyles<T extends Record<string, object>>(styles: T): T {
  return Object.fromEntries(Object.entries(styles).map(([key, style]) => [key,
    Object.fromEntries(Object.entries(style).map(([name, value]) => [name, typeof value === 'string' ? colors[value] || value : value])),
  ])) as T;
}
export function useDeviceUI() { return useContext(DeviceTheme) ? nightUI : ui; }
export const ui = StyleSheet.create({
  content: { padding: 20, paddingBottom: 36 }, title: { fontSize: 22, letterSpacing: -0.55, fontWeight: '700', color: '#0b1a1f', marginBottom: 6 },
  body: { fontSize: 15, lineHeight: 23, color: '#3a3a40', marginVertical: 6 }, small: { color: '#63636a', fontSize: 13, lineHeight: 19, marginVertical: 6 },
  card: { padding: 18, backgroundColor: '#fff', borderRadius: 22, marginTop: 18, borderWidth: 1, borderColor: '#e4ebed' },
  cardTitle: { fontSize: 17, fontWeight: '700', color: '#0b1a1f', marginBottom: 5 },
  button: { backgroundColor: '#0b5f6e', minHeight: 48, justifyContent: 'center', paddingVertical: 13, paddingHorizontal: 22, borderRadius: 999, marginTop: 10 },
  buttonText: { color: '#fff', textAlign: 'center', fontSize: 15, fontWeight: '600' }, secondaryButton: { backgroundColor: '#f2f6f7' }, secondaryText: { color: '#0b1a1f' }, disabled: { opacity: 0.45 },
  error: { color: '#bf2a22', fontSize: 15, lineHeight: 23, marginVertical: 8 },
  link: { paddingVertical: 14, minHeight: 44 }, linkText: { color: '#0b5f6e', fontSize: 15, fontWeight: '600' },
});
const nightUI = { ...darkStyles(ui), buttonText: { ...ui.buttonText, color: '#0b1a1f' } };
