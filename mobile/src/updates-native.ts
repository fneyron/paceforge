import * as Updates from 'expo-updates';
import { problems } from './problems-native';
import { createUpdates } from './updates';

/** The app's state, as it changes: a correction is looked for, then used (src/updates.ts). */
export const followUpdates = (idle: () => boolean) => Updates.isEnabled && !__DEV__ ? createUpdates({
  idle,
  look: async () => {
    const found = await Updates.checkForUpdateAsync();
    if (!found.isAvailable && !found.isRollBackToEmbedded) return false;
    const got = await Updates.fetchUpdateAsync();
    return got.isNew || got.isRollBackToEmbedded;
  },
  restart: async () => {
    problems.onScreen(false);  // restarted on purpose: not « the app closed while on screen »
    try { await Updates.reloadAsync(); } catch (e) { problems.onScreen(true); throw e; }
  },
}) : async () => {};

/** A correction that does not start is dropped by the phone, which goes back to the version before: told, not seen. */
export function tellRefusedUpdate() {
  if (Updates.isEmergencyLaunch) {
    problems.tell({ kind: 'plantage', message: `Une correction reçue à distance n’a pas démarré : ${Updates.emergencyLaunchReason || 'cause inconnue'}` });
  }
}
