import { ClipboardList, FolderKanban, Image, LayoutDashboard, ScrollText, Upload, UserRound, Wallet } from 'lucide-react';

export const assessorNavigation = [
  { path: '/assessor/dashboard', label: 'My Dashboard', icon: LayoutDashboard, group: 'workspace' },
  { path: '/zed-surveillance/upload', label: 'Upload Screenshot', icon: Upload, group: 'workspace' },
  { path: '/zed-surveillance', label: 'My Surveillance Records', icon: ClipboardList, group: 'workspace' },
  { path: '/assessor/screenshots', label: 'My Screenshots', icon: Image, group: 'workspace' },
  { path: '/assessor/projects', label: 'Assigned Projects', icon: FolderKanban, group: 'workspace' },
  { path: '/payments', label: 'My Payments', icon: Wallet, group: 'finance' },
  { path: '/reports', label: 'My Reports', icon: ScrollText, group: 'finance' },
  { path: '/assessor/profile', label: 'My Profile', icon: UserRound, group: 'system' },
] as const;
