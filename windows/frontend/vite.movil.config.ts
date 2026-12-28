import react, { reactCompilerPreset } from '@vitejs/plugin-react'
import babel from '@rolldown/plugin-babel'
import { defineConfig } from 'vite'

// La app del celular (`src/movil`). Sale a la carpeta que empaqueta Capacitor.
export default defineConfig({
  root: 'movil',
  base: './',
  publicDir: false,
  plugins: [react(), babel({ presets: [reactCompilerPreset()] })],
  build: { outDir: '../../../movil/www', emptyOutDir: true },
})
