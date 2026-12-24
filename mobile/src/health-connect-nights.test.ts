import test from 'node:test';
import assert from 'node:assert/strict';
import { collectConnectNights, ConnectQueries, perMinute, sleepSamples } from './health-connect-nights';

const now = new Date('2026-12-24T09:00:00Z');
const at = (h: number, m = 0) => new Date(Date.UTC(2026, 11, 24, h, m)).toISOString(); // h may be negative: the evening before
const app = { dataOrigin: 'com.fitbit.FitbitMobile', recordingMethod: 2 };
const night = { startTime: at(-1), endTime: at(6), metadata: app, stages: [
  { startTime: at(-1), endTime: at(1), stage: 4 }, { startTime: at(1), endTime: at(2), stage: 5 },
  { startTime: at(2), endTime: at(2, 20), stage: 1 }, { startTime: at(2, 20), endTime: at(6), stage: 6 }] };
const everything = ['SleepSession', 'HeartRate', 'HeartRateVariabilityRmssd', 'RespiratoryRate'];
type Fake = Record<string, unknown[] | Error>;

function queries(data: Fake, allowed = everything) {
  const asked: { type: string; options: { dataOriginFilter?: string[]; pageToken?: string } }[] = [];
  const deps: ConnectQueries = {
    read: query => query(), allowed: new Set(allowed), digest: async key => `#${key}`, now: () => now,
    readRecords: (async (type: string, options: { dataOriginFilter?: string[]; pageToken?: string }) => {
      asked.push({ type, options });
      const rows = data[type] ?? [];
      if (rows instanceof Error) throw rows;
      // One record a page: every page has to be read.
      const page = Number(options.pageToken ?? 0);
      return { records: rows.slice(page, page + 1), pageToken: page + 1 < rows.length ? String(page + 1) : undefined };
    }) as unknown as ConnectQueries['readRecords'],
  };
  return { deps, asked };
}

test('a Health Connect night: its stages, its app’s heart rate, RMSSD and respiration while asleep', async () => {
  const { deps, asked } = queries({ SleepSession: [night],
    HeartRate: [{ metadata: app, samples: [{ time: at(0), beatsPerMinute: 48 }, { time: new Date(Date.parse(at(0)) + 1000).toISOString(), beatsPerMinute: 50 }] },
      { metadata: app, samples: [{ time: at(2, 10), beatsPerMinute: 70 }, { time: at(5), beatsPerMinute: 46 }] }],
    HeartRateVariabilityRmssd: [{ metadata: app, time: at(3), heartRateVariabilityMillis: 62 }],
    RespiratoryRate: [{ metadata: app, time: at(4), rate: 14.5 }] });
  const result = await collectConnectNights(deps, () => {});
  assert.deepEqual([result.complete, result.notices, result.nights.length], [true, [], 1]);
  const [n] = result.nights;
  assert.equal(n.source_name, 'com.fitbit.FitbitMobile');
  assert.deepEqual(n.sleep.map(s => s.stage), ['core', 'deep', 'awake', 'rem']);
  assert.deepEqual(n.hr, [{ at: at(0), value: 49 }, { at: at(5), value: 46 }], 'one value a minute, none while awake');
  assert.deepEqual([n.hrv_rmssd, n.hrv_sdnn], [[{ at: at(3), value: 62 }], []]);
  assert.deepEqual(n.resp, [{ at: at(4), value: 14.5 }]);
  assert.deepEqual(asked.find(a => a.type === 'HeartRate')?.options.dataOriginFilter, ['com.fitbit.FitbitMobile']);
});

test('two apps make two sources; a typed night and an unknown stage are left out', () => {
  const values = sleepSamples([night, { startTime: at(-1), endTime: at(6), metadata: { dataOrigin: 'b' } },
    { startTime: at(-1), endTime: at(6), metadata: { dataOrigin: 'b' }, stages: [{ startTime: at(0), endTime: at(1), stage: 0 }] },
    { startTime: at(-1), endTime: at(6), metadata: { dataOrigin: 'c', recordingMethod: 3 } }]);
  assert.deepEqual(values.map(v => v.value), [3, 4, 2, 5, 1, 1]);
  assert.equal(values.at(-1)?.metadata?.HKWasUserEntered, true); // episodes() leaves it out
});

test('a night without the HRV permission is still read, and says so; without sleep, nothing is read', async () => {
  const partial = queries({ SleepSession: [night] }, ['SleepSession', 'HeartRate']);
  const result = await collectConnectNights(partial.deps, () => {});
  assert.deepEqual([result.nights.length, result.complete, result.notices], [1, true, ['Non autorisé : VFC.']]);
  assert.ok(!partial.asked.some(a => a.type === 'HeartRateVariabilityRmssd'));
  const none = queries({ SleepSession: [night] }, ['HeartRate']);
  assert.deepEqual((await collectConnectNights(none.deps, () => {})).nights, []);
  assert.equal(none.asked.length, 0);
});

test('a refused heart rate read keeps the night and leaves it to the next run', async () => {
  const { deps } = queries({ SleepSession: [night], HeartRate: new Error('quota') });
  const result = await collectConnectNights(deps, () => {});
  assert.deepEqual([result.nights.length, result.complete], [1, false]);
  assert.match(result.notices[0], /FC nocturne.*Health Connect/);
});

test('a heart rate every second stays under what the server takes', () => {
  const start = Date.parse(at(-1));
  const readings = Array.from({ length: 7 * 3600 }, (_, i) => ({ at: new Date(start + i * 1000).toISOString(), value: 50 }));
  assert.equal(perMinute(readings).length, 420);
});
