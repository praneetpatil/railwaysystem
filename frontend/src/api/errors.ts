import { isAxiosError } from 'axios';

/** The backend's error shape: {"error": {"code", "message", "details"}}. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** Field errors of a VALIDATION_ERROR: {field: [messages]}. */
  get fieldErrors(): Record<string, string[]> {
    const fields = this.details['fields'];
    if (!fields || typeof fields !== 'object') return {};
    const out: Record<string, string[]> = {};
    for (const [name, value] of Object.entries(fields as Record<string, unknown>)) {
      out[name] = Array.isArray(value) ? value.map(String) : [String(value)];
    }
    return out;
  }
}

interface ErrorBody {
  error?: { code?: string; message?: string; details?: Record<string, unknown> };
}

/** Convert anything thrown by axios into an ApiError. */
export function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  if (isAxiosError(err)) {
    const body = err.response?.data as ErrorBody | undefined;
    if (err.response && body?.error) {
      return new ApiError(
        err.response.status,
        body.error.code ?? 'ERROR',
        body.error.message ?? 'Something went wrong.',
        body.error.details ?? {},
      );
    }
    if (err.response) {
      return new ApiError(
        err.response.status,
        'HTTP_ERROR',
        `Request failed (${err.response.status}).`,
      );
    }
    return new ApiError(0, 'NETWORK_ERROR', 'Cannot reach the server. Check your connection.');
  }
  return new ApiError(0, 'UNKNOWN', err instanceof Error ? err.message : 'Unexpected error.');
}
