import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ApiError } from './api';
import { readAudioDuration } from './lib/audio';

vi.mock('./lib/audio', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, readAudioDuration: vi.fn() };
});

const BASE_CONFIG = {
  acceptedFormats: ['mp3', 'wav', 'm4a'],
  maxFileSizeBytes: 50 * 1024 * 1024,
  maxFileSizeMb: 50,
  minDurationSeconds: 1,
  maxDurationSeconds: 600,
  bitratesKbps: [128, 192, 256, 320],
  defaultBitrateKbps: 192,
  normalizeDefault: false,
  retentionMinutes: 60,
  maxQueueSize: 8,
};

function makeQueuedJob(overrides = {}) {
  return {
    id: 'job123',
    status: 'queued',
    stage: 'queued',
    progress: 0,
    filename: 'demo.mp3',
    durationSeconds: 12.5,
    sampleRate: 44100,
    bitrateKbps: 192,
    normalize: false,
    createdAt: new Date().toISOString(),
    completedAt: null,
    expiresAt: null,
    error: null,
    outputs: [],
    ...overrides,
  };
}

function makeCompletedJob(overrides = {}) {
  const now = Date.now();
  return makeQueuedJob({
    status: 'completed',
    stage: 'done',
    progress: 100,
    completedAt: new Date(now).toISOString(),
    expiresAt: new Date(now + 60 * 60 * 1000).toISOString(),
    outputs: [
      {
        kind: 'voice',
        filename: 'voice_only.mp3',
        url: '/api/jobs/job123/download/voice',
        durationSeconds: 12.5,
      },
      {
        kind: 'music',
        filename: 'background_music_only.mp3',
        url: '/api/jobs/job123/download/music',
        durationSeconds: 12.5,
      },
    ],
    ...overrides,
  });
}

function makeApi(config = BASE_CONFIG, overrides = {}) {
  return {
    fetchConfig: vi.fn().mockResolvedValue(config),
    uploadJob: vi.fn(),
    fetchJob: vi.fn(),
    ...overrides,
  };
}

function makeFile(name = 'demo.mp3', bytes = 2048) {
  return new File([new Uint8Array(bytes)], name, { type: 'audio/mpeg' });
}

function chooseFile(container, file) {
  const input = container.querySelector('#audio-file-input');
  expect(input).not.toBeNull();
  fireEvent.change(input, { target: { files: [file] } });
}

async function renderReady(apiOverrides = {}, configOverrides = {}, file = makeFile()) {
  const config = { ...BASE_CONFIG, ...configOverrides };
  const api = makeApi(config, apiOverrides);
  const view = render(<App api={api} pollIntervalMs={5} />);
  const dropzone = await screen.findByRole('button', { name: /drop your audio here/i });
  chooseFile(view.container, file);
  await screen.findByRole('heading', { name: file.name });
  return { ...view, api, config, dropzone };
}

