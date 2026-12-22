import { StatusBar } from 'expo-status-bar';

export function PageStatusBar({ dark }: { dark: boolean }) {
  return <StatusBar style={dark ? 'light' : 'dark'} />;
}
