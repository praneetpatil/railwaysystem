import { api } from './client';
import type { components } from './schema';

type S = components['schemas'];

export type RunAdmin = S['RunAdmin'];
export type RunStatus = S['RunStatusEnum'];
export type Strategy = S['StrategyEnum'];
export type Isolation = S['IsolationEnum'];
export type ConcurrencyConfig = S['Config'];
export type Summary = S['Summary'];
export type Snapshot = S['Snapshot'];
export type Alert = S['Alert'];
export type InvariantViolation = S['InvariantViolation'];
export type CheckRun = S['CheckRun'];
export type Deadlock = S['Deadlock'];
export type LockEvent = S['LockEvent'];

interface Page<T> {
  count: number;
  results: T[];
}

export interface TrainRouteStop {
  stop_seq: number;
  station_code: string;
  station_name: string;
}

export const adminApi = {
  // runs & seats
  async runs(params: { status?: string; date?: string }): Promise<RunAdmin[]> {
    const { data } = await api.get<Page<RunAdmin>>('/inventory/admin/runs/', { params });
    return data.results;
  },
  async openRun(runId: number): Promise<RunAdmin> {
    const { data } = await api.post<RunAdmin>(`/inventory/admin/runs/${runId}/open/`);
    return data;
  },
  async route(trainNo: string): Promise<TrainRouteStop[]> {
    const { data } = await api.get<{ route: TrainRouteStop[] }>(`/catalog/trains/${trainNo}/`);
    return data.route;
  },
  async block(runId: number, seatIds: number[], reason: string): Promise<number> {
    const { data } = await api.post<{ changed: number }>(
      `/inventory/admin/runs/${runId}/seats/block/`,
      { seat_ids: seatIds, reason },
    );
    return data.changed;
  },
  async unblock(runId: number, seatIds: number[], reason: string): Promise<number> {
    const { data } = await api.post<{ changed: number }>(
      `/inventory/admin/runs/${runId}/seats/unblock/`,
      { seat_ids: seatIds, reason },
    );
    return data.changed;
  },

  // concurrency
  async config(): Promise<ConcurrencyConfig> {
    const { data } = await api.get<ConcurrencyConfig>('/concurrency/config/');
    return data;
  },
  async setConfig(cfg: ConcurrencyConfig): Promise<ConcurrencyConfig> {
    const { data } = await api.put<ConcurrencyConfig>('/concurrency/config/', cfg);
    return data;
  },
  async deadlocks(): Promise<Deadlock[]> {
    const { data } = await api.get<Page<Deadlock>>('/concurrency/deadlocks/');
    return data.results;
  },
  async lockEvents(txnId?: string): Promise<LockEvent[]> {
    const { data } = await api.get<Page<LockEvent>>('/concurrency/lock-events/', {
      params: txnId ? { txn_id: txnId } : {},
    });
    return data.results;
  },

  // monitoring
  async summary(): Promise<Summary> {
    const { data } = await api.get<Summary>('/monitoring/summary/');
    return data;
  },
  async snapshots(): Promise<Snapshot[]> {
    const { data } = await api.get<Snapshot[]>('/monitoring/snapshots/');
    return data;
  },
  async alerts(open: boolean): Promise<Alert[]> {
    const { data } = await api.get<Page<Alert>>('/monitoring/alerts/', {
      params: open ? { open: true } : {},
    });
    return data.results;
  },
  async ackAlert(id: number): Promise<Alert> {
    const { data } = await api.post<Alert>(`/monitoring/alerts/${id}/ack/`);
    return data;
  },
  async violations(open: boolean): Promise<InvariantViolation[]> {
    const { data } = await api.get<Page<InvariantViolation>>('/monitoring/invariants/', {
      params: open ? { open: true } : {},
    });
    return data.results;
  },
  async runInvariants(): Promise<CheckRun> {
    const { data } = await api.post<CheckRun>('/monitoring/invariants/run/');
    return data;
  },
};