describe('App', () => {
  beforeEach(() => {
    let urlCount = 0;
    vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:preview-${++urlCount}`);
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    vi.mocked(readAudioDuration).mockReset();
    vi.mocked(readAudioDuration).mockResolvedValue(12.5);
  });

  it('shows the empty upload state with limits and supported formats from the server', async () => {
    const api = makeApi();
    const { container } = render(<App api={api} pollIntervalMs={5} />);

    const dropzone = await screen.findByRole('button', { name: /drop your audio here/i });
    expect(screen.getByRole('heading', { level: 1, name: /split the voice from the music/i })).toBeInTheDocument();
    expect(api.fetchConfig).toHaveBeenCalledTimes(1);
    expect(within(dropzone).getByText('MP3')).toBeInTheDocument();
    expect(within(dropzone).getByText('WAV')).toBeInTheDocument();
    expect(within(dropzone).getByText('M4A')).toBeInTheDocument();
    const limits = container.querySelector('#upload-limits');
    expect(limits).toHaveTextContent('Up to 50 MB');
    expect(limits).toHaveTextContent('1 second – 10 minutes');
    expect(screen.getByText(/processed on this server and never sent to third-party services/i)).toBeInTheDocument();
    expect(container.querySelector('#audio-file-input')).toHaveAttribute('accept', expect.stringContaining('.mp3'));
    expect(container.querySelector('#audio-file-input')).toHaveAttribute('accept', expect.stringContaining('.m4a'));
  });

  it('shows file details, preview, and export options once a valid file is selected', async () => {
    const { container } = await renderReady();

    expect(container.querySelector('.file-meta')).toHaveTextContent('0:12');
    expect(container.querySelector('.file-meta')).toHaveTextContent('2.0 KB');
    expect(container.querySelector('.file-meta')).toHaveTextContent('MP3');
    const preview = container.querySelector('audio');
    expect(preview).toHaveAttribute('src', 'blob:preview-1');
    expect(readAudioDuration).toHaveBeenCalledWith('blob:preview-1');

    const bitrate = screen.getByLabelText('Bitrate');
    expect(bitrate).toHaveValue('192');
    expect(within(bitrate).getByText(/192 kbps — Recommended/)).toBeInTheDocument();
    const toggle = screen.getByRole('switch', { name: 'Normalize volume' });
    expect(toggle).toHaveAttribute('aria-checked', 'false');

    fireEvent.change(bitrate, { target: { value: '320' } });
    expect(bitrate).toHaveValue('320');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-checked', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Replace file' }));
    expect(await screen.findByRole('button', { name: /drop your audio here/i })).toBeInTheDocument();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview-1');
  });

  it('rejects unsupported, empty, oversized, unreadable, and wrongly-sized files before upload', async () => {
    const api = makeApi();
    const { container } = render(<App api={api} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });

    chooseFile(container, makeFile('notes.txt', 10));
    expect(await screen.findByRole('alert')).toHaveTextContent(/isn’t supported/i);
    expect(readAudioDuration).not.toHaveBeenCalled();

    chooseFile(container, makeFile('empty.mp3', 0));
    expect(await screen.findByRole('alert')).toHaveTextContent(/empty/i);

    const oversized = makeFile('huge.wav', 10);
    Object.defineProperty(oversized, 'size', { value: BASE_CONFIG.maxFileSizeBytes + 1 });
    chooseFile(container, oversized);
    expect(await screen.findByRole('alert')).toHaveTextContent(/too large.*50 MB/i);

    vi.mocked(readAudioDuration).mockResolvedValueOnce(0.2);
    chooseFile(container, makeFile('short.mp3', 2000));
    expect(await screen.findByRole('alert')).toHaveTextContent(/too short.*1 second/i);
    expect(URL.revokeObjectURL).toHaveBeenCalled();

    vi.mocked(readAudioDuration).mockRejectedValueOnce(new Error('decode failed'));
    chooseFile(container, makeFile('broken.m4a', 2000));
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn’t read that audio file/i);
    expect(api.uploadJob).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /drop your audio here/i })).toBeInTheDocument();
  });

  it('runs upload → queued → processing → completed and renders exactly two independent results', async () => {
    let resolveUpload;
    const pollResolvers = [];
    const api = makeApi(BASE_CONFIG, {
      uploadJob: vi.fn(
        () =>
          new Promise((resolve) => {
            resolveUpload = resolve;
          }),
      ),
      fetchJob: vi.fn(
        () =>
          new Promise((resolve) => {
            pollResolvers.push(resolve);
          }),
      ),
    });
    const { container } = render(<App api={api} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    const file = makeFile('demo.mp3', 2048);
    chooseFile(container, file);
    await screen.findByRole('heading', { name: 'demo.mp3' });

    fireEvent.change(screen.getByLabelText('Bitrate'), { target: { value: '256' } });
    fireEvent.click(screen.getByRole('switch', { name: 'Normalize volume' }));
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(await screen.findByRole('heading', { name: 'Uploading your audio' })).toBeInTheDocument();
    expect(api.uploadJob).toHaveBeenCalledTimes(1);
    expect(api.uploadJob.mock.calls[0][0]).toBe(file);
    expect(api.uploadJob.mock.calls[0][1]).toEqual({ bitrateKbps: 256, normalize: true });
    const progressbar = screen.getByRole('progressbar');
    expect(progressbar).toHaveAttribute('aria-valuenow', '0');

    const onProgress = api.uploadJob.mock.calls[0][2];
    act(() => onProgress(45));
    expect(await screen.findByText('45%')).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '45');

    const queued = makeQueuedJob({ bitrateKbps: 256, normalize: true });
    await act(async () => {
      resolveUpload(queued);
      await Promise.resolve();
    });

    expect(await screen.findByRole('heading', { name: 'Waiting for the separator' })).toBeInTheDocument();
    await waitFor(() => expect(pollResolvers).toHaveLength(1));
    expect(api.fetchJob).toHaveBeenCalledWith('job123');

    const processing = makeQueuedJob({
      status: 'processing',
      stage: 'separating',
      progress: 55,
      bitrateKbps: 256,
      normalize: true,
    });
    await act(async () => {
      pollResolvers.shift()(processing);
      await Promise.resolve();
    });

    expect(await screen.findByRole('heading', { name: 'Separating your audio' })).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '55');
    expect(screen.getByText('55%')).toBeInTheDocument();
    expect(screen.getByText(/AI is separating voice from background music/i)).toBeInTheDocument();
    const steps = screen.getAllByRole('listitem');
    expect(steps).toHaveLength(3);
    expect(steps[0]).toHaveClass('is-done');
    expect(steps[1]).toHaveClass('is-active');
    expect(steps[2]).not.toHaveClass('is-active');

    await waitFor(() => expect(pollResolvers).toHaveLength(1));
    const completed = makeCompletedJob({ bitrateKbps: 256, normalize: true });
    await act(async () => {
      pollResolvers.shift()(completed);
      await Promise.resolve();
    });

    expect(await screen.findByRole('heading', { name: 'Your two tracks are ready' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 3, name: 'Voice Only' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 3, name: 'Background Music Only' })).toBeInTheDocument();
    expect(screen.getByText('Separation complete')).toBeInTheDocument();

    const audios = container.querySelectorAll('audio');
    expect(audios).toHaveLength(2);
    expect(audios[0]).toHaveAttribute('src', '/api/jobs/job123/download/voice');
    expect(audios[1]).toHaveAttribute('src', '/api/jobs/job123/download/music');
    expect(screen.getByRole('button', { name: 'Play Voice Only' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Play Background Music Only' })).toBeInTheDocument();

    const downloads = screen.getAllByRole('link', { name: /^Download / });
    expect(downloads).toHaveLength(2);
    expect(downloads[0]).toHaveAttribute('href', '/api/jobs/job123/download/voice?download=true');
    expect(downloads[0]).toHaveAttribute('download', 'voice_only.mp3');
    expect(downloads[0]).toHaveTextContent('voice_only.mp3');
    expect(downloads[0]).toHaveTextContent('256 kbps');
    expect(downloads[1]).toHaveAttribute('href', '/api/jobs/job123/download/music?download=true');
    expect(downloads[1]).toHaveAttribute('download', 'background_music_only.mp3');
    expect(downloads[1]).toHaveTextContent('background_music_only.mp3');
    expect(screen.getByText(/Available for about 60 more minutes/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Separate another file' }));
    expect(await screen.findByRole('button', { name: /drop your audio here/i })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Your two tracks are ready' })).not.toBeInTheDocument();
  });

  it('shows a retryable upload error and retries the same file with the same options', async () => {
    const uploadJob = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          code: 'QUEUE_FULL',
          message: 'The separator is busy with other files right now. Please try again in a moment.',
          retryable: true,
          status: 503,
        }),
      )
      .mockResolvedValueOnce(makeQueuedJob());
    const fetchJob = vi.fn().mockResolvedValue(makeCompletedJob());
    const { container } = render(<App api={makeApi(BASE_CONFIG, { uploadJob, fetchJob })} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    const file = makeFile('voice-note.wav');
    chooseFile(container, file);
    await screen.findByRole('heading', { name: 'voice-note.wav' });
    fireEvent.change(screen.getByLabelText('Bitrate'), { target: { value: '128' } });
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(await screen.findByRole('heading', { name: 'The separator is busy right now' })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/busy with other files/i);
    expect(screen.getByText('QUEUE_FULL')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /choose another file/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByRole('heading', { name: 'Your two tracks are ready' })).toBeInTheDocument();
    expect(uploadJob).toHaveBeenCalledTimes(2);
    expect(uploadJob.mock.calls[1][0]).toBe(file);
    expect(uploadJob.mock.calls[1][1]).toEqual({ bitrateKbps: 128, normalize: false });
    expect(fetchJob).toHaveBeenCalledTimes(1);
  });

  it('surfaces a failed processing job with its reference code and can retry', async () => {
    const uploadJob = vi.fn().mockResolvedValue(makeQueuedJob());
    const fetchJob = vi
      .fn()
      .mockResolvedValueOnce({
        ...makeQueuedJob(),
        status: 'failed',
        stage: 'failed',
        progress: null,
        error: {
          code: 'PROCESSING_TIMEOUT',
          message: 'Processing took too long and was stopped. Try a shorter file or try again.',
          retryable: true,
        },
      })
      .mockResolvedValueOnce(makeCompletedJob());
    const { container } = render(<App api={makeApi(BASE_CONFIG, { uploadJob, fetchJob })} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    chooseFile(container, makeFile('long-song.mp3'));
    await screen.findByRole('heading', { name: 'long-song.mp3' });
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(await screen.findByRole('heading', { name: 'Processing took too long' })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/Processing took too long and was stopped/i);
    expect(screen.getByText('PROCESSING_TIMEOUT')).toBeInTheDocument();
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByRole('heading', { name: 'Your two tracks are ready' })).toBeInTheDocument();
    expect(uploadJob).toHaveBeenCalledTimes(2);
  });

  it('hides retry for non-retryable failures and lets the user choose another file', async () => {
    const uploadJob = vi.fn().mockRejectedValue(
      new ApiError({
        code: 'UNSUPPORTED_FORMAT',
        message: 'That file isn’t a supported MP3, WAV, or M4A audio file.',
        retryable: false,
        status: 415,
      }),
    );
    const { container } = render(<App api={makeApi(BASE_CONFIG, { uploadJob })} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    chooseFile(container, makeFile('track.mp3'));
    await screen.findByRole('heading', { name: 'track.mp3' });
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(await screen.findByRole('heading', { name: 'That file isn’t supported' })).toBeInTheDocument();
    expect(screen.getByText('UNSUPPORTED_FORMAT')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /try again/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Trying the same file again won’t help/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /choose another file/i }));
    expect(await screen.findByRole('button', { name: /drop your audio here/i })).toBeInTheDocument();
  });

  it('shows a connection warning, then a reconnect action that resumes polling the same job', async () => {
    const networkError = new ApiError({
      code: 'NETWORK_ERROR',
      message: 'We couldn’t reach the server. Check your connection and try again.',
      retryable: true,
    });
    const uploadJob = vi.fn().mockResolvedValue(makeQueuedJob());
    const fetchJob = vi
      .fn()
      .mockRejectedValueOnce(networkError)
      .mockRejectedValueOnce(networkError)
      .mockRejectedValueOnce(networkError)
      .mockRejectedValueOnce(networkError)
      .mockRejectedValueOnce(networkError)
      .mockResolvedValue(makeCompletedJob());
    const { container } = render(<App api={makeApi(BASE_CONFIG, { uploadJob, fetchJob })} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    chooseFile(container, makeFile('demo.mp3'));
    await screen.findByRole('heading', { name: 'demo.mp3' });
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(
      await screen.findByRole('heading', { name: 'We lost contact with the server' }, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText('Connection interrupted')).toBeInTheDocument();
    expect(screen.getByText('NETWORK_ERROR')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/lost contact with the server while checking your job/i);
    expect(fetchJob).toHaveBeenCalledTimes(5);
    expect(uploadJob).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /reconnect/i }));
    expect(await screen.findByRole('heading', { name: 'Your two tracks are ready' })).toBeInTheDocument();
    expect(fetchJob).toHaveBeenCalledTimes(6);
    expect(uploadJob).toHaveBeenCalledTimes(1);
  });

  it('shows a load error for configuration and reloads it', async () => {
    const fetchConfig = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError({
          code: 'NETWORK_ERROR',
          message: 'We couldn’t reach the server. Check your connection and try again.',
          retryable: true,
        }),
      )
      .mockResolvedValueOnce(BASE_CONFIG);
    render(<App api={makeApi(BASE_CONFIG, { fetchConfig })} pollIntervalMs={5} />);

    expect(await screen.findByRole('heading', { name: 'We couldn’t load the app' })).toBeInTheDocument();
    expect(screen.getByText('Connection problem')).toBeInTheDocument();
    expect(screen.getByText('NETWORK_ERROR')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /choose another file/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /reload/i }));
    expect(await screen.findByRole('button', { name: /drop your audio here/i })).toBeInTheDocument();
    expect(fetchConfig).toHaveBeenCalledTimes(2);
  });

  it('rejects a completed response that does not contain exactly two valid outputs', async () => {
    const uploadJob = vi.fn().mockResolvedValue(makeQueuedJob());
    const fetchJob = vi.fn().mockResolvedValue(
      makeCompletedJob({
        outputs: [
          {
            kind: 'voice',
            filename: 'voice_only.mp3',
            url: '/api/jobs/job123/download/voice',
            durationSeconds: 12.5,
          },
        ],
      }),
    );
    const { container } = render(<App api={makeApi(BASE_CONFIG, { uploadJob, fetchJob })} pollIntervalMs={5} />);
    await screen.findByRole('button', { name: /drop your audio here/i });
    chooseFile(container, makeFile('demo.mp3'));
    await screen.findByRole('heading', { name: 'demo.mp3' });
    fireEvent.click(screen.getByRole('button', { name: /separate voice & music/i }));

    expect(
      await screen.findByRole('heading', { name: 'The finished files didn’t pass our checks' }),
    ).toBeInTheDocument();
    expect(screen.getByText('OUTPUT_VALIDATION_FAILED')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /^Download / })).not.toBeInTheDocument();
  });
});
