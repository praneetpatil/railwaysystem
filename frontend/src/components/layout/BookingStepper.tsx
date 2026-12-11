import type { ReactNode } from 'react';
import { Stepper } from '@/components/ui/Stepper';

export const BOOKING_STEPS = ['Select seats', 'Passengers', 'Pay', 'Ticket'] as const;

export interface BookingStepperProps {
  /** Zero-based step: 0 Select seats, 1 Passengers, 2 Pay, 3 Ticket. */
  current: 0 | 1 | 2 | 3;
  /** Usually a CountdownTimer: it stays visible while the user books. */
  timer?: ReactNode;
}

/** The booking progress bar with the hold countdown always in view. */
export function BookingStepper({ current, timer }: BookingStepperProps) {
  return (
    <div className="sticky top-14 z-30 -mx-4 border-b border-border bg-surface/95 px-4 py-3 backdrop-blur md:-mx-8 md:px-8">
      <div className="mx-auto flex max-w-content items-center gap-4">
        <Stepper steps={[...BOOKING_STEPS]} current={current} className="flex-1" />
        {timer && <div className="shrink-0">{timer}</div>}
      </div>
    </div>
  );
}
