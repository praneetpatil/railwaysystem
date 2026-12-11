import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { catalogApi, type Station } from '@/api/catalog';
import { Combobox, type ComboboxOption } from '@/components/ui/Combobox';

export function stationOption(s: Pick<Station, 'code' | 'name'>): ComboboxOption {
  return { value: s.code, label: `${s.code} - ${s.name}` };
}

export interface StationPickerProps {
  label: string;
  value: ComboboxOption | null;
  onChange: (o: ComboboxOption | null) => void;
  error?: string | undefined;
}

/** Station autocomplete backed by /catalog/stations (debounced 250 ms). */
export function StationPicker({ label, value, onChange, error }: StationPickerProps) {
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(query.trim()), 250);
    return () => window.clearTimeout(t);
  }, [query]);

  const { data = [], isFetching } = useQuery({
    queryKey: ['stations', debounced],
    queryFn: () => catalogApi.stations(debounced),
    enabled: debounced.length >= 1,
    staleTime: 5 * 60_000,
  });

  return (
    <Combobox
      label={label}
      value={value}
      onChange={onChange}
      onQueryChange={setQuery}
      options={data.map(stationOption)}
      loading={isFetching}
      placeholder="Station name or code"
      emptyText={debounced ? 'No stations found' : 'Type to search'}
      error={error}
    />
  );
}
