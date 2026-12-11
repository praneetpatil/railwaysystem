import { Loader2 } from 'lucide-react';
import { useId, useState, type KeyboardEvent } from 'react';
import { cn } from '@/lib/cn';

export interface ComboboxOption {
  value: string;
  label: string;
  description?: string;
}

export interface ComboboxProps {
  label: string;
  /** Options to show; the parent filters / fetches them as the query changes. */
  options: ComboboxOption[];
  value: ComboboxOption | null;
  onChange: (option: ComboboxOption | null) => void;
  /** Called with the typed text (debounce in the parent when fetching). */
  onQueryChange?: (query: string) => void;
  loading?: boolean;
  placeholder?: string;
  emptyText?: string;
  error?: string | undefined;
}

/**
 * ARIA 1.2 combobox with a listbox popup. Keys: Down/Up move, Enter picks, Escape closes.
 * Used for station autocomplete ("SBC - KSR Bengaluru").
 */
export function Combobox({
  label,
  options,
  value,
  onChange,
  onQueryChange,
  loading,
  placeholder,
  emptyText = 'No matches',
  error,
}: ComboboxProps) {
  const id = useId();
  const listId = `${id}-list`;
  const [query, setQuery] = useState<string | null>(null); // null = show the selected label
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  const text = query ?? value?.label ?? '';
  const optionId = (i: number) => `${id}-opt-${i}`;

  const pick = (o: ComboboxOption) => {
    onChange(o);
    setQuery(null);
    setOpen(false);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
      setActive((a) => Math.min(a + 1, Math.max(options.length - 1, 0)));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === 'Enter' && open) {
      const o = options[active];
      if (o) {
        e.preventDefault();
        pick(o);
      }
    } else if (e.key === 'Escape') {
      setOpen(false);
      setQuery(null);
    }
  };

  return (
    <div className="relative flex flex-col gap-1.5">
      <label htmlFor={id} className="text-small font-medium text-text">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={open && options[active] ? optionId(active) : undefined}
          aria-invalid={error ? true : undefined}
          autoComplete="off"
          placeholder={placeholder}
          value={text}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
            setActive(0);
            if (value) onChange(null);
            onQueryChange?.(e.target.value);
          }}
          onFocus={() => setOpen(true)}
          onClick={() => setOpen(true)}
          onBlur={() => {
            setOpen(false);
            setQuery(null);
          }}
          onKeyDown={onKeyDown}
          className={cn(
            'min-h-11 w-full rounded-md border bg-surface px-3 pr-9 text-body text-text placeholder:text-text-muted',
            error ? 'border-danger' : 'border-border hover:border-text-muted',
          )}
        />
        {loading && (
          <Loader2
            aria-hidden
            className="absolute right-3 top-3.5 h-4 w-4 animate-spin text-text-muted motion-reduce:animate-none"
          />
        )}
      </div>
      {error && <p className="text-small text-danger">{error}</p>}
      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute left-0 right-0 top-full z-20 mt-1 max-h-64 overflow-auto rounded-md border border-border bg-surface py-1 shadow-popover"
        >
          {options.length === 0 ? (
            <li role="presentation" className="px-3 py-2 text-small text-text-muted">
              {emptyText}
            </li>
          ) : (
            options.map((o, i) => (
              <li
                key={o.value}
                id={optionId(i)}
                role="option"
                aria-selected={value?.value === o.value}
                data-active={i === active || undefined}
                onMouseDown={(e) => {
                  e.preventDefault(); // keep focus in the input
                  pick(o);
                }}
                onMouseEnter={() => setActive(i)}
                className={cn(
                  'cursor-pointer px-3 py-2 text-small',
                  i === active && 'bg-primary-soft',
                )}
              >
                <span className="font-medium">{o.label}</span>
                {o.description && <span className="ml-2 text-text-muted">{o.description}</span>}
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
