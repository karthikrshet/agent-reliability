import type { Config } from "tailwindcss";

/** The colours are variables, so that light and dark need no second set of classes. */
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    colors: {
      transparent: "transparent",
      desk: "var(--desk)",
      paper: "var(--paper)",
      bar: "var(--bar)",
      ink: "var(--ink)",
      soft: "var(--soft)",
      line: "var(--line)",
      bad: "var(--bad)",
      good: "var(--good)",
      mark: "var(--mark)",
    },
    fontFamily: {
      text: ["var(--font-text)", "system-ui", "sans-serif"],
      mono: ["var(--font-mono)", "ui-monospace", "monospace"],
    },
  },
  plugins: [],
};

export default config;
