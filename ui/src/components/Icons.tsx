import type { JSX } from "preact";

interface IconProps {
  size?: number;
  strokeWidth?: number;
  class?: string;
}

function Svg({
  size = 15,
  strokeWidth = 1.5,
  class: cls,
  children,
}: IconProps & { children: JSX.Element | JSX.Element[] }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      class={cls}
      aria-hidden="true"
      style={{ flexShrink: 0, display: "inline-block", verticalAlign: "middle" }}
    >
      {children}
    </svg>
  );
}

/** Crisp architectural AVT viewfinder monogram (monochrome + subtle cinema corner) */
export function AvtMark({ size = 20 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      style={{ flexShrink: 0, display: "block" }}
    >
      <rect
        x="1.5"
        y="1.5"
        width="21"
        height="21"
        rx="5"
        fill="var(--bg-surface)"
        stroke="var(--border-hover)"
        strokeWidth="1.2"
      />
      <path
        d="M6.5 9V6.5H9M15 6.5H17.5V9M17.5 15V17.5H15M9 17.5H6.5V15"
        stroke="var(--text-secondary)"
        strokeWidth="1.35"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M10.2 8.8L15.4 12L10.2 15.2V8.8Z" fill="var(--accent)" />
    </svg>
  );
}

export function IconPlay(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4.5 3.2L12.8 8L4.5 12.8V3.2Z" fill="currentColor" stroke="none" />
    </Svg>
  );
}

export function IconPause(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="4" y="3.2" width="2.7" height="9.6" rx="0.7" fill="currentColor" stroke="none" />
      <rect x="9.3" y="3.2" width="2.7" height="9.6" rx="0.7" fill="currentColor" stroke="none" />
    </Svg>
  );
}

export function IconStop(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="4" y="4" width="8" height="8" rx="1.2" fill="currentColor" stroke="none" />
    </Svg>
  );
}

export function IconVolume(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 6.3H5L8.5 3.5V12.5L5 9.7H2.5V6.3Z" />
      <path d="M11 5.8C11.9 6.6 12.4 7.3 12.4 8C12.4 8.7 11.9 9.4 11 10.2" />
    </Svg>
  );
}

export function IconVolumeMute(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 6.3H5L8.5 3.5V12.5L5 9.7H2.5V6.3Z" />
      <path d="M11 6L14 10M14 6L11 10" />
    </Svg>
  );
}

export function IconSubtitles(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="2" y="3.5" width="12" height="9" rx="1.6" />
      <path d="M4.8 9.2H8.2M10 9.2H11.2M4.8 6.8H6.5M8.2 6.8H11.2" />
    </Svg>
  );
}

export function IconPlaylist(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 4.5H10.5M2.5 8H8.5M2.5 11.5H7.5" />
      <path d="M10.5 7.5L14 9.75L10.5 12V7.5Z" />
    </Svg>
  );
}

export function IconSafeZone(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 5.5V3.5C2.5 2.95 2.95 2.5 3.5 2.5H5.5" />
      <path d="M10.5 2.5H12.5C13.05 2.5 13.5 2.95 13.5 3.5V5.5" />
      <path d="M13.5 10.5V12.5C13.5 13.05 13.05 13.5 12.5 13.5H10.5" />
      <path d="M5.5 13.5H3.5C2.95 13.5 2.5 13.05 2.5 12.5V10.5" />
      <rect x="5.2" y="5.2" width="5.6" height="5.6" rx="0.6" strokeDasharray="1.8 1.4" />
    </Svg>
  );
}

export function IconCamera(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 5.5C2.5 4.95 2.95 4.5 3.5 4.5H5.2L6.2 3H9.8L10.8 4.5H12.5C13.05 4.5 13.5 4.95 13.5 5.5V11.5C13.5 12.05 13.05 12.5 12.5 12.5H3.5C2.95 12.5 2.5 12.05 2.5 11.5V5.5Z" />
      <circle cx="8" cy="8.5" r="2.1" />
    </Svg>
  );
}

