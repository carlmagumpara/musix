import { useEffect, useReducer, useRef } from 'react';
import { GENERIC_ERROR, errorFromJob, normalizeError } from '../lib/errors';

const INITIAL_STATE = { phase: 'idle' };

function reducer(state, action) {
  switch (action.type) {
    case 'reset':
      return INITIAL_STATE;
    case 'upload_started':
      return { phase: 'uploading', uploadProgress: 0, request: action.request };
    case 'upload_progress':
      if (state.phase !== 'uploading') return state;
      return { ...state, uploadProgress: Math.max(state.uploadProgress, Math.min(100, action.progress)) };
    case 'job_received':
      if (state.phase !== 'uploading') return state;
      return { phase: 'processing', job: action.job, request: state.request, connectionWarning: false };
    case 'job_update':
      if (state.phase !== 'processing') return state;
      return { ...state, job: action.job, connectionWarning: false };
    case 'poll_warning':
      if (state.phase !== 'processing') return state;
      return { ...state, connectionWarning: true };
    case 'completed':
      if (state.phase !== 'uploading' && state.phase !== 'processing') return state;
      return { phase: 'completed', job: action.job, request: state.request };
    case 'job_error':
      if (state.phase !== 'uploading' && state.phase !== 'processing') return state;
      return { phase: 'error', error: action.error, request: state.request, retryAction: 'restart' };
    case 'upload_error':
      if (state.phase !== 'uploading') return state;
      return { phase: 'error', error: action.error, request: state.request, retryAction: 'restart' };
    case 'poll_fatal':
      if (state.phase !== 'processing') return state;
      return { phase: 'error', error: action.error, request: state.request, retryAction: 'restart' };
    case 'poll_failed':
      if (state.phase !== 'processing') return state;
      return {
        phase: 'error',
        error: action.error,
        request: state.request,
        retryAction: 'poll',
        jobId: action.jobId,
        lastJob: action.lastJob,
      };
    case 'resume_poll':
      if (state.phase !== 'error' || state.retryAction !== 'poll' || !state.lastJob) return state;
      return { phase: 'processing', job: state.lastJob, request: state.request, connectionWarning: false };
    default:
      return state;
  }
}

function missingOutputsError(job) {
  const outputs = Array.isArray(job?.outputs) ? job.outputs : [];
  const kinds = outputs.map((output) => output?.kind).sort();
  const valid =
    outputs.length === 2 &&
    kinds[0] === 'music' &&
    kinds[1] === 'voice' &&
    outputs.every(
      (output) =>
        typeof output.filename === 'string' &&
        typeof output.url === 'string' &&
        typeof output.durationSeconds === 'number',
    );
  if (valid) return null;
  return {
    code: 'OUTPUT_VALIDATION_FAILED',
    message: 'The finished MP3 files were incomplete, so they weren’t shown. Please try again.',
    retryable: true,
  };
}

/**
 * State machine for one upload → process → download attempt.
 *
 * `retryAction` differs by failure:
 *  - "restart": file is still in memory; retry starts a fresh upload.
 *  - "poll": the job was fine but status checks lost connection; retry resumes
 *    polling the same job instead of reprocessing the audio.
 */
