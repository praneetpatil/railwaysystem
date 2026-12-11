import { api } from './client';
import type { components } from './schema';

type S = components['schemas'];

export type Station = S['Station'];
export type ClassOption = S['ClassOption'];
export type AvailabilityStatus = S['AvailabilityStatusEnum'];
export type Coach = S['Coach'];
export type BerthStatus = S['BerthStatusEnum'];

export interface StopFrom {
  code: string;
  seq: number;
  departure: string;
  day_offset: number;
}
export interface StopTo {
  code: string;
  seq: number;
  arrival: string;
  day_offset: number;
}
export interface SearchResult extends Omit<S['SearchResult'], 'classes'> {
  classes: ClassOption[];
  from: StopFrom;
  to: StopTo;
}

export interface SearchParams {
  from: string;
  to: string;
  date: string;
  class?: string | undefined;
  quota?: string | undefined;
}

export interface Berth {
  seat_id: number;
  berth_no: number;
  berth_type: string;
  compartment_no: number;
  quota_code: string;
  status: BerthStatus;
  hold_expires_at: string | null;
  is_mine: boolean;
  /** Version of the newest live update applied to this berth (client side only). */
  version?: number;
}
export interface SeatMapData {
  run_id: number;
  run_coach_id: number;
  coach_label: string;
  class_code: string;
  berths: Berth[];
  from?: string;
  to?: string;
  from_seq?: number;
  to_seq?: number;
}

export interface Journey {
  from: string;
  to: string;
}

export const catalogApi = {
  async stations(q: string): Promise<Station[]> {
    const { data } = await api.get<Station[]>('/catalog/stations/', { params: { q } });
    return data;
  },
  async search(p: SearchParams): Promise<SearchResult[]> {
    const { data } = await api.get<{ results: SearchResult[] }>('/catalog/trains/search/', {
      params: p,
    });
    return data.results;
  },
  async coaches(runId: number, j: Journey, cls?: string): Promise<Coach[]> {
    const { data } = await api.get<Coach[]>(`/inventory/runs/${runId}/coaches/`, {
      params: { ...j, ...(cls ? { class: cls } : {}) },
    });
    return data;
  },
  async seatMap(runId: number, coachId: number, j: Journey): Promise<SeatMapData> {
    const { data } = await api.get<SeatMapData>(
      `/inventory/runs/${runId}/coaches/${coachId}/seatmap/`,
      { params: j },
    );
    return data;
  },
};
