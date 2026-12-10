import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: { sans: ['"Hanken Grotesk Variable"', "system-ui", "sans-serif"] },
      colors: {
        canvas: "#F3F5F7", surface: "#FFFFFF", line: "#DDE3E8", ink: "#1B2733", muted: "#5F6F7E",
        harbor: { DEFAULT: "#1F3A4D", deep: "#183040", soft: "#2C4C62", text: "#C9D8E2" },
        lagoon: { DEFAULT: "#0F7F82", soft: "#DDF1F1", ink: "#0A5A5C" },
        amber: { DEFAULT: "#B7791F", soft: "#FBF0D9" },
        rose: { DEFAULT: "#B4382E", soft: "#FBE5E2" },
      },
      borderRadius: { DEFAULT: "6px" },
    },
  },
  plugins: [],
};
export default config;
