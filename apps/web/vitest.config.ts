import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    fileParallelism: false,
    include: ["apps/web/**/*.test.{ts,tsx}"],
    pool: "forks",
    setupFiles: ["./apps/web/test/setup.ts"],
  },
});
