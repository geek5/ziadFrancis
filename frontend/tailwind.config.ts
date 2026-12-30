import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './hooks/**/*.{ts,tsx}', './renderers/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        base: '#0a0d12',
        panel: '#11151d',
        panel2: '#161b25',
        line: '#1f2733',
        muted: '#7c8798',
        accent: '#3ddc97',
        accent2: '#8b7cf6',
        bull: '#089981',
        bear: '#f23645',
        warn: '#f0b90b',
      },
      fontFamily: {
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
};

export default config;
