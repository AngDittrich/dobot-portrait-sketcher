/** El motivo del servidor, en palabras de quien opera la cabina. */
export function whyNoAi(reason = ''): string {
  if (reason.includes('ningún proveedor')) return 'La IA no entró: falta la clave de OpenRouter.'
  if (reason.includes('HTTP 401')) return 'La IA no entró: OpenRouter no reconoce la clave.'
  if (reason.includes('HTTP 402')) return 'La IA no entró: la cuenta de OpenRouter no tiene saldo.'
  if (reason.includes('sin respuesta')) return 'La IA no entró: no contestó a tiempo. Revisa el internet.'
  return `La IA no entró. ${reason}`.trim()
}