export function IconUpgrade(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 12.5V3.5M8 3.5L4.5 7M8 3.5L11.5 7" />
      <path d="M3.5 13.5H12.5" />
    </Svg>
  );
}

export function IconDownload(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 2.5V10.5M8 10.5L5 7.5M8 10.5L11 7.5" />
      <path d="M3 13H13" />
    </Svg>
  );
}

export function IconExport(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 10V2.5M8 2.5L5.2 5.3M8 2.5L10.8 5.3" />
      <path d="M3 8.5V12C3 12.6 3.4 13 4 13H12C12.6 13 13 12.6 13 12V8.5" />
    </Svg>
  );
}

export function IconActivity(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M1.8 8.2H4.3L6 3.5L9.2 12.5L11.2 7.2L12.2 8.2H14.2" />
    </Svg>
  );
}

export function IconLedger(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="3" y="2.2" width="10" height="11.6" rx="1.5" />
      <path d="M5.5 5.5H10.5M5.5 8.2H10.5M5.5 10.9H8.3" />
    </Svg>
  );
}

export function IconFilm(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="2" y="3" width="12" height="10" rx="1.5" />
      <path d="M5 3V13M11 3V13M2 6.2H5M2 9.8H5M11 6.2H14M11 9.8H14" />
    </Svg>
  );
}

export function IconSun(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="2.6" />
      <path d="M8 1.8V3.1M8 12.9V14.2M1.8 8H3.1M12.9 8H14.2M3.6 3.6L4.5 4.5M11.5 11.5L12.4 12.4M12.4 3.6L11.5 4.5M4.5 11.5L3.6 12.4" />
    </Svg>
  );
}

export function IconMoon(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M12.8 9.6A5.2 5.2 0 0 1 6.4 3.2A5.4 5.4 0 1 0 12.8 9.6Z" />
    </Svg>
  );
}

export function IconScissors(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="4.5" cy="4.8" r="1.7" />
      <circle cx="4.5" cy="11.2" r="1.7" />
      <path d="M6 5.8L13 11M6 10.2L13 5" />
    </Svg>
  );
}

export function IconStar({ filled = false, ...props }: IconProps & { filled?: boolean }) {
  return (
    <Svg {...props}>
      <path
        d="M8 2.2L9.75 5.75L13.65 6.32L10.82 9.07L11.5 12.95L8 11.12L4.5 12.95L5.18 9.07L2.35 6.32L6.25 5.75L8 2.2Z"
        fill={filled ? "currentColor" : "none"}
      />
    </Svg>
  );
}

export function IconLink(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M6.8 9.2L9.2 6.8" />
      <path d="M8.8 10.6L7.4 12C6.4 13 4.8 13 3.8 12C2.8 11 2.8 9.4 3.8 8.4L5.2 7" />
      <path d="M7.2 5.4L8.6 4C9.6 3 11.2 3 12.2 4C13.2 5 13.2 6.6 12.2 7.6L10.8 9" />
    </Svg>
  );
}

export function IconRefresh(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M13 4.2V7.2H10" />
      <path d="M12.6 7.2A5 5 0 1 0 12.2 10.5" />
    </Svg>
  );
}

export function IconRotateCcw(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3 4.2V7.2H6" />
      <path d="M3.4 7.2A5 5 0 1 1 3.8 10.5" />
    </Svg>
  );
}

export function IconLock(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="3.2" y="7.2" width="9.6" height="6.3" rx="1.4" />
      <path d="M5.4 7.2V5.1A2.6 2.6 0 0 1 10.6 5.1V7.2" />
    </Svg>
  );
}

export function IconShield(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 2.2L13 4.1V7.8C13 10.8 10.9 12.9 8 13.8C5.1 12.9 3 10.8 3 7.8V4.1L8 2.2Z" />
    </Svg>
  );
}

export function IconClose(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M4 4L12 12M12 4L4 12" />
    </Svg>
  );
}

export function IconCheck(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3.2 8.3L6.4 11.5L12.8 4.8" />
    </Svg>
  );
}

export function IconPlus(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 3.2V12.8M3.2 8H12.8" />
    </Svg>
  );
}

