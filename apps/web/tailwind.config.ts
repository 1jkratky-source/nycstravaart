import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        cream: "#F5F5F5",
        ink: "#111111",
        moss: "#0B0B0B",
        road: "#E9E9E9",
        clay: "#D71920",
        signal: "#E9E9E9",
        stone: "#666666",
        border: "#D6D6D6"
      },
      boxShadow: {
        soft: "none"
      }
    }
  },
  plugins: []
};

export default config;
