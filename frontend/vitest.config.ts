import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // The design-system submodule ships its own node:test suites; they are not app tests.
    exclude: [...configDefaults.exclude, "vendor/**"],
  },
});
