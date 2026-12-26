/** Roundhouse mark: five bays around a turntable. Source: docs/brand. */
export default function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg
      className="logo"
      viewBox="0 0 256 256"
      width={size}
      height={size}
      aria-hidden="true"
    >
      <path
        fill="currentColor"
        d="M193.12 214.16A108 108 0 0 1 110.95 234.65L121.79 183.65A56 56 0 0 0 159.61 174.23ZM100.19 232.36A108 108 0 0 1 33.47 180.23L80.32 157.37A56 56 0 0 0 111.03 181.37ZM28.65 170.34A108 108 0 0 1 28.65 85.66L75.50 108.51A56 56 0 0 0 75.50 147.49ZM33.47 75.77A108 108 0 0 1 100.19 23.64L111.03 74.63A56 56 0 0 0 80.32 98.63ZM110.95 21.35A108 108 0 0 1 193.12 41.84L159.61 81.77A56 56 0 0 0 121.79 72.35Z"
      />
      <circle cx="128" cy="128" r="33" fill="var(--signal)" />
    </svg>
  );
}
