/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        forest: { DEFAULT: "#1F4D2B", deep: "#153420" },
        saffron: { DEFAULT: "#E58A2D", pale: "#FCE9D2" },
        cream: "#FFF8EC",
        leaf: { DEFAULT: "#3F7A3F", pale: "#E3EEDD" },
        ink: { DEFAULT: "#1B2A1E", soft: "#5B6B5E" },
        line: "#EADFC8"
      },
      fontFamily: {
        display: ["Fraunces", "serif"],
        body: ["Inter", "sans-serif"]
      },
      borderRadius: {
        "3xl": "24px",
        "4xl": "28px"
      },
      boxShadow: {
        soft: "0 6px 18px rgba(31,77,43,0.08)"
      }
    }
  },
  plugins: []
};
