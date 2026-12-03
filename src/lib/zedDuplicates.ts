import { useEffect, useState } from 'react';
import { apiRequest } from './api';

export type ZedCheck = {
  zed_id: string;
  status: 'available' | 'duplicate' | 'repeat' | 'blank';
  original: { record_id: string; uploaded_at: string | null; verification_status: 'verified' | 'pending' | 'rejected' } | null;
};

type Snapshot = { fingerprint: string; attempt: number; values: ZedCheck[] };
export const zedFingerprint = (ids: string[]) => JSON.stringify(ids.map(id => id.trim()));

export function useZedChecks(ids: string[], initial: { fingerprint: string; values: ZedCheck[] }, refresh: number) {
  const fingerprint = zedFingerprint(ids);
  const [retry, setRetry] = useState(0);
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [error, setError] = useState<{ fingerprint: string; attempt: number; message: string }>();
  const attempt = retry + refresh;
  const useInitial = !attempt && fingerprint === initial.fingerprint;

  useEffect(() => {
    if (useInitial || fingerprint === '[]') return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      apiRequest<ZedCheck[]>('/surveillance/ocr/check', {
        method: 'POST', signal: controller.signal, body: JSON.stringify({ zed_ids: JSON.parse(fingerprint) }),
      }).then(values => {
        if (!controller.signal.aborted) {
          setError(undefined);
          setSnapshot({ fingerprint, attempt, values });
        }
      }).catch((cause: unknown) => {
        if (!controller.signal.aborted) setError({
          fingerprint, attempt, message: cause instanceof Error ? cause.message : 'Could not check ZED IDs.',
        });
      });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [fingerprint, attempt, useInitial]);

  return {
    checks: useInitial ? initial.values : fingerprint === '[]' ? [] :
      snapshot?.fingerprint === fingerprint && snapshot.attempt === attempt ? snapshot.values : undefined,
    error: error?.fingerprint === fingerprint && error.attempt === attempt ? error.message : undefined,
    retry: () => setRetry(current => current + 1),
  };
}

export function formatUploadTime(uploadedAt: string) {
  return new Date(uploadedAt).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }) + ' IST';
}
