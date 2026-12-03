import { LayoutDashboard, ScanLine, UsersRound, FolderKanban, Wallet, ReceiptText, ChartNoAxesCombined, Settings2 } from 'lucide-react';
export const navigation = [
  { path: '/', label: 'Dashboard', icon: LayoutDashboard, group: 'workspace', description: 'A clear view of your operations, all in one place.' },
  { path: '/zed-surveillance', label: 'ZED Surveillance', icon: ScanLine, group: 'workspace', description: 'Organise surveillance records and track every ZED assignment.' },
  { path: '/assessors', label: 'Assessors', icon: UsersRound, group: 'workspace', description: 'Your people, their assignments and their work history.' },
  { path: '/audit-projects', label: 'Audit Projects', icon: FolderKanban, group: 'workspace', description: 'Keep your audit engagements organised from start to finish.' },
  { path: '/payments', label: 'Payment Management', icon: Wallet, group: 'finance', description: 'A central place for payments, outstanding balances and settlements.' },
  { path: '/bills', label: 'Bill Generation', icon: ReceiptText, group: 'finance', description: 'Prepare professional bills and keep a record of every invoice.' },
  { path: '/reports', label: 'Reports', icon: ChartNoAxesCombined, group: 'finance', description: 'Turn your operational records into useful business summaries.' },
  { path: '/settings', label: 'Settings', icon: Settings2, group: 'system', description: 'Manage your workspace preferences and company information.' },
] as const;
