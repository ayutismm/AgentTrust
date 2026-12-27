module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#081321",
          900: "#0C1B2E",
          850: "#102237",
          800: "#162E4A",
          700: "#204066",
        },
        ice: {
          50: "#EAF4FF",
          200: "#B8D4F2",
          400: "#7DA3C9",
        },
        cyanx: {
          400: "#50DFF2",
          500: "#28CBE0",
          600: "#14A5BA",
        },
      },
      fontFamily: {
        sans: [
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};
