import type { Config } from 'tailwindcss';

// Colours come from CSS variables (src/styles/tokens.css) so light and dark share one set of classes.
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        primary: {
          DEFAULT: v('primary'),
          hover: v('primary-hover'),
          soft: v('primary-soft'),
          fg: v('primary-fg'),
        },
        accent: v('accent'),
        bg: v('bg'),
        surface: v('surface'),
        border: v('border'),
        text: { DEFAULT: v('text'), muted: v('text-muted') },
        success: v('success'),
        warning: v('warning'),
        danger: v('danger'),
        info: v('info'),
        seat: {
          available: { DEFAULT: v('seat-available'), border: v('seat-available-border') },
          held: { DEFAULT: v('seat-held'), border: v('seat-held-border') },
          booked: { DEFAULT: v('seat-booked'), border: v('seat-booked-border') },
          blocked: { DEFAULT: v('seat-blocked'), border: v('seat-blocked-border') },
          selected: { DEFAULT: v('seat-selected'), border: v('seat-selected-border') },
        },
      },
      borderRadius: { sm: '6px', md: '10px', lg: '16px' },
      boxShadow: {
        card: '0 1px 3px rgba(15,23,42,.08)',
        popover: '0 10px 30px rgba(15,23,42,.15)',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
      fontSize: {
        display: ['2rem', { lineHeight: '2.5rem', fontWeight: '600' }],
        h1: ['1.5rem', { lineHeight: '2rem', fontWeight: '600' }],
        h2: ['1.25rem', { lineHeight: '1.75rem', fontWeight: '600' }],
        body: ['1rem', { lineHeight: '1.5rem' }],
        small: ['0.875rem', { lineHeight: '1.25rem' }],
        caption: ['0.75rem', { lineHeight: '1rem' }],
      },
      screens: { sm: '640px', md: '768px', lg: '1024px', xl: '1280px' },
      maxWidth: { content: '1200px' },
      transitionDuration: { press: '150ms', panel: '250ms' },
      keyframes: {
        pulseRing: {
          '0%': { boxShadow: '0 0 0 0 rgb(var(--primary) / 0.5)' },
          '100%': { boxShadow: '0 0 0 10px rgb(var(--primary) / 0)' },
        },
      },
      animation: { 'pulse-ring': 'pulseRing 300ms ease-out 1' },
    },
  },
  plugins: [],
} satisfies Config;
