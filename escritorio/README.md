# Control MG400 en la computadora

Programa para mover, calibrar y parar el MG400, sin navegador ni servidor.
Los retratos se siguen haciendo con la cabina (`iniciar_robot_real.bat`).

## Usarlo

Abre `dist/Control MG400-win32-x64/Control MG400.exe`. No se instala; para
llevarlo a otra PC se copia la carpeta completa.

- **Cable directo a la LAN1:** la dirección del robot es `192.168.1.6` y la de la
  computadora va fija, por ejemplo `192.168.1.10`, máscara `255.255.255.0`.
- **Por router o por la LAN2:** la dirección que tenga el robot en esa red.

**Calibrar con la mano:** con el brazo habilitado, deja apretado el botón del
antebrazo hasta que se suelte, lleva la pluma a la esquina y apriétalo otra vez:
la esquina se toma sola. **Fijar sin tomar la esquina** lo cancela. Sostén el brazo mientras está suelto. Falta confirmarlo
con el robot real en modo TCP/IP.

**Altura:** en Calibración, paso **Altura**. **Ir a este punto** deja la pluma
unos milímetros arriba; baja de 0.1 en 0.1 hasta que apenas toque y pulsa
**Tomar esta altura** en las cuatro esquinas. Si arrastra, **subir todo 0.1**.
Falta confirmarlo con el robot real.

**Tres esquinas:** superior izquierda, superior derecha e inferior izquierda,
vistas como se va a ver el dibujo. Dan la medida y el giro; la cuarta se calcula.
**Libre** acepta cualquier medida; con otro tamaño se avisa si no coincide.

**Sin robot:** en la pantalla de conexión toca **Usar sin robot (simulado)**. Mueve
un brazo que solo existe en la pantalla y guarda su calibración aparte. No imita
choques, cargas ni los límites de cada articulación.

El robot va en modo TCP/IP. Cierra antes la cabina, DobotStudio y la app del
celular: un solo programa a la vez con el robot. Ten a la mano el paro físico.

## Cómo está hecho

- La pantalla y las órdenes son las de la app del celular:
  `windows/frontend/src/movil/`.
- `enlace.cjs`: los tres puertos TCP. Hace lo mismo que `RobotLink.java`; si
  cambia uno, cambia el otro.
- `main.cjs`: la ventana.

## Generarlo

```powershell
cd windows\frontend
pnpm install
cd ..\..\escritorio
npm install
npm run pantalla
npm run programa
```

En una Mac son los mismos pasos y sale un `.app`. No se ha probado ahí.
