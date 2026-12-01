import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// proxy /api to backend container in docker, or localhost:8000 when running locally
export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: { "/api": process.env.API_TARGET || "http://localhost:8000" },
  },
});
