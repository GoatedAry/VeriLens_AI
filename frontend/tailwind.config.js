/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          50: '#f0f4f8',
          100: '#d9e2ec',
          700: '#1f3a5f',
          800: '#162b47',
          900: '#0d1b2e',
        },
        teal: {
          600: '#0f766e',
          700: '#0d5e57',
        },
      },
    },
  },
  plugins: [],
};
