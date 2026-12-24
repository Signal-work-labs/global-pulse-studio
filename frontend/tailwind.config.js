// Theme colours live in src/index.css (light and dark) as RGB channels.
const v = (name) => `rgb(var(--c-${name}) / <alpha-value>)`;

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: { sans: ['"IBM Plex Sans"', 'system-ui', 'sans-serif'] },
      fontSize: { base: ['0.9375rem', '1.5rem'] },
      // Semantic colours. ok / warn / bad mean status only and always sit beside a word.
      colors: {
        page: v('page'),
        surface: v('surface'),
        raised: v('raised'),
        line: v('line'),
        edge: v('edge'), // control borders: 3:1 on surface
        ink: v('ink'),
        muted: v('muted'),
        accent: { DEFAULT: v('accent'), strong: v('accent-strong'), soft: v('accent-soft') },
        'on-accent': v('on-accent'), // text on accent fills
        nav: { DEFAULT: v('nav'), raised: v('nav-raised'), land: v('nav-land'), ink: v('nav-ink') }, // dark in both themes
        ok: { DEFAULT: v('ok'), soft: v('ok-soft') },
        warn: { DEFAULT: v('warn'), soft: v('warn-soft') },
        bad: { DEFAULT: v('bad'), soft: v('bad-soft') },
        idle: v('idle'),
      },
    },
  },
  plugins: [],
};
