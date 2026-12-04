interface NetlabLogoProps {
  size?: number;
  className?: string;
}

export function NetlabLogo({ size = 22, className }: NetlabLogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M12 4L19.5 9.2L16.6 18.5H7.4L4.5 9.2L12 4Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <path
        d="M12 4V12.2M12 12.2L16.6 18.5M12 12.2L7.4 18.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <circle cx="12" cy="4" r="1.9" fill="currentColor" />
      <circle cx="4.5" cy="9.2" r="1.9" fill="currentColor" />
      <circle cx="19.5" cy="9.2" r="1.9" fill="currentColor" />
      <circle cx="7.4" cy="18.5" r="1.9" fill="currentColor" />
      <circle cx="16.6" cy="18.5" r="1.9" fill="currentColor" />
      <circle cx="12" cy="12.2" r="2.1" fill="currentColor" />
    </svg>
  );
}
