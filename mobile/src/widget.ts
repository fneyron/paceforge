// The Home and Lock Screen widget's data (targets/widget/index.swift): Santé's three rings of the morning and the day's
// Coaching line, handed over by the page with the reminders (static/js/app.js, GET /coaching/rappels) and written by
// widget-native.ts in the app's group, where only PaceForge's widget reads it. Pure: validation and the stored text.

export type Dial = { key: string; label: string; value: string; unit: string; fill: number };
export type WidgetData = { day: string; dials: Dial[]; today: string; done: boolean };

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const KEYS = ['sommeil', 'recup', 'entrainement'];
const short = (v: unknown, max: number) => typeof v === 'string' && v.length <= max;

/** The widget part of a `coaching-reminders` message, or null when anything is not what the server sends. */
export function readWidget(raw: unknown): WidgetData | null {
  const w = (raw as { widget?: unknown } | null)?.widget as Partial<WidgetData> | null | undefined;
  if (!w || typeof w.day !== 'string' || !DAY.test(w.day) || !Array.isArray(w.dials) || w.dials.length > 3 ||
      !short(w.today, 120) || typeof w.done !== 'boolean') return null;
  const dials: Dial[] = [];
  for (const d of w.dials as Partial<Dial>[]) {
    if (!d || typeof d.key !== 'string' || !KEYS.includes(d.key) || !short(d.label, 30) || !short(d.value, 12) ||
        !short(d.unit, 4) || typeof d.fill !== 'number' || !Number.isFinite(d.fill)) return null;
    dials.push({ key: d.key, label: d.label as string, value: d.value as string, unit: d.unit as string,
      fill: Math.max(0, Math.min(1, d.fill)) });
  }
  return { day: w.day, dials, today: w.today as string, done: w.done };
}

/** The text stored for the widget (its Payload in index.swift). */
export const widgetText = (w: WidgetData) => JSON.stringify(w);
