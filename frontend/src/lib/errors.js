/** Convert unknown thrown values into the small error shape the UI renders. */

export const GENERIC_ERROR = {
  code: 'INTERNAL_ERROR',
  message: 'Something went wrong on our side. Please try again.',
  retryable: true,
};

export function normalizeError(error, fallback = GENERIC_ERROR) {
  if (
    error &&
    typeof error === 'object' &&
    typeof error.code === 'string' &&
    typeof error.message === 'string'
  ) {
    return {
      code: error.code,
      message: error.message,
      retryable: Boolean(error.retryable),
    };
  }
  return { ...fallback };
}

export function errorFromJob(job) {
  if (job?.error && typeof job.error.code === 'string' && typeof job.error.message === 'string') {
    return {
      code: job.error.code,
      message: job.error.message,
      retryable: Boolean(job.error.retryable),
    };
  }
  if (job?.status === 'expired') {
    return {
      code: 'JOB_EXPIRED',
      message: 'Those files are no longer available. They’re deleted automatically after a short time.',
      retryable: true,
    };
  }
  return {
    code: 'SEPARATION_FAILED',
    message: 'We couldn’t finish processing this audio. Please try again.',
    retryable: true,
  };
}
