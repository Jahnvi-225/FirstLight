import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        sidebar: "#0b1220",
        panel: "#111827",
        edge: "#1f2937",
      },
    },
  },
  plugins: [],
};

export default config;
