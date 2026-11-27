import tailwindcss from "@tailwindcss/postcss";

// Tailwind inlines the design-system submodule's tokens.css in its `Once` pass. That file's
// @font-face rules point at `../fonts/...` relative to itself, which nothing rebases, so they would
// ship as broken URLs; src/index.css declares the faces itself instead, straight from the submodule.
// Its Gilroy faces must never ship at all: Gilroy's free licence forbids redistributing the font, so
// this app uses open-licence fonts only (Outfit, Unbounded; SIL OFL). Dropping the rules right after
// Tailwind means Vite never sees those URLs and never bundles the files.
const dropDesignSystemFaces = {
  postcssPlugin: "spaceworks-drop-design-system-faces",
  Once(root) {
    root.walkAtRules("font-face", (rule) => {
      const text = rule.toString();
      if (/Gilroy/i.test(text) || /url\(\s*["']?\.\.\/fonts\//.test(text)) rule.remove();
    });
  },
};

export default {
  plugins: [tailwindcss(), dropDesignSystemFaces],
};
