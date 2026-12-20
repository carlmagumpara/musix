import { useEffect, useRef, useState } from 'react';
import { apiClient } from './api';
import { useConfig } from './hooks/useConfig';
import { useSeparationJob } from './hooks/useSeparationJob';
import {
  readAudioDuration,
  validateDuration,
  validateFileBasics,
} from './lib/audio';
import UploadPanel from './components/UploadPanel';
import ProcessingPanel from './components/ProcessingPanel';
import ResultPanel from './components/ResultPanel';
import ErrorPanel from './components/ErrorPanel';
import { ShieldIcon } from './components/Icons';

const READ_ERROR =
  'We couldn’t read that audio file. It may be damaged, or your browser may not support its codec. Try an MP3, WAV, or M4A file.';

function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg viewBox="0 0 40 40" width="40" height="40">
        <rect width="40" height="40" rx="12" fill="#17231c" />
        <g fill="none" strokeLinecap="round" strokeWidth="2.6">
          <path d="M8 20v0M12 16v8M16 11v18M20 14v12" stroke="#ff8a6b" />
          <path d="M24 9v22M28 14v12M32 18v4" stroke="#72d6c5" />
        </g>
      </svg>
    </span>
  );
}

export default function App({ api = apiClient, pollIntervalMs = 1000 }) {
  const configState = useConfig(api);
  const job = useSeparationJob(api, pollIntervalMs);

  const [selected, setSelected] = useState(null);
  const [options, setOptions] = useState(null);
  const [selectionError, setSelectionError] = useState(null);
  const [starting, setStarting] = useState(false);

  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const selectionToken = useRef(0);

  // Release the local preview URL when the app unmounts.
  useEffect(
    () => () => {
      if (selectedRef.current?.previewUrl) {
        URL.revokeObjectURL(selectedRef.current.previewUrl);
      }
    },
    [],
  );

  function clearSelected() {
    selectionToken.current += 1;
    if (selectedRef.current?.previewUrl) {
      URL.revokeObjectURL(selectedRef.current.previewUrl);
    }
    selectedRef.current = null;
    setSelected(null);
    setOptions(null);
    setSelectionError(null);
    setStarting(false);
  }

  async function handleFile(file) {
    const token = selectionToken.current + 1;
    selectionToken.current = token;
    setSelectionError(null);

    const basicProblem = validateFileBasics(file, configState.config);
    if (basicProblem) {
      setSelectionError(basicProblem);
      return;
    }

    setStarting(true);
    let previewUrl;
    try {
      previewUrl = URL.createObjectURL(file);
    } catch {
      setStarting(false);
      setSelectionError(READ_ERROR);
      return;
    }

    let duration;
    try {
      duration = await readAudioDuration(previewUrl);
    } catch {
      URL.revokeObjectURL(previewUrl);
      if (selectionToken.current === token) {
        setStarting(false);
        setSelectionError(READ_ERROR);
      }
      return;
    }
    if (selectionToken.current !== token) {
      URL.revokeObjectURL(previewUrl);
      return;
    }

    const durationProblem = validateDuration(duration, configState.config);
    if (durationProblem) {
      URL.revokeObjectURL(previewUrl);
      setStarting(false);
      setSelectionError(durationProblem);
      return;
    }

    setSelected({ file, previewUrl, duration });
    setOptions({
      bitrateKbps: configState.config.defaultBitrateKbps,
      normalize: Boolean(configState.config.normalizeDefault),
    });
    setStarting(false);
  }

  function handleStart() {
    if (!selected || !options || job.state.phase !== 'idle') return;
    const { file, previewUrl } = selected;
    const chosenOptions = { ...options };
    selectionToken.current += 1;
    URL.revokeObjectURL(previewUrl);
    selectedRef.current = null;
    setSelected(null);
    setOptions(null);
    setSelectionError(null);
    setStarting(false);
    void job.start(file, chosenOptions);
  }

  function handleStartOver() {
    selectionToken.current += 1;
    if (selectedRef.current?.previewUrl) {
      URL.revokeObjectURL(selectedRef.current.previewUrl);
    }
    selectedRef.current = null;
    setSelected(null);
    setOptions(null);
    setSelectionError(null);
    setStarting(false);
    job.reset();
  }

  function renderFlow() {
    const config = configState.config;
    if (!config) return null;
    const phase = job.state.phase;

    if (phase === 'idle') {
      return (
        <UploadPanel
          config={config}
          selected={selected}
          options={
            options || {
              bitrateKbps: config.defaultBitrateKbps,
              normalize: Boolean(config.normalizeDefault),
            }
          }
          selectionError={selectionError}
          onFile={handleFile}
          onClear={clearSelected}
          onProcess={handleStart}
          onOptionsChange={setOptions}
          busy={starting}
        />
      );
    }

    if (phase === 'uploading' || phase === 'processing') {
      return <ProcessingPanel phaseState={job.state} />;
    }

    if (phase === 'completed') {
      return (
        <ResultPanel
          job={job.state.job}
          retentionMinutes={config.retentionMinutes}
          onStartOver={handleStartOver}
        />
      );
    }

    const reconnecting = job.state.retryAction === 'poll';
    return (
      <ErrorPanel
        error={job.state.error}
        title={reconnecting ? 'We lost contact with the server' : undefined}
        eyebrow={reconnecting ? 'Connection interrupted' : 'Something went wrong'}
        retryLabel={reconnecting ? 'Reconnect' : 'Try again'}
        onRetry={job.retry}
        onStartOver={handleStartOver}
      />
    );
  }

  return (
    <div className="app-shell">
      <header className="site-header">
        <div className="brand">
          <BrandMark />
          <div className="brand-copy">
            <span className="brand-name">Musix</span>
            <span className="brand-sub">Voice + music splitter</span>
          </div>
        </div>
        <span className="header-note">
          <ShieldIcon size={16} />
          Runs on this server
        </span>
      </header>

      <main className="app-main" data-phase={job.state.phase}>
        <section className="hero" aria-labelledby="hero-title">
          <p className="eyebrow hero-eyebrow">
            <span className="eyebrow-line" aria-hidden="true" />
            AI audio separation
          </p>
          <h1 id="hero-title">
            Split the <span className="hl hl-voice">voice</span> from the{' '}
            <span className="hl hl-music">music.</span>
          </h1>
          <p className="hero-copy">
            One recording in, two synchronized MP3s out: a voice-only track and a
            background-music-only track, isolated with AI.
          </p>
        </section>

        <div className="workspace">
          {configState.status === 'loading' ? (
            <section className="panel state-panel" aria-live="polite">
              <span className="spinner spinner-dark" aria-hidden="true" />
              <p>Getting things ready…</p>
            </section>
          ) : null}

          {configState.status === 'error' ? (
            <ErrorPanel
              error={configState.error}
              eyebrow="Connection problem"
              title="We couldn’t load the app"
              retryLabel="Reload"
              onRetry={configState.reload}
            />
          ) : null}

          {configState.status === 'ready' ? renderFlow() : null}
        </div>
      </main>

      <footer className="site-footer">
        <p>
          Uploaded audio is processed on this server and never sent to third-party services.
          Temporary files are deleted automatically.
        </p>
      </footer>
    </div>
  );
}
