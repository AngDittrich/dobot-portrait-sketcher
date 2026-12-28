const path = require('node:path')
const { BrowserWindow, Menu, app, ipcMain, powerSaveBlocker } = require('electron')
const { Enlace } = require('./enlace.cjs')

/** Ventana de control del MG400. La conexión vive aquí; la pantalla, en `www`. */
let link = null

function shut() {
  link?.close()
  link = null
}

function current() {
  if (!link) throw new Error('sin conexión con el robot')
  return link
}

const actions = {
  async open({ host }) {
    shut()
    const next = new Enlace(host)
    link = next
    try {
      await next.open()
    } catch (error) {
      next.close()
      if (link === next) link = null
      throw error
    }
  },
  ask: async ({ command, move, timeoutMs }) => ({ reply: await current().ask(command, move, timeoutMs) }),
  stop: () => current().stop(),
  feedback: () => current().feedback(),
  close: shut,
}

// El error va como dato: Electron le antepone texto suyo a los que se lanzan.
ipcMain.handle('mg400', async (_event, method, options) => {
  try {
    if (!Object.hasOwn(actions, method)) throw new Error('orden desconocida')
    return { data: (await actions[method](options)) ?? null }
  } catch (error) {
    return { error: error instanceof Error ? error.message : 'sin conexión con el robot' }
  }
})

function open() {
  const window = new BrowserWindow({
    width: 1180,
    height: 760,
    minWidth: 380,
    minHeight: 620,
    title: 'Control MG400',
    backgroundColor: '#050c1b',
    webPreferences: { preload: path.join(__dirname, 'preload.cjs') },
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', (event) => event.preventDefault())
  window.loadFile(path.join(__dirname, 'www', 'index.html'))
}

// Dos ventanas mandarían a la vez al mismo brazo.
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    const [window] = BrowserWindow.getAllWindows()
    if (window?.isMinimized()) window.restore()
    window?.focus()
  })
  app.whenReady().then(() => {
    if (process.platform !== 'darwin') Menu.setApplicationMenu(null)
    // La pantalla no se apaga sola: el PARO tiene que estar a la vista.
    powerSaveBlocker.start('prevent-display-sleep')
    open()
  })
  app.on('window-all-closed', () => {
    shut()
    app.quit()
  })
}
