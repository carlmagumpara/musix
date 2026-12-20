import { useCallback, useEffect, useRef, useState } from 'react';
import { normalizeError } from '../lib/errors';

export function useConfig(api) {
  const [state, setState] = useState({ status: 'loading', config: null, error: null });
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = requestId.current + 1;
    requestId.current = id;
    setState((previous) => ({ ...previous, status: 'loading', error: null }));
    try {
      const config = await api.fetchConfig();
      if (requestId.current !== id) return;
      setState({ status: 'ready', config, error: null });
    } catch (error) {
      if (requestId.current !== id) return;
      setState({ status: 'error', config: null, error: normalizeError(error) });
    }
  }, [api]);

  useEffect(() => {
    load();
    return () => {
      requestId.current += 1;
    };
  }, [load]);

  return { ...state, reload: load };
}