export function useSeparationJob(api, pollIntervalMs = 1000) {
  const [state, dispatch] = useReducer(reducer, INITIAL_STATE);
  const stateRef = useRef(state);
  stateRef.current = state;
  const tokenRef = useRef(0);
  const timerRef = useRef(null);
  const mountedRef = useRef(false);
  const maxPollFailures = 5;
  const maxBackoffMs = Math.min(5000, Math.max(pollIntervalMs * 10, pollIntervalMs * 20));

  const clearTimer = () => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };
  const isActive = (token) => mountedRef.current && tokenRef.current === token;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      tokenRef.current += 1;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, []);

  function schedulePoll(token, jobId, failures = 0) {
    const delay =
      failures === 0 ? pollIntervalMs : Math.min(maxBackoffMs, pollIntervalMs * 2 ** failures);
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      void pollOnce(token, jobId, failures);
    }, delay);
  }

  function handlePollFailure(token, jobId, failures, error) {
    if (!isActive(token)) return;
    if (error && error.retryable === false) {
      dispatch({ type: 'poll_fatal', error: normalizeError(error) });
      return;
    }
    const nextFailures = failures + 1;
    if (nextFailures >= maxPollFailures) {
      const current = stateRef.current;
      if (current.phase !== 'processing') return;
      dispatch({
        type: 'poll_failed',
        jobId,
        lastJob: current.job,
        error: {
          code: 'NETWORK_ERROR',
          message:
            'We lost contact with the server while checking your job. It may still be processing. Reconnect to check again.',
          retryable: true,
        },
      });
      return;
    }
    dispatch({ type: 'poll_warning' });
    schedulePoll(token, jobId, nextFailures);
  }

  function handleTerminalJob(token, job) {
    if (!isActive(token)) return;
    if (job.status === 'completed') {
      const invalid = missingOutputsError(job);
      if (invalid) dispatch({ type: 'job_error', error: invalid });
      else dispatch({ type: 'completed', job });
      return;
    }
    if (job.status === 'failed' || job.status === 'expired') {
      dispatch({ type: 'job_error', error: errorFromJob(job) });
    }
  }

  async function pollOnce(token, jobId, failures) {
    if (!isActive(token)) return;
    let job;
    try {
      job = await api.fetchJob(jobId);
    } catch (error) {
      handlePollFailure(token, jobId, failures, error);
      return;
    }
    if (!isActive(token)) return;
    if (!job || typeof job.status !== 'string') {
      handlePollFailure(token, jobId, failures, {
        code: 'INTERNAL_ERROR',
        message: 'The server sent an unexpected response.',
        retryable: true,
      });
      return;
    }
    if (job.status === 'completed' || job.status === 'failed' || job.status === 'expired') {
      handleTerminalJob(token, job);
      return;
    }
    dispatch({ type: 'job_update', job });
    schedulePoll(token, jobId, 0);
  }

  function handleFirstJob(token, job) {
    if (!isActive(token)) return;
    if (job.status === 'completed' || job.status === 'failed' || job.status === 'expired') {
      handleTerminalJob(token, job);
      return;
    }
    dispatch({ type: 'job_received', job });
    schedulePoll(token, job.id, 0);
  }

  async function start(file, options) {
    clearTimer();
    const token = tokenRef.current + 1;
    tokenRef.current = token;
    const request = { file, options: { ...options } };
    dispatch({ type: 'upload_started', request });

    let job;
    try {
      job = await api.uploadJob(file, request.options, (progress) => {
        if (isActive(token)) dispatch({ type: 'upload_progress', progress });
      });
    } catch (error) {
      if (isActive(token)) dispatch({ type: 'upload_error', error: normalizeError(error) });
      return;
    }
    if (!isActive(token)) return;
    if (!job || typeof job.id !== 'string' || typeof job.status !== 'string') {
      dispatch({ type: 'upload_error', error: { ...GENERIC_ERROR } });
      return;
    }
    handleFirstJob(token, job);
  }

  function reset() {
    tokenRef.current += 1;
    clearTimer();
    dispatch({ type: 'reset' });
  }

  function retry() {
    const current = stateRef.current;
    if (current.phase !== 'error') return;
    if (current.retryAction === 'poll' && current.jobId) {
      clearTimer();
      const token = tokenRef.current + 1;
      tokenRef.current = token;
      dispatch({ type: 'resume_poll' });
      schedulePoll(token, current.jobId, 0);
      return;
    }
    if (current.request?.file) {
      void start(current.request.file, current.request.options);
    }
  }

  return { state, start, retry, reset };
}
