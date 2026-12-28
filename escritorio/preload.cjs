const { contextBridge, ipcRenderer } = require('electron')

// Lo único que la pantalla puede pedirle al programa. Lo usa `src/movil/puente.ts`.
contextBridge.exposeInMainWorld('mg400', {
  call: (method, options) => ipcRenderer.invoke('mg400', method, options),
})
