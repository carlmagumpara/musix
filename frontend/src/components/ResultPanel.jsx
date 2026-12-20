import { downloadUrl } from '../api';
import { formatDuration } from '../lib/audio';
import AudioPlayer from './AudioPlayer';
import {
  CheckIcon,
  ClockIcon,
  DownloadIcon,
  HeadphonesIcon,
  MicIcon,
  MusicIcon,
} from './Icons';

const STEM_COPY = {
  voice: {
    kicker: 'Track 01',
    title: 'Voice Only',
    description: 'Speech and vocals with the background music removed.',
    Icon: MicIcon,
  },
  music: {
    kicker: 'Track 02',
    title: 'Background Music Only',
    description: 'Instrumental and backing music with the voice removed.',
    Icon: MusicIcon,
  },
};

function remainingMinutes(expiresAt) {
  const end = Date.parse(expiresAt || '');
  if (!Number.isFinite(end)) return null;
  return Math.max(0, Math.ceil((end - Date.now()) / 60000));
}

function StemCard({ job, output }) {
  const copy = STEM_COPY[output.kind];
  if (!copy) return null;
  const { Icon } = copy;
  const href = downloadUrl(job.id, output.kind, true);

  return (
    <article className={`stem-card tone-${output.kind}`} aria-labelledby={`stem-${output.kind}-title`}>
      <div className="stem-top">
        <span className="stem-icon" aria-hidden="true">
          <Icon size={21} />
        </span>
        <div className="stem-heading">
          <p className="stem-kicker">{copy.kicker}</p>
          <h3 id={`stem-${output.kind}-title`}>{copy.title}</h3>
        </div>
        <span className="stem-duration" aria-label={`Duration ${formatDuration(output.durationSeconds)}`}>
          {formatDuration(output.durationSeconds)}
        </span>
      </div>

      <AudioPlayer src={output.url} label={copy.title} tone={output.kind} />

      <p className="stem-description">{copy.description}</p>

      <a
        className="download-button"
        href={href}
        download={output.filename}
        aria-label={`Download ${copy.title} as ${output.filename}`}
      >
        <span className="download-icon" aria-hidden="true">
          <DownloadIcon size={19} />
        </span>
        <span className="download-copy">
          <span className="download-action">Download MP3</span>
          <span className="download-filename">{output.filename}</span>
        </span>
        <span className="download-meta">{job.bitrateKbps} kbps</span>
      </a>
    </article>
  );
}

export default function ResultPanel({ job, retentionMinutes, onStartOver }) {
  const voice = job.outputs.find((output) => output.kind === 'voice');
  const music = job.outputs.find((output) => output.kind === 'music');

  if (!voice || !music || job.outputs.length !== 2) {
    return (
      <section className="panel error-panel" role="alert">
        <h2>The finished files were incomplete</h2>
        <p>Please start again to create a fresh pair of MP3 files.</p>
        <button type="button" className="button primary" onClick={onStartOver}>
          Choose another file
        </button>
      </section>
    );
  }

  const minutesLeft = remainingMinutes(job.expiresAt);
  let retentionCopy = `Files are deleted automatically ${retentionMinutes} minutes after processing.`;
  if (minutesLeft !== null) {
    retentionCopy =
      minutesLeft > 0
        ? `Available for about ${minutesLeft} more minute${minutesLeft === 1 ? '' : 's'}. Files are deleted automatically.`
        : 'These files are about to expire and will be deleted automatically.';
  }

  return (
    <section className="results" aria-labelledby="results-title">
      <div className="panel success-banner">
        <span className="success-icon" aria-hidden="true">
          <CheckIcon size={22} />
        </span>
        <div>
          <p className="eyebrow">Separation complete</p>
          <h2 id="results-title">Your two tracks are ready</h2>
          <p className="success-copy">
            <span className="success-filename">{job.filename}</span> is now split into voice and
            background music. Both MP3s keep the original timing.
          </p>
        </div>
      </div>

      <div className="stem-grid">
        <StemCard job={job} output={voice} />
        <StemCard job={job} output={music} />
      </div>

      <div className="results-footer">
        <p className="retention-note">
          <ClockIcon size={17} />
          <span>{retentionCopy}</span>
        </p>
        <button type="button" className="button secondary" onClick={onStartOver}>
          Separate another file
        </button>
      </div>

      <p className="quality-note">
        <HeadphonesIcon size={18} />
        <span>
          AI separation isn’t perfect: you may hear faint traces of the other source, especially
          with speech over loud music. Headphones make the details easier to hear.
        </span>
      </p>
    </section>
  );
}
