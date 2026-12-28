# Control MG400 en el celular

App para mover, calibrar y parar el MG400 **sin PC**: el celular habla directo
con el robot por un router. Los retratos se siguen haciendo desde la PC.

## Conectar

1. Cable de red de un puerto **LAN** del router a la **LAN1** del robot.
2. El router con la dirección `192.168.1.1`, máscara `255.255.255.0` y DHCP de
   `192.168.1.100` a `192.168.1.200`. La LAN1 del robot siempre es `192.168.1.6`.
   No hace falta internet.
3. El robot en **modo TCP/IP** (se cambia una vez, con DobotStudio Pro).
4. Cierra la cabina y DobotStudio: un solo programa a la vez con el robot.
5. En el celular, entra al Wi-Fi del router, abre la app y toca **Conectar**.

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

Con el módulo Wi-Fi USB de Dobot es lo mismo, con la dirección que él use.

## Seguridad

- Ten a la mano el paro físico. El del celular no llega si se cae el Wi-Fi.
- Conectar no mueve el brazo. Mover no lo habilita ni borra alarmas: para eso
  está **Habilitar**.
- En Continuo se manda un tramo corto a la vez. Al soltar, o si se corta el
  Wi-Fi, el brazo termina ese tramo y se queda quieto.
- Pon contraseña al Wi-Fi: el robot obedece a cualquiera que entre en esa red.

La calibración se guarda en el celular y no se pasa a la PC.

## Cómo está hecha

- `windows/frontend/src/movil/`: la pantalla y las órdenes al robot (`robot.ts`).
  Reutiliza la calibración del panel. `hoja.ts` repite las cuentas de
  `frame.py` y `sheet.py`: si cambian allá, cambian aquí.
- `android/.../RobotLink.java`: los tres puertos TCP. Solo pasa texto.
- `www/`: lo que genera el frontend. No se edita.

## Compilar para Android

Pide Node, JDK 21 y el SDK de Android 36.

```powershell
cd windows\frontend
pnpm install
pnpm run build:movil
cd ..\..\movil
npm install
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

Si las build-tools instaladas son otras, agrega por ejemplo `-PbuildTools=37.0.0`.
El APK queda en `android/app/build/outputs/apk/debug/app-debug.apk`.

## iPhone

Falta. La pantalla y `robot.ts` sirven igual; hay que escribir en Swift el
equivalente de `RobotLink.java` y `RobotPlugin.java`, y pedir en `Info.plist` el
permiso de red local (`NSLocalNetworkUsageDescription`).

## Con la PC de por medio

`iniciar_robot_y_celular.bat` abre el panel completo en el navegador del
celular, con PIN. No usa esta app.
