import { ArrowLeftRight } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import type { ComboboxOption } from '@/components/ui/Combobox';
import { DatePicker, toDateInput } from '@/components/ui/DatePicker';
import { Select } from '@/components/ui/Select';
import { loadRecent, saveRecent, type RecentSearch } from './recent';
import { StationPicker } from './StationPicker';

export const CLASS_OPTIONS = [
  { value: '', label: 'Any class' },
  { value: 'SL', label: 'Sleeper (SL)' },
  { value: '3A', label: 'AC 3 Tier (3A)' },
  { value: '2A', label: 'AC 2 Tier (2A)' },
  { value: '1A', label: 'First AC (1A)' },
  { value: 'CC', label: 'Chair Car (CC)' },
  { value: '2S', label: 'Second Sitting (2S)' },
];

export const QUOTA_OPTIONS = [
  { value: 'GN', label: 'General' },
  { value: 'TQ', label: 'Tatkal' },
  { value: 'LD', label: 'Ladies' },
  { value: 'SS', label: 'Senior citizen' },
];

export interface SearchFormInitial {
  from?: ComboboxOption | null;
  to?: ComboboxOption | null;
  date?: string;
  cls?: string;
  quota?: string;
}

export function searchUrl(v: {
  from: string;
  to: string;
  date: string;
  cls?: string;
  quota?: string;
}): string {
  const p = new URLSearchParams({ from: v.from, to: v.to, date: v.date });
  if (v.cls) p.set('class', v.cls);
  p.set('quota', v.quota || 'GN');
  return `/search?${p.toString()}`;
}

export function SearchForm({ initial = {} }: { initial?: SearchFormInitial }) {
  const navigate = useNavigate();
  const [from, setFrom] = useState<ComboboxOption | null>(initial.from ?? null);
  const [to, setTo] = useState<ComboboxOption | null>(initial.to ?? null);
  const [date, setDate] = useState(initial.date ?? toDateInput(new Date()));
  const [cls, setCls] = useState(initial.cls ?? '');
  const [quota, setQuota] = useState(initial.quota ?? 'GN');
  const [errors, setErrors] = useState<{ from?: string; to?: string; date?: string }>({});
  const [recent, setRecent] = useState<RecentSearch[]>(() => loadRecent());

  const go = (f: ComboboxOption, t: ComboboxOption) => {
    setRecent(
      saveRecent({
        from: f.value,
        fromName: f.label.split(' - ')[1] ?? f.value,
        to: t.value,
        toName: t.label.split(' - ')[1] ?? t.value,
      }),
    );
    navigate(searchUrl({ from: f.value, to: t.value, date, cls, quota }));
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const next: typeof errors = {};
    if (!from) next.from = 'Choose the boarding station';
    if (!to) next.to = 'Choose the destination';
    if (from && to && from.value === to.value) next.to = 'Destination must differ from the start';
    if (!date) next.date = 'Pick a journey date';
    setErrors(next);
    if (Object.keys(next).length === 0 && from && to) go(from, to);
  };

  const swap = () => {
    setFrom(to);
    setTo(from);
  };

  return (
    <form onSubmit={onSubmit} noValidate aria-label="Search trains" className="flex flex-col gap-4">
      <div className="grid items-start gap-3 md:grid-cols-[1fr_auto_1fr]">
        <StationPicker label="From" value={from} onChange={setFrom} error={errors.from} />
        <Button
          type="button"
          variant="secondary"
          aria-label="Swap stations"
          onClick={swap}
          className="md:mt-7"
        >
          <ArrowLeftRight aria-hidden className="h-4 w-4" />
        </Button>
        <StationPicker label="To" value={to} onChange={setTo} error={errors.to} />
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <DatePicker
          label="Date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
          error={errors.date}
        />
        <Select
          label="Class"
          options={CLASS_OPTIONS}
          value={cls}
          onChange={(e) => setCls(e.target.value)}
        />
        <Select
          label="Quota"
          options={QUOTA_OPTIONS}
          value={quota}
          onChange={(e) => setQuota(e.target.value)}
        />
      </div>
      <Button type="submit" size="lg">
        Search trains
      </Button>
      {recent.length > 0 && (
        <div>
          <p className="mb-2 text-small text-text-muted">Recent searches</p>
          <ul className="flex flex-wrap gap-2">
            {recent.map((r) => (
              <li key={`${r.from}-${r.to}`}>
                <button
                  type="button"
                  className="min-h-9 rounded-full border border-border bg-surface px-3 text-small hover:bg-primary-soft"
                  onClick={() => {
                    const f = { value: r.from, label: `${r.from} - ${r.fromName}` };
                    const t = { value: r.to, label: `${r.to} - ${r.toName}` };
                    setFrom(f);
                    setTo(t);
                    go(f, t);
                  }}
                >
                  {r.from} → {r.to}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}
