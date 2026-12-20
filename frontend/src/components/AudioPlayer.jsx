import { useEffect, useRef, useState } from 'react';
import { formatDuration } from '../lib/audio';
import { MuteIcon, PauseIcon, PlayIcon, VolumeIcon } from './Icons';

/**
 * A self-contained audio player. Every instance owns its own <audio> element,
 * playback state, seek position, and volume, so stem players never interfere.
 */
export default function AudioPlayer({ src, label, tone = 'neutral', compact = false }) {
  const audioRef = useRef(null);
  const lastVolumeRef = useRef(0.9);
  const [playing, setPlaying] = useState(false);
  const [current, setCurrent] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(0.9);
  const [muted, setMuted] = useState(false);
  const [playbackError, setPlaybackError] = useState(false);

  // Reset transport UI whenever the source changes.
  useEffect(() => {
    setPlaying(false);
    setCurrent(0);
    setDuration(0);
    setPlaybackError(false);
    const audio = audioRef.current;
    if (audio && !audio.paused) audio.pause();
  }, [src]);

  // Keep the native element in sync with this instance's volume state.
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.volume = volume;
    audio.muted = muted;
  }, [volume, muted, src]);

  async function togglePlay() {
    const audio = audioRef.current;
    if (!audio || playbackError) return;
    if (!playing) {
      try {
        await audio.play();
      } catch {
        setPlaying(false);
      }
    } else {
      audio.pause();
    }
  }

  function handleMetadata(event) {
    const value = event.currentTarget.duration;
    if (Number.isFinite(value) && value > 0) {
      setDuration(value);
      setPlaybackError(false);
    }
  }

  function handleSeek(event) {
    const value = Number(event.target.value);
    const audio = audioRef.current;
    const next = Number.isFinite(value) ? value : 0;
    if (audio) audio.currentTime = next;
    setCurrent(next);
  }

  function handleVolume(event) {
    const value = Number(event.target.value);
    const next = Number.isFinite(value) ? Math.max(0, Math.min(1, value / 100)) : 0;
    if (next > 0) lastVolumeRef.current = next;
    setVolume(next);
    setMuted(next === 0);
  }

  function toggleMute() {
    if (muted || volume === 0) {
      const restored = volume === 0 ? lastVolumeRef.current || 0.9 : volume;
      setVolume(restored);
      setMuted(false);
    } else {
      setMuted(true);
    }
  }

  const seekPercent = duration > 0 ? Math.max(0, Math.min(100, (current / duration) * 100)) : 0;
  const volumeValue = muted ? 0 : Math.round(volume * 100);
  const classes = ['audio-player', `tone-${tone}`, compact ? 'is-compact' : ''].filter(Boolean).join(' ');

  return (
    <div className={classes}>
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        aria-label={/audio$/i.test(label) ? label : `${label} audio`}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setCurrent(duration);
        }}
        onTimeUpdate={(event) => setCurrent(event.currentTarget.currentTime || 0)}
        onLoadedMetadata={handleMetadata}
        onDurationChange={handleMetadata}
        onError={() => {
          setPlaying(false);
          setPlaybackError(true);
        }}
      />

      <div className="player-row">
        <button
          type="button"
          className="play-toggle"
          aria-label={playing ? `Pause ${label}` : `Play ${label}`}
          onClick={togglePlay}
          disabled={playbackError}
        >
          {playing ? <PauseIcon size={18} /> : <PlayIcon size={20} />}
        </button>

        <div className="player-track">
          <div className="player-heading">
            <span className="player-name">{label}</span>
            <span className="player-time">
              {formatDuration(current)}
              <span className="time-sep"> / </span>
              {formatDuration(duration)}
            </span>
          </div>
          <input
            type="range"
            className="seek-slider"
            min="0"
            max={duration || 0}
            step="0.01"
            value={duration ? Math.min(current, duration) : 0}
            onChange={handleSeek}
            disabled={!duration || playbackError}
            aria-label={`Seek ${label}`}
            aria-valuetext={`${formatDuration(current)} of ${formatDuration(duration)}`}
            style={{ '--fill': `${seekPercent}%` }}
          />
        </div>

        <div className="volume-control">
          <button
            type="button"
            className="volume-toggle"
            aria-label={muted ? `Unmute ${label}` : `Mute ${label}`}
            aria-pressed={muted}
            onClick={toggleMute}
          >
            {muted ? <MuteIcon size={19} /> : <VolumeIcon size={19} />}
          </button>
          <input
            type="range"
            className="volume-slider"
            min="0"
            max="100"
            step="1"
            value={volumeValue}
            onChange={handleVolume}
            aria-label={`Volume for ${label}`}
            aria-valuetext={`${volumeValue} percent`}
            style={{ '--fill': `${volumeValue}%` }}
          />
        </div>
      </div>

      {playbackError ? (
        <p className="player-error" role="alert">
          This audio can’t be played right now. It may have expired—try downloading it or processing the file again.
        </p>
      ) : null}
    </div>
  );
}
