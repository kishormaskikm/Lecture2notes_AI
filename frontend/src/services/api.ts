import axios from 'axios';
import { ApiErrorEnvelope, ApiRequestError } from '@/types/job';

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.trim() || 'http://localhost:8000';

export const api = axios.create({
  baseURL: API_BASE_URL,
});

export function toApiRequestError(err: unknown): ApiRequestError {
  if (err instanceof ApiRequestError) {
    return err;
  }

  if (axios.isAxiosError<ApiErrorEnvelope>(err)) {
    const status = err.response?.status ?? null;
    const data = err.response?.data;

    if (data?.error?.message) {
      return new ApiRequestError(
        data.error.message,
        status,
        data.error.type ?? null,
      );
    }

    if (typeof data?.detail === 'string') {
      return new ApiRequestError(data.detail, status);
    }

    if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
      return new ApiRequestError(data.detail[0].msg, status, 'ValidationError');
    }

    if (status === 413) {
      return new ApiRequestError(
        'The video exceeds the server maximum upload size.',
        413,
      );
    }

    if (err.code === 'ERR_NETWORK' || !err.response) {
      return new ApiRequestError(
        `Cannot reach backend at ${API_BASE_URL}. Confirm the FastAPI server is running and CORS allows this origin.`,
        null,
        'NetworkError',
      );
    }

    return new ApiRequestError(err.message || 'Request failed.', status);
  }

  if (err instanceof Error) {
    return new ApiRequestError(err.message);
  }

  return new ApiRequestError('An unexpected error occurred.');
}
