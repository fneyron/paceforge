import React, { useContext, useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, StyleSheet, View } from 'react-native';
import { darkStyles, DeviceTheme } from './device-ui';
import type { Tab } from './navigation';

// The page to come, drawn in grey while it loads (owner, 26 Dec 2026: « Il faut revoir les écrans de chargements aussi
// que ce soit le skeleton non ? »): the same shapes as the site's own (app/static/js/tab-navigation.js, SHAPES; .pf-skel
// in interface.css), in place of the wheel in the middle of an empty screen.
type Kind = 'h1' | 'rings' | 'week' | 'card' | 'low' | 'list';
const SHAPES: Record<Tab, Kind[]> = {
  health: ['h1', 'rings', 'card', 'card', 'card'],
  coaching: ['h1', 'week', 'list', 'card'],
  courses: ['h1', 'card', 'list'],
  devices: ['h1', 'low', 'list', 'list'],
};
const several = (count: number, style: object) => Array.from({ length: count }, (_, i) => <View key={i} style={style} />);

export function Skeleton({ tab, label }: { tab: Tab; label: string }) {
  const s = useContext(DeviceTheme) ? night : styles;
  const [pulse] = useState(() => new Animated.Value(1));
  useEffect(() => {
    let run: Animated.CompositeAnimation | null = null, gone = false;
    AccessibilityInfo.isReduceMotionEnabled().catch(() => false).then(still => {
      if (gone || still) return;
      run = Animated.loop(Animated.sequence([
        Animated.timing(pulse, { toValue: 0.45, duration: 700, useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 1, duration: 700, useNativeDriver: true }),
      ]));
      run.start();
    });
    return () => { gone = true; run?.stop(); };
  }, [pulse]);
  // the page's background stays; only the grey breathes
  return <View style={s.page} accessible accessibilityRole="progressbar" accessibilityLabel={label}><Animated.View style={[s.blocks, { opacity: pulse }]}>
    {SHAPES[tab].map((kind, i) => kind === 'rings' ? <View key={i} style={s.rings}>{several(3, s.ring)}</View>
      : kind === 'week' ? <View key={i} style={s.week}>{several(7, s.day)}</View>
      : kind === 'list' ? <View key={i} style={s.list}>{[0, 1, 2, 3].map(n =>
        <View key={n} style={[s.line, n > 0 && s.ruled]}><View style={s.dot} /><View style={[s.text, n % 2 === 1 && s.longer]} /></View>)}</View>
      : <View key={i} style={s[kind]} />)}
  </Animated.View></View>;
}
const styles = StyleSheet.create({
  page: { flex: 1, overflow: 'hidden', backgroundColor: '#fff' }, blocks: { paddingHorizontal: 20, paddingTop: 24, gap: 14 },
  h1: { width: '52%', maxWidth: 230, height: 32, borderRadius: 10, marginBottom: 4, backgroundColor: '#e4ebed' },
  card: { height: 148, borderRadius: 22, backgroundColor: '#e4ebed' },
  low: { height: 84, borderRadius: 22, backgroundColor: '#e4ebed' },
  rings: { flexDirection: 'row', justifyContent: 'space-around', paddingVertical: 6 },
  ring: { width: 96, height: 96, borderRadius: 48, backgroundColor: '#e4ebed' },
  week: { flexDirection: 'row', gap: 10 },
  day: { flex: 1, height: 58, borderRadius: 14, backgroundColor: '#e4ebed' },
  list: { borderWidth: 1, borderColor: '#e4ebed', borderRadius: 22, paddingHorizontal: 16, paddingVertical: 2 },
  line: { height: 60, flexDirection: 'row', alignItems: 'center', gap: 12 },
  ruled: { borderTopWidth: 1, borderTopColor: '#e4ebed' },
  dot: { width: 34, height: 34, borderRadius: 17, backgroundColor: '#e4ebed' },
  text: { width: '46%', height: 14, borderRadius: 10, backgroundColor: '#e4ebed' }, longer: { width: '62%' },
});
// the page behind is the site's own background (#0e0e10), not a card's surface
const night = { ...darkStyles(styles), page: { ...styles.page, backgroundColor: '#0e0e10' } };
