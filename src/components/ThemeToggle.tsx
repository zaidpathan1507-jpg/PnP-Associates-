import { useEffect, useState } from 'react';
import { Moon, Sun } from 'lucide-react';

const KEY = 'pp-theme';
const initial = (): 'light' | 'dark' => {
  const saved = localStorage.getItem(KEY);
  if (saved === 'light' || saved === 'dark') return saved;
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
};
export const applyStoredTheme = () => { document.documentElement.dataset.theme = initial(); };

export default function ThemeToggle() {
  const [theme, setTheme] = useState(initial);
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem(KEY, theme); }, [theme]);
  const dark = theme === 'dark';
  return <button type="button" className="icon-button theme-toggle" aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'}
    title={dark ? 'Light mode' : 'Dark mode'} onClick={() => setTheme(dark ? 'light' : 'dark')}>
    <span className={`theme-icon${dark ? ' theme-icon-dark' : ''}`}>{dark ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}</span>
  </button>;
}
