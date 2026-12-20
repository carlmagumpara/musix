const svgProps = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': 'true',
  focusable: 'false',
};

function Svg({ size = 20, children, ...props }) {
  return (
    <svg {...svgProps} width={size} height={size} {...props}>
      {children}
    </svg>
  );
}

export function UploadIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M12 16V4" />
      <path d="m7 9 5-5 5 5" />
      <path d="M4 16.5v2.25A2.25 2.25 0 0 0 6.25 21h11.5A2.25 2.25 0 0 0 20 18.75V16.5" />
    </Svg>
  );
}

export function FileAudioIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M14 2.75H6.5a2 2 0 0 0-2 2v14.5a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V8.25L14 2.75Z" />
      <path d="M14 2.75v5.5h5.5" />
      <path d="M10 16.5v-4l5-1v4" />
      <circle cx="8.75" cy="16.5" r="1.25" />
      <circle cx="13.75" cy="15.5" r="1.25" />
    </Svg>
  );
}

export function MicIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <rect x="9" y="2.5" width="6" height="11" rx="3" />
      <path d="M5.5 10.5a6.5 6.5 0 0 0 13 0" />
      <path d="M12 17v4" />
      <path d="M8.5 21h7" />
    </Svg>
  );
}

export function MusicIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M9 17.5V5.5l11-2v12" />
      <circle cx="6.5" cy="17.5" r="2.5" />
      <circle cx="17.5" cy="15.5" r="2.5" />
      <path d="M9 9.5l11-2" />
    </Svg>
  );
}

export function PlayIcon({ size = 20 } = {}) {
  return (
    <Svg size={size} fill="currentColor" stroke="none">
      <path d="M8.2 5.4c0-.9 1-1.5 1.8-1L18.7 11c.8.5.8 1.6 0 2.1l-8.7 5.5c-.8.5-1.8-.1-1.8-1V5.4Z" />
    </Svg>
  );
}

export function PauseIcon({ size = 20 } = {}) {
  return (
    <Svg size={size} fill="currentColor" stroke="none">
      <rect x="6" y="5" width="4.2" height="14" rx="1.2" />
      <rect x="13.8" y="5" width="4.2" height="14" rx="1.2" />
    </Svg>
  );
}

export function VolumeIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M11 5.5 6.5 9H3.5v6h3L11 18.5v-13Z" />
      <path d="M15 9a4.2 4.2 0 0 1 0 6" />
      <path d="M17.8 6.5a8 8 0 0 1 0 11" />
    </Svg>
  );
}

export function MuteIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M11 5.5 6.5 9H3.5v6h3L11 18.5v-13Z" />
      <path d="m15.5 9.5 5 5" />
      <path d="m20.5 9.5-5 5" />
    </Svg>
  );
}

export function DownloadIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M12 3.5v11.5" />
      <path d="m7.5 10.5 4.5 4.5 4.5-4.5" />
      <path d="M4.5 20h15" />
    </Svg>
  );
}

export function AlertIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M10.3 4.2 2.9 17a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9v4.5" />
      <path d="M12 16.8h.01" />
    </Svg>
  );
}

export function CheckIcon({ size = 20 } = {}) {
  return (
    <Svg size={size} strokeWidth={2.2}>
      <path d="m5 12.5 4.5 4.5L19 6.5" />
    </Svg>
  );
}

export function ShieldIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M12 2.75 4.5 5.8v5.8c0 4.4 3.1 7.9 7.5 9.2 4.4-1.3 7.5-4.8 7.5-9.2V5.8L12 2.75Z" />
      <path d="m8.8 11.8 2.2 2.2 4.3-4.4" />
    </Svg>
  );
}

export function ClockIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.2V12l3.2 2" />
    </Svg>
  );
}

export function SparklesIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M11 3.5 12.7 8.3 17.5 10l-4.8 1.7L11 16.5l-1.7-4.8L4.5 10l4.8-1.7L11 3.5Z" />
      <path d="m18.5 14 .8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" />
    </Svg>
  );
}

export function ArrowRightIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M4.5 12h15" />
      <path d="m13.5 6 6 6-6 6" />
    </Svg>
  );
}

export function LockIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <rect x="4.75" y="10.5" width="14.5" height="10" rx="2.25" />
      <path d="M8 10.5V7.25a4 4 0 0 1 8 0v3.25" />
      <path d="M12 14.5v2.5" />
    </Svg>
  );
}

export function HeadphonesIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="M4 14.5v-2.25a8 8 0 0 1 16 0v2.25" />
      <rect x="3" y="13.5" width="4.5" height="7" rx="2" />
      <rect x="16.5" y="13.5" width="4.5" height="7" rx="2" />
    </Svg>
  );
}

export function CloseIcon({ size = 20 } = {}) {
  return (
    <Svg size={size}>
      <path d="m6 6 12 12" />
      <path d="m18 6-12 12" />
    </Svg>
  );
}
