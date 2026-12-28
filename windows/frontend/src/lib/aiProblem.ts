/** El motivo del servidor, en palabras de quien opera la cabina. */
export function whyNoAi(reason = ''): string {
  if (reason.includes('ningún proveedor')) return 'La IA no entró: falta registrar la cabina en el servidor. Hazlo en la sección IA.'
  if (reason.includes('HTTP 401')) return 'La IA no entró: el servidor no reconoce esta cabina. Regístrala otra vez en la sección IA.'
  if (reason.includes('HTTP 402')) return 'La IA no entró: la cuenta del servidor no tiene saldo.'
  if (reason.includes('sin respuesta')) return 'La IA no entró: no contestó a tiempo. Revisa el internet.'
  return `La IA no entró. ${reason}`.trim()
}
