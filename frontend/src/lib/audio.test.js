import { describe, expect, it } from 'vitest';
import {
  extensionOf,
  formatBytes,
  formatDuration,
  formatLimitSeconds,
  validateDuration,
  validateFileBasics,
} from './audio';

const config = {
  maxFileSizeBytes: 50 * 1024 * 1024,
  maxFileSizeMb: 50,
  minDurationSeconds: 1,
  maxDurationSeconds: 600,
};

describe('format helpers', () => {
  it('formats sizes sensibly', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(1023)).toBe('1023 B');
    expect(formatBytes(1024)).toBe('1.0 KB');
    expect(formatBytes(10 * 1024 * 1024)).toBe('10 MB');
    expect(formatBytes(Number.NaN)).toBe('—');
  });

  it('formats durations with hours only when needed', () => {
    expect(formatDuration(0)).toBe('0:00');
    expect(formatDuration(7.9)).toBe('0:07');
    expect(formatDuration(125)).toBe('2:05');
    expect(formatDuration(3725)).toBe('1:02:05');
    expect(formatDuration(-1)).toBe('0:00');
  });

  it('formats configured limits', () => {
    expect(formatLimitSeconds(1)).toBe('1 second');
    expect(formatLimitSeconds(1.5)).toBe('1.5 seconds');
    expect(formatLimitSeconds(600)).toBe('10 minutes');
  });

  it('extracts lowercase extensions', () => {
    expect(extensionOf('Song.MP3')).toBe('mp3');
    expect(extensionOf('noextension')).toBe('');
    expect(extensionOf('a.b.m4a')).toBe('m4a');
  });
});

describe('client-side file validation', () => {
  it('accepts supported non-empty files within the size limit', () => {
    for (const name of ['a.mp3', 'a.wav', 'a.m4a', 'A.MP3']) {
      const file = new File(['data'], name, { type: 'audio/mpeg' });
      expect(validateFileBasics(file, config)).toBeNull();
    }
  });

  it('rejects missing, empty, unsupported, and oversized files', () => {
    expect(validateFileBasics(null, config)).toMatch(/choose an audio file/i);
    expect(validateFileBasics(new File([], 'empty.mp3'), config)).toMatch(/empty/i);
    expect(validateFileBasics(new File(['x'], 'notes.txt'), config)).toMatch(/isn’t supported/i);
    const big = new File(['x'], 'big.wav');
    Object.defineProperty(big, 'size', { value: config.maxFileSizeBytes + 1 });
    expect(validateFileBasics(big, config)).toMatch(/too large.*50 MB/i);
  });

  it('rejects unreadable, too-short, and too-long durations', () => {
    expect(validateDuration(Number.NaN, config)).toMatch(/couldn’t read/i);
    expect(validateDuration(0.4, config)).toMatch(/too short.*1 second/i);
    expect(validateDuration(601, config)).toMatch(/too long.*10 minutes/i);
    expect(validateDuration(1.01, config)).toBeNull();
    expect(validateDuration(600.2, config)).toBeNull();
  });
});
