import { zodResolver } from '@hookform/resolvers/zod';
import { useMemo, useState } from 'react';
import { useFieldArray, useForm } from 'react-hook-form';
import type { HoldPassenger } from '@/api/booking';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import {
  BERTH_PREFS,
  CONCESSIONS,
  GENDER_OPTIONS,
  loadTravellers,
  passengersFormSchema,
  saveTravellers,
  toFormValues,
  toHoldPassenger,
  type PassengersFormValues,
} from './passengers';

export interface PassengersFormProps {
  /** How many passengers (fixed by the hold or the chosen head count). */
  count: number;
  initial?: Partial<HoldPassenger>[] | undefined;
  submitLabel: string;
  busy?: boolean;
  /** Berth choice does not apply to RAC / waitlist bookings. */
  hideBerthPreference?: boolean;
  onSubmit: (passengers: HoldPassenger[]) => void | Promise<void>;
  /** Extra buttons next to the submit button (e.g. Back). */
  secondary?: React.ReactNode;
}

/** One card per passenger: name, age 5-125, gender, berth preference, concession. */
export function PassengersForm({
  count,
  initial,
  submitLabel,
  busy,
  hideBerthPreference,
  onSubmit,
  secondary,
}: PassengersFormProps) {
  const travellers = useMemo(() => loadTravellers(), []);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const {
    register,
    control,
    handleSubmit,
    setValue,
    formState: { errors },
  } = useForm<PassengersFormValues>({
    resolver: zodResolver(passengersFormSchema),
    mode: 'onBlur',
    defaultValues: {
      passengers: Array.from({ length: count }, (_, i) => toFormValues(initial?.[i])),
      saveTravellers: false,
    },
  });
  const { fields } = useFieldArray({ control, name: 'passengers' });

  const fill = (index: number, t: (typeof travellers)[number]) => {
    setValue(`passengers.${index}.name`, t.name, { shouldValidate: true });
    setValue(`passengers.${index}.age`, String(t.age), { shouldValidate: true });
    setValue(`passengers.${index}.gender`, t.gender, { shouldValidate: true });
    setPicked((p) => new Set(p).add(t.name));
  };

  const submit = handleSubmit(async (values) => {
    const list = values.passengers.map(toHoldPassenger);
    if (values.saveTravellers) saveTravellers(list);
    await onSubmit(list);
  });

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      {fields.map((field, i) => {
        const e = errors.passengers?.[i];
        return (
          <Card key={field.id} className="flex flex-col gap-4">
            <fieldset className="flex flex-col gap-4">
              <legend className="mb-2 text-h3 font-semibold">Passenger {i + 1}</legend>
              {travellers.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-small text-text-muted">Saved travellers:</span>
                  {travellers
                    .filter((t) => !picked.has(t.name))
                    .map((t) => (
                      <button
                        key={t.name}
                        type="button"
                        onClick={() => fill(i, t)}
                        className="min-h-9 rounded-full border border-border px-3 text-small hover:bg-primary-soft"
                      >
                        {t.name}
                      </button>
                    ))}
                </div>
              )}
              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label={`Name (passenger ${i + 1})`}
                  autoComplete="off"
                  required
                  error={e?.name?.message}
                  {...register(`passengers.${i}.name`)}
                />
                <Input
                  label={`Age (passenger ${i + 1})`}
                  inputMode="numeric"
                  required
                  error={e?.age?.message}
                  {...register(`passengers.${i}.age`)}
                />
                <Select
                  label={`Gender (passenger ${i + 1})`}
                  required
                  placeholder="Choose"
                  defaultValue=""
                  options={GENDER_OPTIONS.map((g) => ({ ...g }))}
                  error={e?.gender?.message}
                  {...register(`passengers.${i}.gender`)}
                />
                {!hideBerthPreference && (
                  <Select
                    label={`Berth preference (passenger ${i + 1})`}
                    options={BERTH_PREFS.map((b) => ({ ...b }))}
                    {...register(`passengers.${i}.berth_preference`)}
                  />
                )}
                <Select
                  label={`Concession (passenger ${i + 1})`}
                  options={CONCESSIONS.map((c) => ({ ...c }))}
                  {...register(`passengers.${i}.concession_code`)}
                />
              </div>
            </fieldset>
          </Card>
        );
      })}
      <label className="flex min-h-11 cursor-pointer items-center gap-2 text-small">
        <input type="checkbox" className="h-4 w-4" {...register('saveTravellers')} />
        Save these passengers as frequent travellers on this device
      </label>
      <div className="flex flex-wrap gap-3">
        {secondary}
        <Button type="submit" size="lg" loading={busy ?? false}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
