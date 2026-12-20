/**
 * Browser API client. Every failure is normalised into an ApiError carrying a
 * safe, display-ready message (never a raw stack or HTML error page).
 */

export class ApiError extends Error {
  constructor({ code, message, retryable = false, status = 0 }) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.retryable = retryable;
    this.status = status;
  }
}

const HTTP_FALLBACKS = {
  404: {
    code: 'JOB_NOT_FOUND',
    message: 'We couldn’t find that job. It may have been removed.',
    retryable: false,
  },
  409: {
    code: 'JOB_NOT_READY',
    message: 'Those files aren’t ready yet. Please try again in a moment.',
    retryable: true,
  },
  410: {
    code: 'JOB_EXPIRED',
    message: 'Those files are no longer available. They’re deleted automatically after a short time.',
    retryable: true,
  },
  413: {
    code: 'FILE_TOO_LARGE',
    message: 'That file is too large for the server. Try a shorter or smaller file.',
    retryable: false,
  },
  415: {
    code: 'UNSUPPORTED_FORMAT',
    message: 'That file isn’t a supported MP3, WAV, or M4A audio file.',
    retryable: false,
  },
  429: {
    code: 'QUEUE_FULL',
    message: 'The separator is busy right now. Please try again in a moment.',
    retryable: true,
  },
  503: {
    code: 'SERVICE_BUSY',
    message: 'The separator is busy right now. Please try again in a moment.',
    retryable: true,
  },
  504: {
    code: 'PROCESSING_TIMEOUT',
    message: 'That request took too long. Please try again.',
    retryable: true,
  },
};

const NETWORK_MESSAGE = 'We couldn’t reach the server. Check your connection and try again.';

function safeErrorFromPayload(payload) {
  const error = payload && typeof payload === 'object' && payload.error;
  if (!error || typeof error !== 'object' || typeof error.code !== 'string') return null;
  const message =
    typeof error.message === 'string' && error.message.trim()
      ? error.message
      : 'Something went wrong. Please try again.';
  return new ApiError({
    code: error.code,
    message,
    retryable: Boolean(error.retryable),
  });
}

export function errorFromPayload(status, payload) {
  const serverError = safeErrorFromPayload(payload);
  if (serverError) {
    serverError.status = status;
    return serverError;
  }
  const fallback = HTTP_FALLBACKS[status] || {
    code: status >= 500 ? 'INTERNAL_ERROR' : 'REQUEST_FAILED',
    message:
      status >= 500
        ? 'Something went wrong on the server. Please try again.'
        : 'That request couldn’t be completed. Please try again.',
    retryable: status >= 500 || status === 408,
  };
  return new ApiError({ ...fallback, status });
}

async function readErrorResponse(response) {
  let payload = null;
  try {
    const text = await response.text();
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = null;
  }
  return errorFromPayload(response.status, payload);
}

async function requestJson(url, { signal, timeoutMs = 20000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const abort = () => controller.abort();
  if (signal) {
    if (signal.aborted) abort();
    else signal.addEventListener('abort', abort, { once: true });
  }

  let response;
  try {
    response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      signal: controller.signal,
    });
  } catch (error) {
    if (error?.name === 'AbortError' && signal?.aborted) throw error;
    throw new ApiError({ code: 'NETWORK_ERROR', message: NETWORK_MESSAGE, retryable: true });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', abort);
  }

  if (!response.ok) throw await readErrorResponse(response);
  try {
    return await response.json();
  } catch {
    throw new ApiError({
      code: 'INTERNAL_ERROR',
      message: 'The server sent an unexpected response. Please try again.',
      retryable: true,
      status: response.status,
    });
  }
}

export async function fetchConfig() {
  return requestJson('/api/config');
}

export async function fetchJob(jobId) {
  return requestJson(`/api/jobs/${encodeURIComponent(jobId)}`);
}

/**
 * Upload with XHR so progress is observable. Resolves with the created job
 * (HTTP 202); rejects with ApiError.
 */
export function uploadJob(file, options, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/jobs');
    xhr.timeout = 15 * 60 * 1000;
    xhr.setRequestHeader('Accept', 'application/json');

    xhr.upload.addEventListener('progress', (event) => {
      if (!event.lengthComputable || !event.total) return;
      if (typeof onProgress === 'function') {
        onProgress(Math.min(99, Math.round((event.loaded / event.total) * 100)));
      }
    });

    xhr.addEventListener('load', () => {
      let payload = null;
      try {
        payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        payload = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        if (payload && typeof payload.id === 'string') {
          resolve(payload);
        } else {
          reject(
            errorFromPayload(500, {
              error: {
                code: 'INTERNAL_ERROR',
                message: 'The server sent an unexpected response. Please try again.',
                retryable: true,
              },
            }),
          );
        }
        return;
      }
      reject(errorFromPayload(xhr.status, payload));
    });

    xhr.addEventListener('error', () => {
      reject(
        new ApiError({
          code: 'NETWORK_ERROR',
          message: 'We couldn’t upload the file because the connection failed. Check your connection and try again.',
          retryable: true,
        }),
      );
    });
    xhr.addEventListener('timeout', () => {
      reject(
        new ApiError({
          code: 'NETWORK_ERROR',
          message: 'The upload timed out. Check your connection and try again.',
          retryable: true,
        }),
      );
    });
    xhr.addEventListener('abort', () => {
      reject(new ApiError({ code: 'NETWORK_ERROR', message: 'The upload was cancelled.', retryable: true }));
    });

    const form = new FormData();
    form.append('file', file, file.name);
    form.append('bitrate_kbps', String(options.bitrateKbps));
    form.append('normalize', String(Boolean(options.normalize)));
    xhr.send(form);
  });
}

export function downloadUrl(jobId, kind, download = true) {
  const base = `/api/jobs/${encodeURIComponent(jobId)}/download/${encodeURIComponent(kind)}`;
  return download ? `${base}?download=true` : base;
}

export const apiClient = {
  fetchConfig,
  fetchJob,
  uploadJob,
};
