import { AlertIcon, ArrowRightIcon, UploadIcon } from './Icons';

const ERROR_TITLES = {
  FILE_TOO_LARGE: 'That file is too large',
  UNSUPPORTED_FORMAT: 'That file isn’t supported',
  CORRUPT_AUDIO: 'We couldn’t read that audio file',
  DURATION_TOO_SHORT: 'That recording is too short',
  DURATION_TOO_LONG: 'That recording is too long',
  JOB_EXPIRED: 'These files are no longer available',
  QUEUE_FULL: 'The separator is busy right now',
  SERVICE_BUSY: 'The separator is busy right now',
  INSUFFICIENT_RESOURCES: 'The server is short on resources',
  PROCESSING_TIMEOUT: 'Processing took too long',
  NETWORK_ERROR: 'We lost the connection',
  OUTPUT_VALIDATION_FAILED: 'The finished files didn’t pass our checks',
  ENCODING_FAILED: 'We couldn’t create the MP3 files',
  SEPARATION_FAILED: 'We couldn’t separate this audio',
};

export default function ErrorPanel({
  error,
  onRetry,
  onStartOver,
  retryLabel = 'Try again',
  title,
  eyebrow = 'Something went wrong',
  startOverLabel = 'Choose another file',
}) {
  const heading = title || ERROR_TITLES[error?.code] || 'We couldn’t finish that';
  const canRetry = Boolean(onRetry) && error?.retryable !== false;

  return (
    <section className="panel error-panel" role="alert" aria-labelledby="error-title">
      <div className="error-icon" aria-hidden="true">
        <AlertIcon size={26} />
      </div>
      <p className="eyebrow">{eyebrow}</p>
      <h2 id="error-title">{heading}</h2>
      <p className="error-message">{error?.message || 'Something went wrong. Please try again.'}</p>
      {error?.code ? (
        <p className="error-reference">
          Reference: <code>{error.code}</code>
        </p>
      ) : null}

      <div className="error-actions">
        {canRetry ? (
          <button type="button" className="button primary" onClick={onRetry}>
            {retryLabel}
            <ArrowRightIcon size={18} />
          </button>
        ) : null}
        {onStartOver ? (
          <button type="button" className="button secondary" onClick={onStartOver}>
            <UploadIcon size={17} />
            {startOverLabel}
          </button>
        ) : null}
      </div>

      {error?.retryable === false && onStartOver ? (
        <p className="error-hint">Trying the same file again won’t help—choose a different file or fix this one first.</p>
      ) : null}
    </section>
  );
}
