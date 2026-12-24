/**
 * La IA falló. Sin texto a propósito: lo entiende quien opera, no el visitante.
 */
export function FailMark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 400 360" fill="none" stroke="currentColor" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M177 25a27 27 0 0 1 46 0L386 311a27 27 0 0 1-23 40H37a27 27 0 0 1-23-40Z" />
      {/* Antenas y orejas */}
      <circle cx="152" cy="157" r="11" />
      <circle cx="248" cy="157" r="11" />
      <path d="M147 167q-2 14 8 25M253 167q2 14-8 25" />
      <path d="M119 222c-9-18 4-35 26-31M281 222c9-18-4-35-26-31" />
      {/* Cabeza y pantalla */}
      <path d="M200 184c56 0 88 27 88 71 0 43-32 70-88 70s-88-27-88-70c0-44 32-71 88-71Z" />
      <path d="M172 211q28-2 56 0c26 1 42 17 42 42s-16 41-42 43q-28 2-56 0c-26-2-42-18-42-43s16-41 42-42Z" />
      {/* Ojos de X y boca triste */}
      <path d="M155 235l18 18M173 235l-18 18M227 235l18 18M245 235l-18 18" />
      <path d="M181 281q19-20 38 0" />
    </svg>
  )
}
