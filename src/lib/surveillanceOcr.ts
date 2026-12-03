import { apiPath, apiRequest, responseError } from './api';
import type { ZedCheck } from './zedDuplicates';

export const MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024;
export const MAX_REVIEW_ROWS = 100;
export type Completion = 'completed' | 'pending' | 'in_progress';
export type Outcome = 'nc' | 'full';
export type ReviewFields = {
  zed_id: string; location: string; date: string; company: string;
  completion_status: Completion | ''; outcome: Outcome | '';
};
type OCRCandidate = { [K in keyof ReviewFields]: Exclude<ReviewFields[K], ''> | null } & {
  candidate: number; confidence: Partial<Record<keyof ReviewFields, number | null>>;
};
export type OCRPreview = {
  assessor_id: string; review_ticket: string; low_confidence_threshold: number; rows: OCRCandidate[]; duplicate_checks: ZedCheck[];
};
export type ReviewedRow = ReviewFields & {
  key: string; candidate: number | null; confidence: OCRCandidate['confidence']; checkedFields: (keyof ReviewFields)[];
};
export type SavedReview = { screenshot_id: string; record_ids: string[]; skipped: ZedCheck[] };

function readFile(file: File, signal: AbortSignal): Promise<string> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(signal.reason); return; }
    const reader = new FileReader();
    const stop = () => reader.abort();
    signal.addEventListener('abort', stop, { once: true });
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1]);
    reader.onerror = () => reject(new Error('This file could not be read. Select a local copy and try again.'));
    reader.onabort = () => reject(signal.reason);
    reader.onloadend = () => signal.removeEventListener('abort', stop);
    reader.readAsDataURL(file);
  });
}

export async function runPreview(file: File, signal: AbortSignal, onProgress: (percent: number | null) => void): Promise<OCRPreview> {
  const base64 = await readFile(file, signal);
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(signal.reason); return; }
    const request = new XMLHttpRequest();
    const stop = () => request.abort();
    signal.addEventListener('abort', stop, { once: true });
    request.open('POST', apiPath('/surveillance/ocr/preview'));
    request.responseType = 'json';
    request.timeout = 120_000;
    request.setRequestHeader('Content-Type', 'application/json');
    request.upload.onprogress = event => {
      if (event.lengthComputable) onProgress(Math.min(99, Math.floor(event.loaded / event.total * 100)));
    };
    request.upload.onload = () => onProgress(null);
    request.onload = () => {
      if (request.status >= 200 && request.status < 300 && request.response?.rows) {
        resolve(request.response as OCRPreview);
        return;
      }
      if (request.status === 401) window.dispatchEvent(new Event('pp-session-ended'));
      reject(responseError(request.status, request.response?.detail, 'OCR is temporarily unavailable. Try again shortly.'));
    };
    request.onerror = () => reject(new Error('The upload could not reach the server. Check your connection and retry.'));
    request.ontimeout = () => reject(new Error('The upload or OCR took too long. Try again with a smaller screenshot.'));
    request.onabort = () => reject(signal.reason);
    request.onloadend = () => signal.removeEventListener('abort', stop);
    request.send(JSON.stringify({ screenshot_base64: base64 }));
  });
}

export async function confirmReview(file: File, ticket: string, rows: ReviewedRow[], signal: AbortSignal) {
  const screenshot_base64 = await readFile(file, signal);
  return apiRequest<SavedReview>('/surveillance/ocr/confirm', {
    method: 'POST', signal,
    body: JSON.stringify({
      screenshot_base64, review_ticket: ticket, verified: true,
      rows: rows.map(row => ({
        candidate: row.candidate, zed_id: row.zed_id.trim(), location: row.location.trim(), date: row.date,
        company: row.company.trim() || null, completion_status: row.completion_status, outcome: row.outcome || null,
      })),
    }),
  });
}
