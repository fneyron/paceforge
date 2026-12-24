import * as Notifications from 'expo-notifications';
import { Linking, Platform } from 'react-native';
import { Access, MORNING, plan, PREFIX, Session } from './reminders';

// The reminders scheduled on the phone with expo-notifications (SDK 57), and the phone's Expo push token for
// « C'était comment ? » sent by the server after a run (pushToken; the token goes to PaceForge only, through the page). The system prompt is shown once, the first time a plan has sessions to remind of; a refusal is kept
// (nothing is scheduled, nothing asked again). Each message replaces every PaceForge reminder already scheduled.

Notifications.setNotificationHandler({
  handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: false, shouldSetBadge: false }),
});

// Android shows nothing without a channel, and gives no push token before one exists; « default » is the one Expo's
// messages name when they name none.
const CHANNEL = 'default';
async function channel(): Promise<void> {
  if (Platform.OS !== 'android') return;
  await Notifications.setNotificationChannelAsync(CHANNEL, { name: 'Notifications', importance: Notifications.AndroidImportance.HIGH });
}

/** Whether the phone lets the notifications through. */
export async function access(): Promise<Access> {
  const current = await Notifications.getPermissionsAsync();
  return current.granted ? 'granted' : current.canAskAgain ? 'undetermined' : 'denied';
}

/** « Activer » in Réglages: the system's prompt, or the phone's settings once it was refused there. */
export async function turnOn(): Promise<void> {
  if (await access() === 'denied') await Linking.openSettings();
  else await allowed();
}

async function allowed(): Promise<boolean> {
  await channel();
  const current = await Notifications.getPermissionsAsync();
  if (current.granted) return true;
  if (!current.canAskAgain) return false;
  const answer = await Notifications.requestPermissionsAsync({ ios: { allowAlert: true, allowSound: true, allowBadge: false } });
  return answer.granted;
}

export async function scheduleReminders(sessions: Session[], now = new Date(), push = false, hour = MORNING): Promise<number> {
  const wanted = plan(sessions, now, push, hour);
  const pending = await Notifications.getAllScheduledNotificationsAsync();
  await Promise.all(pending.filter(n => n.identifier.startsWith(PREFIX))
    .map(n => Notifications.cancelScheduledNotificationAsync(n.identifier)));
  if (!wanted.length || !(await allowed())) return 0;
  for (const r of wanted) {
    await Notifications.scheduleNotificationAsync({
      identifier: r.id,
      content: { title: r.title, body: r.body, data: { url: r.url } },
      trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: r.at, ...(Platform.OS === 'android' ? { channelId: CHANNEL } : {}) },
    });
  }
  return wanted.length;
}

/** The url of the reminder that opened the app (cold start), once. */
export async function launchUrl(): Promise<unknown> {
  const last = await Notifications.getLastNotificationResponseAsync();
  if (!last) return null;
  await Notifications.clearLastNotificationResponseAsync();
  return last.notification.request.content.data;
}

export function onTap(open: (data: unknown) => void): () => void {
  const sub = Notifications.addNotificationResponseReceivedListener(r => open(r.notification.request.content.data));
  return () => sub.remove();
}

let token: string | null = null;

/** The phone's Expo push token; null when notifications are refused or the build cannot take push. `ask`: the system's
 * prompt may show (once a plan has sessions, as for the reminders); else only a phone that already said yes has one. */
export async function pushToken(ask: boolean): Promise<string | null> {
  if (await access() !== 'granted' && !(ask && await allowed())) return null;
  if (token) return token;
  try {
    await channel();
    token = (await Notifications.getExpoPushTokenAsync()).data;
    return token;
  } catch { return null; }
}
