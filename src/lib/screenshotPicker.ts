export const SCREENSHOT_ACCEPT = 'image/png,image/jpeg,.png,.jpg,.jpeg';
export const MAX_QUEUED_SCREENSHOTS = 10;

let selection: { owner: string; files: File[]; timeout: number } | undefined;

export function queueDashboardFiles(owner: string, files: FileList) {
  if (selection) window.clearTimeout(selection.timeout);
  // Retain one extra file so the upload page can show its usual queue-limit message.
  const chosen = Array.from(files).slice(0, MAX_QUEUED_SCREENSHOTS + 1);
  selection = { owner, files: chosen, timeout: window.setTimeout(() => { selection = undefined; }, 30_000) };
}

export function takeDashboardFiles(owner: string): File[] {
  const staged = selection;
  if (!staged) return [];
  window.clearTimeout(staged.timeout);
  selection = undefined;
  return staged.owner === owner ? staged.files : [];
}
