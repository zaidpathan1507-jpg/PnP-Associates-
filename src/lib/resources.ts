import { useEffect, useState } from 'react';
import { apiRequest } from './api';

type Resource<T> = { data?: T; error?: string };

export function useResource<T>(path: string, revision = 0): Resource<T> {
  const [result, setResult] = useState<Resource<T> & { path: string; revision: number }>();
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<T>(path, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ path, revision, data }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ path, revision, error: error instanceof Error ? error.message : 'Could not load this page.' }); });
    return () => controller.abort();
  }, [path, revision]);
  return result?.path === path && result.revision === revision ? result : {};
}

export const PAGE_SIZE = 25;
export const pageQuery = (page: number) => `?offset=${page * PAGE_SIZE}&limit=${PAGE_SIZE + 1}`;
