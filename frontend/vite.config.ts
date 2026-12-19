import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// В разработке запросы /api уходят на бэкенд FastAPI (uvicorn на порту 8000).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": process.env.API_URL ?? "http://localhost:8000" },
  },
});
