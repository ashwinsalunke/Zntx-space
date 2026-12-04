import { createRequire } from "node:module";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const require = createRequire(import.meta.url);

export default defineConfig({
  plugins: [react()],
  define: { global: "globalThis" },
  // Ketcher's ESM entry contains require() calls. Use its explicit CommonJS build.
  resolve: { alias: [{ find: /^ketcher-core$/, replacement: require.resolve("ketcher-core") }] },
  // Leave the standalone entry in place so its worker URL resolves in Vite dev.
  optimizeDeps: { exclude: ["ketcher-standalone/dist/binaryWasm"], esbuildOptions: { define: { global: "globalThis" } } },
  worker: { format: "es" },
  server: {
    port: 5173,
    strictPort: true,
    watch: { ignored: ["**/artifacts/**", "**/.data/**"] },
    proxy: { "/api": "http://127.0.0.1:5180" },
  },
  preview: { port: 4173 },
});
