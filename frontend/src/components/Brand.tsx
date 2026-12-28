import { Link } from '@tanstack/react-router'

export function BrandMark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="bm-g" x1="0" y1="0" x2="32" y2="0" gradientUnits="userSpaceOnUse">
          <stop stopColor="#818cf8" />
          <stop offset="0.55" stopColor="#c084fc" />
          <stop offset="1" stopColor="#f0abfc" />
        </linearGradient>
        <radialGradient id="bm-d" cx="0.5" cy="0.5" r="0.5">
          <stop stopColor="#fff" />
          <stop offset="0.5" stopColor="#f0abfc" />
          <stop offset="1" stopColor="#a855f7" stopOpacity="0.1" />
        </radialGradient>
      </defs>
      <rect x="1.5" y="1.5" width="29" height="29" rx="9" fill="rgba(255,255,255,0.04)" stroke="rgba(255,255,255,0.12)" />
      <path d="M16 7.5l2.3 6.2 6.2 2.3-6.2 2.3L16 24.5l-2.3-6.2L7.5 16l6.2-2.3L16 7.5z" fill="url(#bm-g)" />
      <circle cx="24" cy="8" r="3" fill="url(#bm-d)" />
    </svg>
  )
}

export function Brand() {
  return (
    <Link to="/" className="group flex shrink-0 items-center gap-2.5 no-underline" aria-label="Starter home">
      <BrandMark />
      <span className="text-[15px] font-black tracking-tight text-white transition group-hover:text-indigo-200">Starter</span>
    </Link>
  )
}