export function IconChevronLeft(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M10 3.5L5.5 8L10 12.5" />
    </Svg>
  );
}

export function IconChevronRight(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M6 3.5L10.5 8L6 12.5" />
    </Svg>
  );
}

export function IconChevronDown(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3.5 6L8 10.5L12.5 6" />
    </Svg>
  );
}

export function IconChevronUp(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3.5 10L8 5.5L12.5 10" />
    </Svg>
  );
}

export function IconGrip(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="5.8" cy="4.2" r="0.8" fill="currentColor" stroke="none" />
      <circle cx="10.2" cy="4.2" r="0.8" fill="currentColor" stroke="none" />
      <circle cx="5.8" cy="8" r="0.8" fill="currentColor" stroke="none" />
      <circle cx="10.2" cy="8" r="0.8" fill="currentColor" stroke="none" />
      <circle cx="5.8" cy="11.8" r="0.8" fill="currentColor" stroke="none" />
      <circle cx="10.2" cy="11.8" r="0.8" fill="currentColor" stroke="none" />
    </Svg>
  );
}

export function IconImage(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="2.2" y="2.8" width="11.6" height="10.4" rx="1.5" />
      <circle cx="5.8" cy="6.2" r="1.1" />
      <path d="M2.6 11.2L6.2 8.2L8.9 10.4L10.9 8.8L13.5 11.2" />
    </Svg>
  );
}

export function IconMic(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="5.8" y="2.2" width="4.4" height="7" rx="2.2" />
      <path d="M3.6 7.8A4.4 4.4 0 0 0 12.4 7.8M8 12.2V14" />
    </Svg>
  );
}

export function IconVideo(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="2" y="4" width="8.5" height="8" rx="1.5" />
      <path d="M10.5 6.8L14 4.8V11.2L10.5 9.2V6.8Z" />
    </Svg>
  );
}

export function IconUpload(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 10.5V3.2M8 3.2L5.2 6M8 3.2L10.8 6" />
      <path d="M3 11V12.2C3 12.64 3.36 13 3.8 13H12.2C12.64 13 13 12.64 13 12.2V11" />
    </Svg>
  );
}

export function IconColumns(props: IconProps) {
  return (
    <Svg {...props}>
      <rect x="2.2" y="3" width="11.6" height="10" rx="1.4" />
      <path d="M8 3V13" />
    </Svg>
  );
}

export function IconSend(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M13.5 2.5L7.2 8.8" />
      <path d="M13.5 2.5L9.4 13.5L7.2 8.8L2.5 6.6L13.5 2.5Z" />
    </Svg>
  );
}

export function IconAlert(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 2.4L13.8 12.8H2.2L8 2.4Z" />
      <path d="M8 6.4V9.2M8 11.2H8.01" />
    </Svg>
  );
}

export function IconTrash(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M3 4.5H13M6 4.5V3.1C6 2.8 6.2 2.5 6.5 2.5H9.5C9.8 2.5 10 2.8 10 3.1V4.5" />
      <path d="M4.2 4.5L4.8 12.4C4.85 13 5.3 13.4 5.9 13.4H10.1C10.7 13.4 11.15 13 11.2 12.4L11.8 4.5" />
    </Svg>
  );
}

export function IconExternalLink(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M9.5 2.5H13.5V6.5M13.5 2.5L7.8 8.2" />
      <path d="M12 9.2V12.5C12 13.05 11.55 13.5 11 13.5H3.5C2.95 13.5 2.5 13.05 2.5 12.5V5C2.5 4.45 2.95 4 3.5 4H6.8" />
    </Svg>
  );
}

export function IconSearch(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2L13.4 13.4" />
    </Svg>
  );
}

export function IconSliders(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M2.5 4.5H13.5M2.5 8H13.5M2.5 11.5H13.5" />
      <circle cx="5.5" cy="4.5" r="1.3" fill="var(--bg-panel)" />
      <circle cx="10.5" cy="8" r="1.3" fill="var(--bg-panel)" />
      <circle cx="6.5" cy="11.5" r="1.3" fill="var(--bg-panel)" />
    </Svg>
  );
}
