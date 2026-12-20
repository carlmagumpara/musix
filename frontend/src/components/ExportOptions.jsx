const BITRATE_NOTES = {
  64: 'Voice memos',
  96: 'Low bandwidth',
  128: 'Smaller files',
  160: 'Compact',
  192: 'Recommended balance',
  224: 'High quality',
  256: 'Very high quality',
  320: 'Maximum quality',
};

export default function ExportOptions({ config, value, onChange }) {
  const update = (patch) => onChange({ ...value, ...patch });

  return (
    <div className="export-options">
      <div className="options-heading">
        <h3>Export settings</h3>
        <span className="options-badge">MP3</span>
      </div>

      <div className="options-grid">
        <div className="option-block">
          <label className="field-label" htmlFor="bitrate-select">
            Bitrate
          </label>
          <div className="select-wrap">
            <select
              id="bitrate-select"
              className="select-input"
              value={value.bitrateKbps}
              onChange={(event) => update({ bitrateKbps: Number(event.target.value) })}
              aria-describedby="bitrate-help"
            >
              {config.bitratesKbps.map((rate) => (
                <option key={rate} value={rate}>
                  {rate} kbps{rate === 192 ? ' — Recommended' : BITRATE_NOTES[rate] ? ` — ${BITRATE_NOTES[rate]}` : ''}
                </option>
              ))}
            </select>
            <svg className="select-chevron" viewBox="0 0 20 20" aria-hidden="true">
              <path d="m5 7.5 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <p className="field-help" id="bitrate-help">
            Constant bitrate for both MP3s. Higher uses more space.
          </p>
        </div>

        <div className="option-block option-switch-block">
          <div className="option-switch-text">
            <span className="field-label" id="normalize-label">
              Normalize volume
            </span>
            <p className="field-help" id="normalize-help">
              Optional. Evens out levels with a single safe gain—no compression or clipping.
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={Boolean(value.normalize)}
            aria-labelledby="normalize-label"
            aria-describedby="normalize-help"
            className={`switch ${value.normalize ? 'is-on' : ''}`}
            onClick={() => update({ normalize: !value.normalize })}
          >
            <span className="switch-thumb" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
}
