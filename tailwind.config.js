/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: ['./index.html'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
      colors: {
        border: '#30363d',
        input: '#21262d',
        ring: '#58a6ff',
        background: '#0d1117',
        foreground: '#e6edf3',
        card: {
          DEFAULT: '#161b22',
          foreground: '#e6edf3',
        },
        gh: {
          dark: '#0d1117',
          panel: '#161b22',
          border: '#30363d',
          hover: '#1f242c',
          text: '#e6edf3',
          subtext: '#8b949e',
          green: '#238636',
          greenLight: '#2ea043',
          blue: '#58a6ff',
          purple: '#bc8cff',
          yellow: '#d29922',
          red: '#f85149',
          badge: '#21262d'
        }
      }
    }
  },
  plugins: []
};
