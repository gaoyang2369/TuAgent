import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const proxy = {
    "/api": {
      target: env.VITE_API_BASE_URL || "http://127.0.0.1:8000",
      changeOrigin: true,
      ws: true,
    },
  };
  return {
    plugins: [react(), tailwindcss()],
    server: { proxy },
    preview: { proxy },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            charts: [
              "echarts/core",
              "echarts/charts",
              "echarts/components",
              "echarts/renderers",
            ],
            pdf: ["pdfjs-dist"],
            markdown: ["react-markdown", "remark-gfm"],
          },
        },
      },
    },
  };
});
