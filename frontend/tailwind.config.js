/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Chakra Petch"', '"Segoe UI"', "system-ui", "sans-serif"],
        sans: ['"Saira Semi Condensed"', '"Nirmala UI"', '"Segoe UI"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', '"Cascadia Code"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
