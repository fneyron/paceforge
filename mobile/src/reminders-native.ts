import * as Notifications from 'expo-notifications';
import { plan, PREFIX, Session } from './reminders';

// The reminders scheduled on the phone with expo-notifications (SDK 57), and the phone's Expo push token for
// « C'était comment ? » sent by the server after a run (pushToken; the token goes to PaceForge only, through the page). The system prompt is shown once, the first time a plan has sessions to remind of; a refusal is kept
// (nothing is scheduled, nothing asked again). Each message replaces every PaceForge reminder already scheduled.

Notifications.setNotificationHandler({
  handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: false, shouldSetBadge: false }),
});

async function allowed(): Promise<boolean> {
  const current = await Notifications.getPermissionsAsync();
  if (current.granted) return true;
  if (!current.canAskAgain) return false;
  const answer = await Notifications.requestPermissionsAsync({ ios: { allowAlert: true, allowSound: true, allowBadge: false } });
  return answer.granted;
}

export async function scheduleReminders(sessions: Session[], now = new Date(), push = false): Promise<number> {
  const wanted = plan(sessions, now, push);
  const pending = await Notifications.getAllScheduledNotificationsAsync();
  await Promise.all(pending.filter(n => n.identifier.startsWith(PREFIX))
    .map(n => Notifications.cancelScheduledNotificationAsync(n.identifier)));
  if (!wanted.length || !(await allowed())) return 0;
  for (const r of wanted) {
    await Notifications.scheduleNotificationAsync({
      identifier: r.id,
      content: { title: r.title, body: r.body, data: { url: r.url } },
      trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: r.at },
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

/** The phone's Expo push token, asked once a plan has sessions (the same system prompt as the reminders); null when
 * notifications are refused or the build cannot take push. */
export async function pushToken(): Promise<string | null> {
  if (token) return token;
  try {
    if (!(await allowed())) return null;
    token = (await Notifications.getExpoPushTokenAsync()).data;
    return token;
  } catch { return null; }
}
