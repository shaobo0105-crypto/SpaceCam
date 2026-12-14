import {defineConfig} from 'vite';

export default defineConfig({
  build: {assetsDir: '', outDir: 'dist-album', rollupOptions: {input: 'album.html'}},
});
