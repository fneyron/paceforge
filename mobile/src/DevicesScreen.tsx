import React, { useContext } from 'react';
import { ActivityIndicator, Alert, Image, Linking, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ConnectionAction, connectionLabel, Connections, erasedOnDisconnect, Provider, providerNames, providers } from './connections';
import { HEALTH_MISSING, HEALTH_STORE } from './health-read';
import { Pair } from './types';
import { reportText, SyncReport } from './sync';
import { Button, darkStyles, DeviceTheme, useDeviceUI } from './device-ui';
import garmin from '../assets/connections/garmin.png';

export type DeviceDetail = 'health' | Provider | null;
type Props = {
  detail: DeviceDetail; select: (detail: DeviceDetail) => void;
  pair: Pair | null; last: string; report: SyncReport | null; busy: boolean; ready: boolean;
  status: string; error: string; connections: Connections | null; needsReconnect: boolean;
  connectHealth: () => void; sync: () => void; disconnect: () => void;
  connect: (provider: Provider) => void; act: (action: ConnectionAction) => void; retry: () => void;
  // Santé, where the consent to health data is given (its card): shown while the server refuses without it.
  openConsent: () => void;
};
const healthName = Platform.OS === 'ios' ? 'Apple Santé' : 'Health Connect';
// what each one brings (docs/official-connectors.md › « Oura et WHOOP »: nights only, never their scores)
const imported: Record<Provider, string> = { coros: 'Activités, sommeil, VFC et fréquence cardiaque.',
  garmin: 'Activités, sommeil, VFC, fréquence cardiaque, respiration, stress et pas.',
  polar: 'Activités, sommeil et phases, VFC et fréquence cardiaque de nuit, respiration, fréquence cardiaque du jour.',
  oura: 'Sommeil et phases, siestes, VFC et fréquence cardiaque de nuit, respiration et poids du profil. Aucune activité.',
  whoop: 'Sommeil et phases, siestes, VFC, respiration et poids du profil. Aucune activité.',
  withings: 'Sommeil et phases, siestes, VFC et fréquence cardiaque de nuit, respiration, poids et masse grasse. Aucune activité.',
  wahoo: 'Activités sportives. Aucune donnée de santé.',
  strava: 'Activités sportives.' };
const isProvider = (detail: DeviceDetail): detail is Provider => providers.includes(detail as Provider);
const when = (iso: string) => new Date(iso).toLocaleString('fr-FR');

/** Every connection's screen has the same two actions (owner, 2026-10-17); a disconnection is confirmed.
 *  COROS, Oura and WHOOP lose their data when they are disconnected (their terms): the question says so. */
function confirmDisconnect(name: string, go: () => void) {
  const after = erasedOnDisconnect.some(key => providerNames[key] === name) ? `Tes données ${name} seront supprimées de PaceForge.`
    : 'Les mesures déjà reçues restent dans ton compte.';
  Alert.alert(`Déconnecter ${name} ?`, after, [
    { text: 'Annuler', style: 'cancel' }, { text: 'Déconnecter', style: 'destructive', onPress: go }]);
}

