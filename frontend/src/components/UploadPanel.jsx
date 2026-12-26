import { useRef, useState } from 'react';
import {
  AlertIcon,
  ArrowRightIcon,
  FileAudioIcon,
  LockIcon,
  SparklesIcon,
  UploadIcon,
} from './Icons';
import AudioPlayer from './AudioPlayer';
import ExportOptions from './ExportOptions';
import { extensionOf, formatBytes, formatDuration, formatLimitSeconds } from '../lib/audio';

const MIME_BY_EXTENSION = {
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  m4a: 'audio/mp4,audio/x-m4a,audio/m4a',
  ogg: 'audio/ogg',
  flac: 'audio/flac',
};

function acceptAttribute(formats) {
  return formats
    .flatMap((format) => [`.${format}`, ...(MIME_BY_EXTENSION[format]?.split(',') || [])])
    .join(',');
}

export default function UploadPanel({
  config,
  selected,
  options,
  selectionError,
  onFile,
  onClear,
  onProcess,
  onOptionsChange,
  busy = false,
}) {
  const inputRef = useRef(null);
  const [dragActive, setDragActive] = useState(false);

  function openPicker() {
    if (busy) return;
    inputRef.current?.click();
  }

  function handleInput(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (file && !busy) onFile(file);
  }

  function handleDragOver(event) {
    event.preventDefault();
    event.stopPropagation();
    if (!busy && !dragActive) setDragActive(true);
  }

  function handleDragLeave(event) {
    event.preventDefault();
    if (event.currentTarget.contains(event.relatedTarget)) return;
    setDragActive(false);
  }

  function handleDrop(event) {
    event.preventDefault();
    event.stopPropagation();
    setDragActive(false);
    const file = event.dataTransfer?.files?.[0];
    if (file && !busy) onFile(file);
  }

  const input = (
    <input
      ref={inputRef}
      id="audio-file-input"
      className="visually-hidden"
      type="file"
      accept={acceptAttribute(config.acceptedFormats)}
      onChange={handleInput}
      tabIndex={-1}
    />
  );

  if (selected) {
    const { file, previewUrl, duration } = selected;
    const ext = extensionOf(file.name).toUpperCase();
    return (
      <section className="panel upload-panel ready-panel" aria-labelledby="ready-title">
        {input}
        <div className="file-card">
          <span className="file-icon" aria-hidden="true">
            <FileAudioIcon size={26} />
          </span>
          <div className="file-info">
            <h2 id="ready-title" className="file-name" title={file.name}>
              {file.name}
            </h2>
            <p className="file-meta">
              <span>{formatDuration(duration)}</span>
              <span aria-hidden="true">·</span>
              <span>{formatBytes(file.size)}</span>
              <span aria-hidden="true">·</span>
              <span>{ext}</span>
            </p>
          </div>
          <button type="button" className="text-button" onClick={onClear}>
            Replace file
          </button>
        </div>

        <div className="preview-block">
          <p className="section-label">Original preview</p>
          <AudioPlayer src={previewUrl} label="Original audio" tone="neutral" compact />
        </div>

        <ExportOptions config={config} value={options} onChange={onOptionsChange} />

        <div className="process-row">
          <button type="button" className="button primary process-button" onClick={onProcess}>
            <SparklesIcon size={19} />
            <span>Separate voice &amp; music</span>
            <ArrowRightIcon size={18} />
          </button>
          <p className="process-note">
            Creates <code>&lt;name&gt;-voice.mp3</code> and <code>&lt;name&gt;-bg.mp3</code>, both
            aligned to the original timing.
          </p>
        </div>
      </section>
    );
  }

  const rangeText = `${formatLimitSeconds(config.minDurationSeconds)} – ${formatLimitSeconds(config.maxDurationSeconds)}`;

  return (
    <section className="panel upload-panel" aria-label="Upload audio">
      {input}
      <button
        type="button"
        className={`dropzone ${dragActive ? 'is-dragging' : ''} ${busy ? 'is-busy' : ''}`}
        onClick={openPicker}
        onDragEnter={handleDragOver}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        aria-describedby="upload-limits"
        aria-busy={busy}
        disabled={busy}
      >
        <span className="dropzone-icon" aria-hidden="true">
          {busy ? <span className="spinner spinner-dark" /> : <UploadIcon size={28} />}
        </span>
        <span className="dropzone-title">
          {busy ? 'Reading your audio…' : dragActive ? 'Drop it right here' : 'Drop your audio here'}
        </span>
        <span className="dropzone-sub">
          {busy ? (
            'Checking the file and its length'
          ) : (
            <>
              or <span className="browse-text">browse files</span>
            </>
          )}
        </span>
        <span className="format-row" aria-label="Supported formats">
          {config.acceptedFormats.map((format) => (
            <span className="format-chip" key={format}>
              {format.toUpperCase()}
            </span>
          ))}
        </span>
      </button>

      <p className="upload-limits" id="upload-limits">
        Up to <strong>{config.maxFileSizeMb} MB</strong>
        <span aria-hidden="true"> · </span>
        {rangeText}
      </p>

      {selectionError ? (
        <div className="inline-error" role="alert">
          <AlertIcon size={18} />
          <span>{selectionError}</span>
        </div>
      ) : null}

      <p className="upload-footnote">
        <LockIcon size={15} />
        Runs on this server. Nothing is sent to third-party services.
      </p>
    </section>
  );
}
