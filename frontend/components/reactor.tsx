export function Reactor({ compact = false }: { compact?: boolean }) {
  const ticks = Array.from({ length: 72 }, (_, i) => i * 5);
  const spokes = Array.from({ length: 12 }, (_, i) => i * 30);
  return <svg className={compact ? "reactor compact" : "reactor"} viewBox="0 0 340 340" role="img" aria-label="Illuminated geometric reactor graphic">
    <defs>
      <radialGradient id="coreGlow"><stop stopColor="#fff" /><stop offset=".22" stopColor="#bbffff" /><stop offset=".5" stopColor="#24d9ff" stopOpacity=".8" /><stop offset="1" stopColor="#00aaff" stopOpacity="0" /></radialGradient>
      <linearGradient id="metal" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#a6faff" /><stop offset=".48" stopColor="#1e789e" /><stop offset="1" stopColor="#49e6ff" /></linearGradient>
      <filter id="glow"><feGaussianBlur stdDeviation="3" /></filter>
    </defs>
    <circle cx="170" cy="170" r="155" fill="url(#coreGlow)" opacity=".2" />
    <g className="reactor-rotate" fill="none" stroke="#31d9ff">
      <circle cx="170" cy="170" r="148" strokeOpacity=".35" strokeDasharray="2 7" />
      {ticks.map(a => <path key={a} d={a % 30 === 0 ? "M170 19v12" : "M170 23v5"} transform={"rotate(" + a + " 170 170)"} strokeWidth={a % 30 === 0 ? 2 : 1} opacity={a % 30 === 0 ? .9 : .45} />)}
      <circle cx="170" cy="170" r="136" strokeWidth="2" strokeDasharray="52 19 9 19" opacity=".8" />
    </g>
    <g fill="none" stroke="url(#metal)">
      <path d="M170 42 281 106v128l-111 64L59 234V106Z" strokeWidth="2" opacity=".75" />
      <path d="M170 51 273 110v120l-103 59-103-59V110Z" strokeWidth="1" opacity=".65" />
      <circle cx="170" cy="170" r="110" strokeWidth="9" strokeDasharray="37 21" opacity=".7" />
      <circle cx="170" cy="170" r="102" strokeWidth="2" />
      {spokes.map(a => <g key={a} transform={"rotate(" + a + " 170 170)"}>
        <path d="M162 70 158 91 164 105h12l6-14-4-21Z" fill="#113b52" strokeWidth="2" />
        <path d="M166 77h8l3 13-4 7h-6l-4-7Z" fill="#55eaff" stroke="none" opacity=".85" />
      </g>)}
      <circle cx="170" cy="170" r="65" strokeWidth="4" strokeDasharray="26 8" />
      <circle cx="170" cy="170" r="58" strokeWidth="1.5" />
    </g>
    <circle cx="170" cy="170" r="61" fill="url(#coreGlow)" opacity=".75" />
    <path d="m170 115 48 83h-96Z" fill="#1ce4ff" opacity=".7" filter="url(#glow)" />
    <path d="m170 119 44 76h-88Z" fill="#a4faff" stroke="#d8ffff" strokeWidth="2" />
    <path d="m170 134 33 55h-66Z" fill="#087ca8" stroke="#35d8ff" strokeWidth="2" />
    <path d="m170 145 24 40h-48Z" fill="#c7ffff" />
  </svg>;
}
export function BrandMark() {
  return <svg viewBox="0 0 40 40" className="brand-mark" aria-hidden="true">
    <path d="M20 2 36 11v18l-16 9L4 29V11Z" fill="#0b283b" stroke="#4de4ff" strokeWidth="1.5" />
    <path d="m20 8 10 18H10Z" fill="none" stroke="#74efff" strokeWidth="2" />
    <path d="m20 15 5 9H15Z" fill="#62eaff" />
    <path d="M5 13 12 17m23-4-7 4M20 29v7" stroke="#4de4ff" strokeWidth="1.5" />
  </svg>;
}
