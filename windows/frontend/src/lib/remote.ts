/**
 * ¿La página se abrió desde otro equipo? El panel que ve el celular lo sirve
 * la PC del robot, así que la dirección es la IP de esa PC y no `localhost`.
 * Ahí no hay cabina de visitantes ni joysticks: si se cae el Wi-Fi, el alto de
 * un joystick no llegaría.
 */
export const REMOTE = !['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
