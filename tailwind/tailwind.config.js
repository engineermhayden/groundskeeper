/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: "class",
  content: [
    "../templates/**/*.html",
    "../**/templates/**/*.html",
    "../static/js/**/*.js",
  ],
  theme: {
    extend: {
      colors: {
        groundskeeper: {
          50: "#f5f7f2",
          100: "#e6ecdd",
          200: "#cdd9bc",
          300: "#aabf90",
          400: "#86a266",
          500: "#688349",
          600: "#516838",
          700: "#40512f",
          800: "#354229",
          900: "#2d3824",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};
