/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Segoe UI"', '"Nirmala UI"', "system-ui", "-apple-system", "sans-serif"],
        mono: ['"Cascadia Code"', '"Consolas"', '"Courier New"', "monospace"],
      },
    },
  },
  plugins: [],
};
