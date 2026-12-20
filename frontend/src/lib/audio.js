/**
 * Client-side helpers for the "ready to process" state. The server repeats
 * every check authoritatively; these only give faster, friendlier feedback.
 */

export const SUPPORTED_EXTENSIONS = ['mp3', 'wav', 'm4a'];
export const MAX_AUDIO_BYTES = Number.POSITIVE_INFINITY;

export function extensionOf(filename) {
  const match = /\.([a-zA-Z0-9]+)$/.exec(String(filename || ''));
  return match ? match[1].toLowerCase() : '';
}

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value >= 10 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
}

export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }
  return `${minutes}:${String(secs).padStart(2, '0')}`;
}

export function formatElapsed(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  return formatDuration(seconds);
}

export function formatLimitSeconds(seconds) {
  if (seconds >= 60 && Math.abs(seconds / 60 - Math.round(seconds / 60)) < 1e-6) {
    return `${Math.round(seconds / 60)} minute${Math.round(seconds / 60) === 1 ? '' : 's'}`;
  }
  return `${seconds} second${seconds === 1 ? '' : 's'}`;
}

/** Returns a friendly message for an unacceptable file, or null if it passes. */
export function validateFileBasics(file, config) {
  if (!file) return 'Choose an audio file to get started.';
  if (file.size === 0) return 'That file is empty. Choose an audio file that contains sound.';

  const extension = extensionOf(file.name);
  if (!SUPPORTED_EXTENSIONS.includes(extension)) {
    return 'That file type isn’t supported. Choose an MP3, WAV, or M4A audio file.';
  }

  const maxBytes = config?.maxFileSizeBytes;
  if (Number.isFinite(maxBytes) && file.size > maxBytes) {
    return `That file is too large. The limit is ${config.maxFileSizeMb} MB—try a shorter recording or a smaller file.`;
  }
  return null;
}

/** Checks duration reported by the browser. Returns a message or null. */
export function validateDuration(duration, config) {
  if (!Number.isFinite(duration) || duration <= 0) {
    return 'We couldn’t read the length of that audio file. It may be damaged—try another file.';
  }
  if (duration < config.minDurationSeconds - 0.05) {
    return `That recording is too short. The minimum length is ${formatLimitSeconds(config.minDurationSeconds)}.`;
  }
  if (duration > config.maxDurationSeconds + 0.5) {
    return `That recording is too long. The maximum length is ${formatLimitSeconds(config.maxDurationSeconds)}—trim it and try again.`;
  }
  return null;
}

/**
 * Read metadata duration from a local object URL. Rejects on unreadable audio
 * or timeout so a corrupt file never hangs the UI.
 */
export function readAudioDuration(url, timeoutMs = 12000) {
  return new Promise((resolve, reject) => {
    const audio = new Audio();
    let settled = false;

    const cleanup = () => {
      audio.removeEventListener('loadedmetadata', onLoaded);
      audio.removeEventListener('error', onError);
      clearTimeout(timer);
      audio.src = '';
    };
    const finish = (fn, value) => {
      if (settled) return;
      settled = true;
      cleanup();
      fn(value);
    };
    const onLoaded = () => {
      const value = audio.duration;
      if (Number.isFinite(value) && value > 0) finish(resolve, value);
      else finish(reject, new Error('Audio duration is unavailable'));
    };
    const onError = () => finish(reject, new Error('Audio could not be decoded'));
    const timer = setTimeout(() => finish(reject, new Error('Audio metadata timed out')), timeoutMs);

    audio.preload = 'metadata';
    audio.addEventListener('loadedmetadata', onLoaded);
    audio.addEventListener('error', onError);
    audio.src = url;
  });
}
