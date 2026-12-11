import { forwardRef } from 'react';
import { Input, type InputProps } from './Input';

export interface DatePickerProps extends Omit<InputProps, 'type' | 'min' | 'max'> {
  /** How many days ahead may be picked (default 60, the general booking window). */
  maxDaysAhead?: number;
  /** Override "today" (tests). */
  today?: Date;
}

/** yyyy-mm-dd in the browser's local time. */
export function toDateInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Native date input limited to today ... today + maxDaysAhead. */
export const DatePicker = forwardRef<HTMLInputElement, DatePickerProps>(function DatePicker(
  { maxDaysAhead = 60, today, ...rest },
  ref,
) {
  const start = today ?? new Date();
  const end = new Date(start);
  end.setDate(end.getDate() + maxDaysAhead);
  return <Input ref={ref} type="date" min={toDateInput(start)} max={toDateInput(end)} {...rest} />;
});
