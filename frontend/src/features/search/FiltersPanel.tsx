import { BUCKETS, EMPTY_FILTERS, toggle, type Filters } from './filters';

export interface FiltersPanelProps {
  filters: Filters;
  onChange: (f: Filters) => void;
  classes: string[];
  trainTypes: string[];
}

function Check({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: () => void;
}) {
  return (
    <label className="flex min-h-9 cursor-pointer items-center gap-2 text-small">
      <input type="checkbox" checked={checked} onChange={onChange} className="h-4 w-4" />
      {label}
    </label>
  );
}

/** Departure time, class, train type and "only available" (sidebar on desktop, Drawer on mobile). */
export function FiltersPanel({ filters, onChange, classes, trainTypes }: FiltersPanelProps) {
  return (
    <div className="flex flex-col gap-5">
      <fieldset>
        <legend className="mb-1 text-small font-semibold">Departure time</legend>
        {BUCKETS.map((b) => (
          <Check
            key={b.id}
            label={b.label}
            checked={filters.buckets.includes(b.id)}
            onChange={() => onChange({ ...filters, buckets: toggle(filters.buckets, b.id) })}
          />
        ))}
      </fieldset>
      <fieldset>
        <legend className="mb-1 text-small font-semibold">Class</legend>
        {classes.map((c) => (
          <Check
            key={c}
            label={c}
            checked={filters.classes.includes(c)}
            onChange={() => onChange({ ...filters, classes: toggle(filters.classes, c) })}
          />
        ))}
      </fieldset>
      <fieldset>
        <legend className="mb-1 text-small font-semibold">Train type</legend>
        {trainTypes.map((t) => (
          <Check
            key={t}
            label={t}
            checked={filters.trainTypes.includes(t)}
            onChange={() => onChange({ ...filters, trainTypes: toggle(filters.trainTypes, t) })}
          />
        ))}
      </fieldset>
      <Check
        label="Only available"
        checked={filters.onlyAvailable}
        onChange={() => onChange({ ...filters, onlyAvailable: !filters.onlyAvailable })}
      />
      <button
        type="button"
        className="self-start text-small font-medium text-primary underline"
        onClick={() => onChange(EMPTY_FILTERS)}
      >
        Clear filters
      </button>
    </div>
  );
}
