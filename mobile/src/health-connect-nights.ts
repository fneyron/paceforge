// Health Connect's nights, in the same packets as HealthKit's (night-samples.ts): sessions of
// one app, its own heart rate, HRV and respiration inside the time asleep. Health Connect
// stores the RMSSD (hrv_rmssd), never the SDNN. Natives are passed in: tested with fakes.
import type { readRecords as nativeReadRecords, RecordType } from 'react-native-health-connect';
import { AppleNight, episodes, nightReadings, Reading, SleepSample, SourceSample } from './night-samples';
import { readIssue } from './health-read';
import type { SleepResult } from './types';

type Options = { timeRangeFilter: { operator: 'between'; startTime: string; endTime: string }; dataOriginFilter?: string[];
  ascendingOrder?: boolean; pageSize?: number; pageToken?: string };
export type ConnectQueries = {
  read: <T>(query: () => Promise<T>) => Promise<T>; readRecords: typeof nativeReadRecords;
  allowed: ReadonlySet<string>; digest: (key: string) => Promise<string>; now?: () => Date;
};
type Origin = { dataOrigin?: string; recordingMethod?: number };
const MANUAL = 3; // RecordingMethod.RECORDING_METHOD_MANUAL_ENTRY
// SleepSessionRecord.STAGE_TYPE_* → HealthKit's sleep values (night-samples.ts); 0 (unknown) stays unknown.
const stages: Record<number, number | undefined> = { 1: 2, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 2 };
const PAGES = 60;
const MAX = { hr: 5000, hrv_rmssd: 1000, resp: 5000 };

/** One app is one source: its name is the package, whatever the device behind it. */
function origin(m: Origin | undefined): SourceSample {
  const name = m?.dataOrigin || 'Health Connect';
  return { sourceRevision: { source: { bundleIdentifier: name, name } }, metadata: { HKWasUserEntered: m?.recordingMethod === MANUAL } };
}
export function sleepSamples(sessions: readonly { startTime: string; endTime: string; metadata?: Origin;
  stages?: { startTime: string; endTime: string; stage: number }[] }[]): SleepSample[] {
  return sessions.flatMap(s => {
    const from = origin(s.metadata);
    // A session without stages is one period asleep, as its app says.
    const parts = s.stages?.length ? s.stages : [{ startTime: s.startTime, endTime: s.endTime, stage: 2 }];
    return parts.flatMap(p => {
      const value = stages[p.stage];
      return value === undefined ? [] : [{ ...from, value, startDate: new Date(p.startTime), endDate: new Date(p.endTime) }];
    });
  });
}
/** A watch may write a heart rate every second: one value a minute, the mean of its readings. */
export function perMinute(readings: Reading[]): Reading[] {
  const minutes = new Map<number, Reading[]>();
  for (const r of readings) {
    const minute = Math.floor(Date.parse(r.at) / 60000);
    if (!minutes.has(minute)) minutes.set(minute, []);
    minutes.get(minute)!.push(r);
  }
  return [...minutes.entries()].sort((a, b) => a[0] - b[0])
    .map(([, all]) => ({ at: all[0].at, value: all.reduce((sum, r) => sum + r.value, 0) / all.length }));
}

export async function collectConnectNights(d: ConnectQueries, progress: (s: string) => void, daysBack = 60): Promise<SleepResult> {
  if (!d.allowed.has('SleepSession')) return { nights: [], complete: true, notices: ['Non autorisé : Sommeil.'] };
  const now = d.now?.() || new Date(), start = new Date(now); start.setDate(start.getDate() - daysBack - 1); start.setHours(0, 0, 0, 0);
  const errors = new Map<string, string>(), nights: AppleNight[] = [];
  async function all<T extends RecordType>(type: T, from: Date, to: Date, app?: string) {
    const records: Awaited<ReturnType<typeof nativeReadRecords<T>>>['records'] = [];
    let pageToken: string | undefined;
    for (let page = 0; page < PAGES; page++) {
      const options: Options = { timeRangeFilter: { operator: 'between', startTime: from.toISOString(), endTime: to.toISOString() },
        pageSize: 1000, pageToken, ...(app ? { dataOriginFilter: [app] } : {}) };
      const result = await d.read(() => d.readRecords(type, options));
      records.push(...result.records);
      pageToken = result.pageToken;
      if (!pageToken) return records;
    }
    throw new Error('Fenêtre tronquée'); // never a part of a night taken for the whole
  }
  try {
    const sessions = await all('SleepSession', start, now);
    for (const e of episodes(sleepSamples(sessions), Intl.DateTimeFormat().resolvedOptions().timeZone, now, daysBack)) {
      progress('Lecture des nuits de Health Connect…');
      const packet: AppleNight = { date: e.date, source_id: await d.digest(e.key), source_name: e.source_name, timezone: e.timezone,
        sleep: e.sleep, naps: e.naps, hr: [], hrv_sdnn: [], hrv_rmssd: [], resp: [] };
      if (e.sleep.length) {
        const from = new Date(Math.min(...e.sleep.map(s => Date.parse(s.start)))), to = new Date(Math.max(...e.sleep.map(s => Date.parse(s.end))));
        const within = async (key: keyof typeof MAX, type: RecordType, label: string, lo: number, hi: number,
          samples: () => Promise<(SourceSample & { startDate: Date; quantity: number })[]>) => {
          if (!d.allowed.has(type) || errors.has(label)) return;
          try {
            const found = nightReadings(await samples(), e, lo, hi);
            const readings = key === 'hr' ? perMinute(found) : found;
            if (readings.length > MAX[key]) throw new Error('Fenêtre tronquée');
            packet[key] = readings;
          } catch (error) { errors.set(label, readIssue(label, error, 'Health Connect')); }
        };
        const app = e.source_name;
        await within('hr', 'HeartRate', 'FC nocturne', 25, 230, async () => (await all('HeartRate', from, to, app)).flatMap(r =>
          r.samples.map(s => ({ ...origin(r.metadata), startDate: new Date(s.time), quantity: s.beatsPerMinute }))));
        await within('hrv_rmssd', 'HeartRateVariabilityRmssd', 'VFC nocturne', 1, 400, async () => (await all('HeartRateVariabilityRmssd', from, to, app))
          .map(r => ({ ...origin(r.metadata), startDate: new Date(r.time), quantity: r.heartRateVariabilityMillis })));
        await within('resp', 'RespiratoryRate', 'respiration nocturne', 4, 60, async () => (await all('RespiratoryRate', from, to, app))
          .map(r => ({ ...origin(r.metadata), startDate: new Date(r.time), quantity: r.rate })));
      }
      nights.push(packet);
    }
  } catch (error) { errors.set('Sommeil', readIssue('Sommeil', error, 'Health Connect')); }
  const notices = [...errors.values()];
  if (!d.allowed.has('HeartRateVariabilityRmssd')) notices.push('Non autorisé : VFC.');
  return { nights, notices, complete: errors.size === 0 };
}
