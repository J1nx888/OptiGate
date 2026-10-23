import { isAxiosError } from 'axios';

/** Shape of every error body the OptiGate API returns (the internal planning notes). */
export interface ApiErrorBody {
  error: {
    code: string;
    text: string;
    params?: Record<string, string | number>;
    field?: string;
  };
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== 'object' || value === null || !('error' in value)) return false;
  const inner = value.error;
  return (
    typeof inner === 'object' &&
    inner !== null &&
    typeof (inner as { code?: unknown }).code === 'string' &&
    typeof (inner as { text?: unknown }).text === 'string'
  );
}

/**
 * A failed API call. `code` is a stable i18n key under the `server`
 * namespace; `text` is the server's English wording, used as the fallback.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly params: Record<string, string | number>;
  readonly field: string | undefined;

  constructor(
    status: number,
    code: string,
    text: string,
    params: Record<string, string | number> = {},
    field?: string,
  ) {
    super(text);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.params = params;
    this.field = field;
  }

  /** From a status and an already-parsed body (a download reads its error
   *  body itself: it arrives as a Blob, not JSON). */
  static fromBody(status: number, body: unknown): ApiError {
    if (isApiErrorBody(body)) {
      return new ApiError(
        status,
        body.error.code,
        body.error.text,
        body.error.params ?? {},
        body.error.field,
      );
    }
    if (status === 0) {
      return new ApiError(0, 'network.unreachable', 'The dashboard could not be reached.');
    }
    return new ApiError(status, 'http.unexpected', `Unexpected response (${status}).`);
  }

  static from(error: unknown): ApiError {
    if (error instanceof ApiError) return error;
    if (isAxiosError(error)) {
      return ApiError.fromBody(error.response?.status ?? 0, error.response?.data);
    }
    return new ApiError(
      0,
      'client.unexpected',
      error instanceof Error ? error.message : 'Unknown error',
    );
  }
}
