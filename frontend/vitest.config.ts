import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    // Node >=25 ships a global localStorage that shadows jsdom's.
    execArgv: process.allowedNodeEnvironmentFlags.has("--no-experimental-webstorage") ? ["--no-experimental-webstorage"] : [],
    setupFiles: ["./src/test/setup.ts"],
    // The design-system submodule ships its own node:test suites; they are not app tests.
    exclude: [...configDefaults.exclude, "vendor/**"],
  },
});
