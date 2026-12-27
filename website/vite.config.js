import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Served on 127.0.0.1 (the support team app uses localhost), so the two apps keep separate session cookies in one browser.
// The site calls the customer API through this proxy, so the session cookie stays first-party (same origin as the site).
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5174, strictPort: true, proxy: { "/api": "http://localhost:8000" } },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.js"],
    include: ["src/**/*.test.{js,jsx}"],
    restoreMocks: true,
  },
});
