import { Check, Clock, Lock, X, type LucideIcon } from 'lucide-react';

export type SeatStatus = 'AVAILABLE' | 'SELECTED' | 'HELD' | 'BOOKED' | 'BLOCKED';

export interface SeatStyle {
  label: string;
  icon: LucideIcon | null;
  /** Fill, border and text colours (tokens, so they follow the theme). */
  classes: string;
}

/** Seat legend (Block C): every status has colour AND an icon / pattern AND a text label. */
export const SEAT_STYLES: Record<SeatStatus, SeatStyle> = {
  AVAILABLE: {
    label: 'Available',
    icon: null,
    classes: 'bg-seat-available border-seat-available-border text-text',
  },
  SELECTED: {
    label: 'Selected',
    icon: Check,
    classes: 'bg-seat-selected border-seat-selected-border text-primary-fg',
  },
  HELD: {
    label: 'On hold',
    icon: Clock,
    classes: 'bg-seat-held border-seat-held-border text-text',
  },
  BOOKED: {
    label: 'Booked',
    icon: X,
    // diagonal stripes make "booked" visible without colour
    classes:
      'bg-seat-booked border-seat-booked-border text-text-muted bg-[repeating-linear-gradient(135deg,transparent_0,transparent_4px,rgb(var(--seat-booked-border)/0.45)_4px,rgb(var(--seat-booked-border)/0.45)_6px)]',
  },
  BLOCKED: {
    label: 'Not bookable',
    icon: Lock,
    classes: 'bg-seat-blocked border-seat-blocked-border text-text-muted',
  },
};

export const SEAT_STATUS_ORDER: SeatStatus[] = [
  'AVAILABLE',
  'SELECTED',
  'HELD',
  'BOOKED',
  'BLOCKED',
];

export const BERTH_NAMES: Record<string, string> = {
  LB: 'lower berth',
  MB: 'middle berth',
  UB: 'upper berth',
  SL: 'side lower berth',
  SU: 'side upper berth',
  WS: 'window seat',
  MS: 'middle seat',
  AS: 'aisle seat',
};
