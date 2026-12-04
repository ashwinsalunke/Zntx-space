import { createRequire } from "node:module";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const require = createRequire(import.meta.url);

export default defineConfig({
  plugins: [react()],
  define: { global: "globalThis" },
  // Ketcher's ESM entry contains require() calls. Use its explicit CommonJS build.
  resolve: { alias: [{ find: /^ketcher-core$/, replacement: require.resolve("ketcher-core") }] },
  // Preserve the standalone worker URL while pre-bundling its CommonJS dependency.
  optimizeDeps: {
    entries: ["index.html"],
    exclude: ["ketcher-standalone/dist/binaryWasm"],
    include: ["ketcher-react", "ketcher-core", "ketcher-standalone/dist/binaryWasm > @babel/runtime/regenerator"],
    esbuildOptions: {
      define: { global: "globalThis" },
      inject: [require.resolve("./scripts/vite-browser-process.mjs")],
    },
  },
  worker: { format: "es" },
  server: {
    port: 5173,
    strictPort: true,
    watch: { ignored: ["**/artifacts/**", "**/.data/**"] },
    proxy: { "/api": process.env.SCRAPETX_API_ORIGIN || "http://127.0.0.1:5180" },
  },
  preview: { port: 4173 },
});
