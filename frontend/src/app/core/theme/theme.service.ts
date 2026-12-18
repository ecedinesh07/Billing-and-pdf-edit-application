import { Injectable, signal, computed, effect } from '@angular/core';

export type ThemeId =
  | 'aqua'
  | 'black'
  | 'berry'
  | 'midnight';

export interface ThemeDefinition {
  id: ThemeId;
  label: string;
  swatch: string;
  vars: Record<string, string>;
}

const STORAGE_KEY = 'dtc-theme';
const DEFAULT_THEME: ThemeId = 'aqua';

export const THEMES: ThemeDefinition[] = [
  {
    id: 'aqua',
    label: 'Aqua',
    swatch: 'linear-gradient(135deg, #067a86, #14c4d4)',
    vars: {
      '--ink': '#e6f7f9',
      '--muted': '#8eb8bf',
      '--line': '#1f4f57',
      '--surface': '#0b2c32',
      '--surface-elevated': '#123940',
      '--accent': '#1ad0df',
      '--accent-strong': '#0ea5b3',
      '--accent-soft': '#164850',
      '--accent-contrast': '#042328',
      '--secondary': '#ff8a65',
      '--danger': '#fb7185',
      '--header-bg': 'linear-gradient(120deg, #06262c 0%, #0c343b 45%, #11454e 100%)',
      '--header-border': '#1f5560',
      '--footer-bg': 'linear-gradient(165deg, #02161a 0%, #041f24 48%, #0a3038 100%)',
      '--footer-ink': '#e6f7f9',
      '--footer-muted': '#7faab2',
      '--glow-a': '#0a3d46',
      '--glow-b': '#083038',
      '--page-top': '#061f24',
      '--page-mid': '#08272d',
      '--page-end': '#04181c',
      '--nav-active': '#1ad0df',
      '--chip-ring': '#14c4d4',
    },
  },
  {
    id: 'black',
    label: 'Black',
    swatch: 'linear-gradient(135deg, #000000, #3f3f46)',
    vars: {
      '--ink': '#f4f4f5',
      '--muted': '#a1a1aa',
      '--line': '#2a2a2e',
      '--surface': '#0a0a0b',
      '--surface-elevated': '#161618',
      '--accent': '#f4f4f5',
      '--accent-strong': '#ffffff',
      '--accent-soft': '#27272a',
      '--accent-contrast': '#09090b',
      '--secondary': '#22d3ee',
      '--danger': '#fb7185',
      '--header-bg': 'linear-gradient(120deg, #000000 0%, #121214 50%, #1a1a1d 100%)',
      '--header-border': '#2f2f33',
      '--footer-bg': 'linear-gradient(165deg, #000000 0%, #050505 45%, #101012 100%)',
      '--footer-ink': '#f4f4f5',
      '--footer-muted': '#a1a1aa',
      '--glow-a': '#1f2937',
      '--glow-b': '#111827',
      '--page-top': '#050505',
      '--page-mid': '#0a0a0b',
      '--page-end': '#000000',
      '--nav-active': '#22d3ee',
      '--chip-ring': '#52525b',
    },
  },
  {
    id: 'berry',
    label: 'Berry',
    swatch: 'linear-gradient(135deg, #9d174d, #fb7185)',
    vars: {
      '--ink': '#2a0f1c',
      '--muted': '#7a4d61',
      '--line': '#e5b4c7',
      '--surface': '#fff5f8',
      '--surface-elevated': '#ffffff',
      '--accent': '#9d174d',
      '--accent-strong': '#831843',
      '--accent-soft': '#fce7f3',
      '--accent-contrast': '#ffffff',
      '--secondary': '#059669',
      '--danger': '#b91c1c',
      '--header-bg': 'linear-gradient(120deg, #ffe0ec 0%, #fff7fa 46%, #ffe8f2 100%)',
      '--header-border': '#e8a5bd',
      '--footer-bg': 'linear-gradient(165deg, #3a0f24 0%, #2a0f1c 45%, #123528 100%)',
      '--footer-ink': '#ffeef5',
      '--footer-muted': '#d9a8bc',
      '--glow-a': '#fce7f3',
      '--glow-b': '#fde68a',
      '--page-top': '#fffafb',
      '--page-mid': '#fff1f5',
      '--page-end': '#f8e4ec',
      '--nav-active': '#9d174d',
      '--chip-ring': '#fb7185',
    },
  },
  {
    id: 'midnight',
    label: 'Midnight',
    swatch: 'linear-gradient(135deg, #1e293b, #38bdf8)',
    vars: {
      '--ink': '#e8eef7',
      '--muted': '#9aa8bc',
      '--line': '#3d4f66',
      '--surface': '#1e293b',
      '--surface-elevated': '#273449',
      '--accent': '#38bdf8',
      '--accent-strong': '#0ea5e9',
      '--accent-soft': '#0c4a6e',
      '--accent-contrast': '#0b1220',
      '--secondary': '#fbbf24',
      '--danger': '#fb7185',
      '--header-bg': 'linear-gradient(120deg, #152238 0%, #1e293b 48%, #243b55 100%)',
      '--header-border': '#3d5573',
      '--footer-bg': 'linear-gradient(165deg, #020617 0%, #0b1220 45%, #111827 100%)',
      '--footer-ink': '#e2e8f0',
      '--footer-muted': '#94a3b8',
      '--glow-a': '#0c4a6e',
      '--glow-b': '#1e1b4b',
      '--page-top': '#0f172a',
      '--page-mid': '#111827',
      '--page-end': '#0b1220',
      '--nav-active': '#38bdf8',
      '--chip-ring': '#38bdf8',
    },
  },
];

@Injectable({ providedIn: 'root' })
export class ThemeService {
  readonly themes = THEMES;
  readonly themeId = signal<ThemeId>(this.readStored());
  readonly activeTheme = computed(
    () => THEMES.find((t) => t.id === this.themeId()) ?? THEMES[0],
  );

  constructor() {
    effect(() => {
      const theme = this.activeTheme();
      this.apply(theme);
      try {
        localStorage.setItem(STORAGE_KEY, theme.id);
      } catch {
        /* ignore */
      }
    });
  }

  setTheme(id: ThemeId): void {
    if (THEMES.some((t) => t.id === id)) {
      this.themeId.set(id);
    }
  }

  private readStored(): ThemeId {
    try {
      const raw = localStorage.getItem(STORAGE_KEY) as ThemeId | null;
      if (raw && THEMES.some((t) => t.id === raw)) {
        return raw;
      }
    } catch {
      /* ignore */
    }
    return DEFAULT_THEME;
  }

  private apply(theme: ThemeDefinition): void {
    const root = document.documentElement;
    root.dataset['theme'] = theme.id;
    for (const [key, value] of Object.entries(theme.vars)) {
      root.style.setProperty(key, value);
    }
    root.style.colorScheme =
      theme.id === 'midnight' || theme.id === 'black' || theme.id === 'aqua' ? 'dark' : 'light';
  }
}
