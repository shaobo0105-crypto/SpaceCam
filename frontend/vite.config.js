import {defineConfig} from 'vite';

// The desktop server serves dist directly. An open WebView may still need
// the viewer chunk from the version of index.html it originally loaded.
export default defineConfig({
  build: {emptyOutDir: false},
});

