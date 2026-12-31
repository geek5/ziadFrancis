import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './hooks/**/*.{ts,tsx}', './renderers/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // light theme: white/very light surfaces, light borders, dark ink
        base: '#f8fafc',
        panel: '#ffffff',
        panel2: '#f1f5f9',
        line: '#e2e8f0',
        muted: '#64748b',
        ink: '#0f172a',
        ink2: '#334155',
        accent: '#059669',
        accent2: '#7c3aed',
        bull: '#089981',
        bear: '#f23645',
        warn: '#d97706',
      },
      fontFamily: {
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
};

export default config;
