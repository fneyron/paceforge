import { File, Paths } from 'expo-file-system';
import { OFFLINE_INDEX, secure } from './secure';

// « Plans hors connexion » is gone (owner, 2026-12-21: « je ne vois pas l'intérêt »). The copies an
// earlier version kept on the phone are erased once: the two plan files and their keychain index
// (with the copy an interrupted keychain migration may have left). A locked keychain throws
// KeychainLocked: the caller tries again when the app is next active.
export async function purgeOfflinePlans(): Promise<void> {
  for (const slot of [0, 1]) {
    const file = new File(Paths.document, `paceforge-plans-v1-${slot}.json`);
    if (file.exists) file.delete();
  }
  await secure.erase(OFFLINE_INDEX);
}
