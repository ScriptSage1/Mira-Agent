// Mira Agent theme, built on Astryx Neutral.
// Direction: a marking desk. Calm, exact, accountable. Surfaces stay a quiet
// warm grey; plum (the brand) is the one accent, for the primary action and
// selection only. Green, amber, slate and red keep their meaning from the
// annotated answer sheets and never double as decoration.
import {defineTheme} from '@astryxdesign/core/theme';
import {themePalette} from '@astryxdesign/core/palette';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';

export const miraTheme = defineTheme({
  name: 'mira',
  extends: neutralTheme,
  palette: themePalette({
    accent: '#3a1233',
    neutral: '#6f6a6d',
    danger: '#c2372b',
    success: '#1a8c45',
    warning: '#d98505',
    vibrancy: 20,
    recipe: 'astryx-oklch-v2',
  }),
  radius: {base: 4, multiplier: 1},
  tokens: {
    '--color-background-body': ['#f6f5f3', '#151314'],
    '--color-background-surface': ['#ffffff', '#1c1a1b'],
    '--color-background-card': ['#ffffff', '#1c1a1b'],
    '--color-background-muted': ['#efedea', '#232022'],
    '--color-accent': ['#3a1233', '#e9d6e4'],
    '--color-on-accent': ['#fbf7f9', '#2a0d25'],
    '--color-text-accent': ['#6b2a60', '#e2c3da'],
    '--color-icon-accent': ['#6b2a60', '#e2c3da'],
    '--color-accent-muted': ['#f3e9f0', '#3a2435'],
    '--color-text-primary': ['#1f1a1d', '#efebed'],
    '--color-text-secondary': ['#5c555a', '#b3abb0'],
    '--color-success': ['#1a8c45', '#4cc38a'],
    '--color-error': ['#c2372b', '#e5484d'],
  },
});
