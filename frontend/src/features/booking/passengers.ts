import { z } from 'zod';
import type { HoldPassenger } from '@/api/booking';
import { safeGetJson, safeSet } from '@/lib/storage';

export const BERTH_PREFS = [
  { value: 'NONE', label: 'No preference' },
  { value: 'LB', label: 'Lower' },
  { value: 'MB', label: 'Middle' },
  { value: 'UB', label: 'Upper' },
  { value: 'SL', label: 'Side lower' },
  { value: 'SU', label: 'Side upper' },
  { value: 'WS', label: 'Window seat' },
  { value: 'AS', label: 'Aisle seat' },
] as const;

export const CONCESSIONS = [
  { value: '', label: 'None' },
  { value: 'SENIOR', label: 'Senior citizen' },
  { value: 'STUDENT', label: 'Student' },
  { value: 'DIVYANG', label: 'Divyang' },
] as const;

export const GENDER_OPTIONS = [
  { value: 'M', label: 'Male' },
  { value: 'F', label: 'Female' },
  { value: 'T', label: 'Transgender' },
] as const;

export const passengerSchema = z.object({
  name: z
    .string()
    .trim()
    .min(2, 'Enter the passenger name')
    .max(60, 'At most 60 characters')
    .regex(/^[A-Za-z][A-Za-z .'-]*$/, 'Use letters only'),
  age: z
    .string()
    .trim()
    .regex(/^\d{1,3}$/, 'Enter the age in years')
    .refine((v) => Number(v) >= 5 && Number(v) <= 125, 'Age must be between 5 and 125'),
  gender: z.enum(['M', 'F', 'T'], { errorMap: () => ({ message: 'Choose a gender' }) }),
  berth_preference: z.enum(['NONE', 'LB', 'MB', 'UB', 'SL', 'SU', 'WS', 'AS']),
  concession_code: z.string().optional(),
});
export type PassengerValues = z.infer<typeof passengerSchema>;

export const passengersFormSchema = z.object({
  passengers: z.array(passengerSchema).min(1).max(6),
  saveTravellers: z.boolean(),
});
export type PassengersFormValues = z.infer<typeof passengersFormSchema>;

export function toHoldPassenger(v: PassengerValues): HoldPassenger {
  const out: HoldPassenger = {
    name: v.name.trim(),
    age: Number(v.age),
    gender: v.gender,
    berth_preference: v.berth_preference,
  };
  if (v.concession_code) out.concession_code = v.concession_code;
  return out;
}

/** The hold starts with "Passenger 1" style placeholders: show those fields empty. */
export function toFormValues(p: Partial<HoldPassenger> | undefined): PassengerValues {
  const placeholder = !p?.name || /^Passenger \d$/.test(p.name);
  return {
    name: placeholder ? '' : (p?.name ?? ''),
    age: p?.age && !placeholder ? String(p.age) : '',
    gender: (p?.gender as PassengerValues['gender'] | undefined) ?? ('' as 'M'),
    berth_preference: (p?.berth_preference as PassengerValues['berth_preference']) ?? 'NONE',
    concession_code: p?.concession_code ?? '',
  };
}

// --- frequent travellers (kept in this browser only) ---------------------------------------
export interface Traveller {
  name: string;
  age: number;
  gender: 'M' | 'F' | 'T';
}
const KEY = 'railseat.travellers';

export function loadTravellers(): Traveller[] {
  const list = safeGetJson<unknown>(KEY, []);
  return Array.isArray(list) ? (list as Traveller[]) : [];
}

export function saveTravellers(passengers: HoldPassenger[]): void {
  const existing = loadTravellers();
  const merged = [
    ...passengers.map((p) => ({ name: p.name, age: p.age, gender: p.gender })),
    ...existing,
  ];
  const seen = new Set<string>();
  const unique = merged.filter((t) => {
    const k = t.name.toLowerCase();
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
  safeSet(KEY, JSON.stringify(unique.slice(0, 10)));
}
