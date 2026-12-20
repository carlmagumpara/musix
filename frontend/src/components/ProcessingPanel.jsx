import { useEffect, useState } from 'react';
import { formatElapsed } from '../lib/audio';
import { AlertIcon, CheckIcon, ClockIcon } from './Icons';

const STAGE_COPY = {
  queued: 'Waiting for a free separator. Your file is in the queue.',
  preparing: 'Decoding and preparing your audio…',
  separating: 'AI is separating voice from background music. This is the longest step.',
  encoding: 'Encoding both tracks as MP3 files…',
  validating: 'Checking that both MP3 files are valid and in sync…',
};

const STEPS = [
  { label: 'Upload', detail: 'Secure transfer' },
  { label: 'Separate', detail: 'AI vocal isolation' },
  { label: 'Encode', detail: 'Two aligned MP3s' },
];

function useElapsed(startIso) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    if (!startIso) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [startIso]);
  const start = startIso ? Date.parse(startIso) : Number.NaN;
  if (!Number.isFinite(start)) return null;
  return Math.max(0, Math.floor((now - start) / 1000));
}

function stepFor(phaseState) {
  if (phaseState.phase === 'uploading') return 0;
  const stage = phaseState.job?.stage;
  if (stage === 'encoding' || stage === 'validating') return 2;
  return 1;
}

export default function ProcessingPanel({ phaseState }) {
  const isUploading = phaseState.phase === 'uploading';
  const job = isUploading ? null : phaseState.job;
  const request = phaseState.request;
  const uploadProgress = isUploading ? phaseState.uploadProgress : null;
  const elapsed = useElapsed(job?.createdAt);
  const activeStep = stepFor(phaseState);

  let title = 'Separating your audio';
  let statusCopy = STAGE_COPY[job?.stage] || 'Working on your audio…';
  let indeterminate = false;
  let percent = null;

  if (isUploading) {
    title = 'Uploading your audio';
    const value = Math.max(0, Math.min(100, Math.round(uploadProgress || 0)));
    statusCopy = value >= 100 ? 'Finishing upload and checking your file…' : 'Sending your file to the separator…';
    percent = value;
  } else if (job.status === 'queued' || typeof job.progress !== 'number') {
    title = 'Waiting for the separator';
    indeterminate = true;
  } else {
    percent = Math.max(0, Math.min(100, Math.round(job.progress)));
  }

  return (
    <section className="panel processing-panel" aria-labelledby="processing-title">
      <div className="separation-visual" aria-hidden="true">
        {Array.from({ length: 9 }, (_, index) => (
          <span key={index} style={{ '--bar-index': index }} />
        ))}
      </div>

      <p className="eyebrow">{isUploading ? 'Step 1 of 3 · Upload' : activeStep === 2 ? 'Step 3 of 3 · Encode' : 'Step 2 of 3 · Separate'}</p>
      <h2 id="processing-title" className="processing-title">
        {title}
      </h2>
      <p className="processing-file" title={request?.file?.name}>
        {request?.file?.name}
      </p>

      <ol className="stage-steps" aria-label="Processing stages">
        {STEPS.map((step, index) => {
          const stateClass = index < activeStep ? 'is-done' : index === activeStep ? 'is-active' : '';
          return (
            <li
              key={step.label}
              className={`stage-step ${stateClass}`}
              aria-current={index === activeStep ? 'step' : undefined}
            >
              <span className="step-marker" aria-hidden="true">
                {index < activeStep ? <CheckIcon size={13} /> : index + 1}
              </span>
              <span className="step-copy">
                <span className="step-label">{step.label}</span>
                <span className="step-detail">{step.detail}</span>
              </span>
            </li>
          );
        })}
      </ol>

      <div className="progress-block">
        <div className="progress-meta">
          <span>{statusCopy}</span>
          {percent !== null ? <span className="progress-value">{percent}%</span> : null}
        </div>
        <div
          className={`progress-track ${indeterminate ? 'is-indeterminate' : ''}`}
          role="progressbar"
          aria-label="Separation progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent ?? undefined}
          aria-valuetext={percent !== null ? `${percent}%` : statusCopy}
        >
          <div
            className="progress-fill"
            style={percent !== null ? { width: `${percent}%` } : undefined}
          />
        </div>
      </div>

      {phaseState.connectionWarning ? (
        <p className="connection-warning" role="status">
          <AlertIcon size={17} />
          Connection interrupted. Trying to reconnect…
        </p>
      ) : null}

      <div className="processing-foot">
        <p>
          <ClockIcon size={16} />
          Keep this tab open. Separation runs on the server and can take a few minutes, especially
          on CPU-only machines.
        </p>
        {elapsed !== null ? <span className="elapsed">Elapsed {formatElapsed(elapsed)}</span> : null}
      </div>
    </section>
  );
}