export function DevicesScreen(p: Props) {
  const ui = useDeviceUI(), styles = useDeviceStyles();
  const { detail, pair, busy, last } = p;
  const mismatch = p.needsReconnect || (!!pair && !!p.connections && pair.user_id !== p.connections.user_id);
  const consent = !!pair && !mismatch && !!p.report?.consent;
  const healthState = mismatch ? 'Compte à confirmer' : !pair ? 'Non connecté' : consent ? 'Accord à donner' :
    p.report && !p.report.complete ? 'À actualiser' : 'Connecté';
  const toInstall = detail === 'health' && !busy && (p.error === HEALTH_MISSING || !!p.report?.notices.includes(HEALTH_MISSING));
  return <ScrollView contentContainerStyle={ui.content}>
    {detail && <Link text="‹ Réglages" onPress={() => p.select(null)} disabled={busy} />}
    <Text accessibilityRole="header" style={ui.title}>{detail === 'health' ? healthName : isProvider(detail) ? providerNames[detail] : 'Réglages'}</Text>
    {busy && <View style={styles.progress}><ActivityIndicator color="#0b5f6e" /><Text accessibilityLiveRegion="polite" style={ui.body}>{p.status || 'Chargement…'}</Text></View>}
    {/* Réglages is the site's page (owner, 2026-12-16 and 2026-12-20: one look, no list of the app's own): here only
        when it could not open, with the way to try again */}
    {!detail && !busy && <Button text="Réessayer" onPress={p.retry} />}
    {detail === 'health' && <>
      <View style={ui.card}>
        <Text style={ui.cardTitle}>{healthState}</Text>
        <Text style={ui.body}>Sommeil, VFC, fréquence cardiaque, respiration, poids, masse grasse et pas.</Text>
        {pair && <Text style={ui.small}>Compte de {pair.name}{last ? ` · Dernier envoi : ${when(last)}` : ''}</Text>}
        {/* Two actions (owner, 2026-10-17): sync now, disconnect. Updates are automatic; a permission never
            asked opens by itself (App.upload). */}
        <Button text={pair && !mismatch ? 'Synchroniser' : `Connecter ${healthName}`} onPress={pair && !mismatch ? p.sync : p.connectHealth} disabled={busy || !p.ready} />
        {pair && <Button text={`Déconnecter ${healthName}`} secondary disabled={busy} onPress={() => confirmDisconnect(healthName, p.disconnect)} />}
      </View>
    </>}
    {isProvider(detail) && <ProviderCard provider={detail} connections={p.connections} busy={busy} connect={p.connect} act={p.act} />}
    {!busy && (detail === 'health' || isProvider(detail)) && (p.status || (detail === 'health' && p.report)) ?
      <Text accessibilityLiveRegion="polite" style={ui.body}>{p.status || (p.report && reportText(p.report))}</Text> : null}
    {!busy && detail === 'health' && consent ? <Link text="Ouvrir Santé" onPress={p.openConsent} /> : null}
    {p.error ? <Text accessibilityRole="alert" style={ui.error} dataDetectorType="link">{p.error}</Text> : null}
    {toInstall ? <Button text="Installer Health Connect" onPress={() => { void Linking.openURL(HEALTH_STORE).catch(() => {}); }} /> : null}
  </ScrollView>;
}

/** COROS, Garmin Connect, Oura, WHOOP or Strava as the Apple Santé screen: its state, what it brings, the last sync, two actions;
 *  Garmin's tile above its card (its brand guidelines). */
function ProviderCard({ provider, connections, busy, connect, act }: { provider: Provider; connections: Connections | null;
  busy: boolean; connect: (provider: Provider) => void; act: (action: ConnectionAction) => void }) {
  const ui = useDeviceUI();
  const name = providerNames[provider], state = connections?.providers[provider], info = connections?.details[provider];
  const linked = !!state && state !== 'disconnected';
  if (connections?.closed.includes(provider)) return info?.notice ? <Text style={ui.body}>{info.notice}</Text> : null;
  return <>
    {provider === 'garmin' && <Image source={garmin} style={tileStyles.gcTile} accessibilityLabel="Garmin Connect"
      accessibilityIgnoresInvertColors resizeMode="contain" />}
    <View style={ui.card}>
      <Text style={ui.cardTitle}>{connectionLabel(state)}</Text>
      <Text style={ui.body}>{imported[provider]}</Text>
      {connections && linked && <Text style={ui.small}>Compte de {connections.name}{info?.lastSync ? ` · Dernière synchronisation : ${when(info.lastSync)}` : ''}</Text>}
      {info?.notice ? <Text style={ui.small}>{info.notice}</Text> : null}
      {linked && state !== 'reconnect' && <Button text="Synchroniser" onPress={() => act({ provider, kind: 'sync' })} disabled={busy} />}
      {(state === 'disconnected' || state === 'reconnect') && <Button text={`${state === 'reconnect' ? 'Reconnecter' : 'Connecter'} ${name}`}
        onPress={() => connect(provider)} disabled={busy} />}
      {linked && <Button text={`Déconnecter ${name}`} secondary disabled={busy}
        onPress={() => confirmDisconnect(name, () => act({ provider, kind: 'disconnect' }))} />}
    </View>
  </>;
}

function Link({ text, onPress, disabled = false }: { text: string; onPress: () => void; disabled?: boolean }) {
  const ui = useDeviceUI();
  return <Pressable accessibilityRole="button" disabled={disabled} accessibilityState={{ disabled }} onPress={onPress} style={[ui.link, disabled && ui.disabled]}><Text style={ui.linkText}>{text}</Text></Pressable>;
}
const styles = StyleSheet.create({
  progress: { paddingTop: 18, gap: 8 },
});
// Garmin's tile where the connection is made: 88 × 88 pt, the guidelines' minimum, unaltered (no tint, no radius but
// its own, no border), the same image at night (kept out of darkStyles)
const tileStyles = StyleSheet.create({ gcTile: { width: 88, height: 88, marginTop: 16, marginBottom: 8 } });
const nightStyles = darkStyles(styles);
function useDeviceStyles() { return useContext(DeviceTheme) ? nightStyles : styles; }
