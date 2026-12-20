import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AudioPlayer from './AudioPlayer';

function setDuration(audio, duration) {
  Object.defineProperty(audio, 'duration', { configurable: true, value: duration });
  fireEvent.loadedMetadata(audio);
}

describe('AudioPlayer', () => {
  beforeEach(() => {
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function play() {
      this.dispatchEvent(new Event('play'));
      return Promise.resolve();
    });
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function pause() {
      this.dispatchEvent(new Event('pause'));
    });
  });

  it('shows metadata, plays, pauses, seeks, and updates elapsed time', () => {
    const { container } = render(<AudioPlayer src="/voice.mp3" label="Voice Only" tone="voice" />);
    const audio = container.querySelector('audio');
    expect(audio).toHaveAttribute('src', '/voice.mp3');
    expect(audio).toHaveAttribute('preload', 'metadata');

    setDuration(audio, 125);
    const button = screen.getByRole('button', { name: 'Play Voice Only' });
    fireEvent.click(button);

    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Pause Voice Only' })).toBeInTheDocument();

    const seek = screen.getByRole('slider', { name: 'Seek Voice Only' });
    expect(seek).toBeEnabled();
    fireEvent.change(seek, { target: { value: '45' } });
    expect(audio.currentTime).toBe(45);
    expect(container.querySelector('.player-time').textContent.replace(/\s+/g, ' ').trim()).toBe('0:45 / 2:05');

    fireEvent.timeUpdate(audio, { target: { currentTime: 46.2 } });
    expect(container.querySelector('.player-time').textContent.replace(/\s+/g, ' ').trim()).toBe('0:46 / 2:05');

    fireEvent.click(screen.getByRole('button', { name: 'Pause Voice Only' }));
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Play Voice Only' })).toBeInTheDocument();
  });

  it('resets to the end when playback finishes', () => {
    const { container } = render(<AudioPlayer src="/music.mp3" label="Background Music Only" tone="music" />);
    const audio = container.querySelector('audio');
    setDuration(audio, 61);

    fireEvent.play(audio);
    expect(screen.getByRole('button', { name: 'Pause Background Music Only' })).toBeInTheDocument();
    fireEvent.timeUpdate(audio, { target: { currentTime: 61 } });
    fireEvent.ended(audio);

    expect(screen.getByRole('button', { name: 'Play Background Music Only' })).toBeInTheDocument();
    expect(container.querySelector('.player-time').textContent.replace(/\s+/g, ' ').trim()).toBe('1:01 / 1:01');
  });

  it('keeps seek and volume completely independent between instances', async () => {
    const { container } = render(
      <>
        <div data-testid="voice">
          <AudioPlayer src="/voice.mp3" label="Voice Only" tone="voice" />
        </div>
        <div data-testid="music">
          <AudioPlayer src="/music.mp3" label="Background Music Only" tone="music" />
        </div>
      </>,
    );
    const voice = within(screen.getByTestId('voice'));
    const music = within(screen.getByTestId('music'));
    const [voiceAudio, musicAudio] = container.querySelectorAll('audio');

    setDuration(voiceAudio, 100);
    setDuration(musicAudio, 100);
    expect(voiceAudio.volume).toBeCloseTo(0.9);
    expect(musicAudio.volume).toBeCloseTo(0.9);

    fireEvent.change(voice.getByRole('slider', { name: 'Volume for Voice Only' }), {
      target: { value: '40' },
    });
    await waitFor(() => expect(voiceAudio.volume).toBeCloseTo(0.4));
    expect(musicAudio.volume).toBeCloseTo(0.9);
    expect(music.getByRole('slider', { name: 'Volume for Background Music Only' })).toHaveValue('90');

    fireEvent.change(voice.getByRole('slider', { name: 'Seek Voice Only' }), {
      target: { value: '25' },
    });
    expect(voiceAudio.currentTime).toBe(25);
    expect(musicAudio.currentTime).toBe(0);
    expect(music.getByRole('slider', { name: 'Seek Background Music Only' })).toHaveValue('0');

    fireEvent.click(voice.getByRole('button', { name: 'Mute Voice Only' }));
    await waitFor(() => expect(voiceAudio.muted).toBe(true));
    expect(musicAudio.muted).toBe(false);
    expect(voice.getByRole('slider', { name: 'Volume for Voice Only' })).toHaveValue('0');

    fireEvent.click(voice.getByRole('button', { name: 'Unmute Voice Only' }));
    await waitFor(() => expect(voiceAudio.muted).toBe(false));
    expect(voiceAudio.volume).toBeCloseTo(0.4);
    expect(musicAudio.muted).toBe(false);
  });

  it('does not duplicate the word “audio” in the media label', () => {
    const { container } = render(<AudioPlayer src="/preview.wav" label="Original audio" />);
    expect(container.querySelector('audio')).toHaveAccessibleName('Original audio');
  });

  it('shows a friendly alert and disables playback when the source fails', () => {
    const { container } = render(<AudioPlayer src="/expired.mp3" label="Voice Only" tone="voice" />);
    const audio = container.querySelector('audio');
    fireEvent.error(audio);

    expect(screen.getByRole('alert')).toHaveTextContent(/can’t be played right now/i);
    expect(screen.getByRole('button', { name: 'Play Voice Only' })).toBeDisabled();
  });

  it('resets transport state when the source changes', () => {
    const { container, rerender } = render(<AudioPlayer src="/a.mp3" label="Preview" />);
    const audio = container.querySelector('audio');
    setDuration(audio, 30);
    fireEvent.timeUpdate(audio, { target: { currentTime: 12 } });
    fireEvent.play(audio);
    expect(screen.getByRole('button', { name: 'Pause Preview' })).toBeInTheDocument();

    rerender(<AudioPlayer src="/b.mp3" label="Preview" />);
    expect(audio).toHaveAttribute('src', '/b.mp3');
    expect(screen.getByRole('button', { name: 'Play Preview' })).toBeInTheDocument();
    expect(container.querySelector('.player-time').textContent.replace(/\s+/g, ' ').trim()).toBe('0:00 / 0:00');
  });
});
