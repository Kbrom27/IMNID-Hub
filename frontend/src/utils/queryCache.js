/**
 * Lightweight Stale-While-Revalidate (SWR) Query Cache + Backend Availability Tracker
 * Enables instant 0ms UI painting when switching pages while revalidating silently in the background
 * and notifying Layout when the local IMNID Hub service temporarily disconnects.
 */

const queryStore = new Map();
const inflightRequests = new Map();
const networkListeners = new Set();

let serviceDisconnected = false;

export function getServiceDisconnected() {
  return serviceDisconnected;
}

export function reportServiceHealth(isReachable) {
  const next = !isReachable;
  if (serviceDisconnected !== next) {
    serviceDisconnected = next;
    networkListeners.forEach((cb) => {
      try {
        cb(serviceDisconnected);
      } catch {
        // ignore listener errors
      }
    });
  }
}

export function subscribeServiceHealth(listener) {
  networkListeners.add(listener);
  return () => networkListeners.delete(listener);
}

export function readQueryCache(key, maxAgeMs = 120000) {
  if (!key) return undefined;
  const entry = queryStore.get(key);
  if (!entry) return undefined;
  if (Date.now() - entry.updatedAt > maxAgeMs) return undefined;
  return entry.data;
}

export function writeQueryCache(key, data) {
  if (!key) return;
  queryStore.set(key, { data, updatedAt: Date.now() });
}

export function clearQueryCache() {
  queryStore.clear();
  inflightRequests.clear();
}

export async function fetchWithCache(key, fetcher) {
  if (key && inflightRequests.has(key)) {
    return inflightRequests.get(key);
  }
  const promise = (async () => {
    try {
      const data = await fetcher();
      if (key && data !== undefined && data !== null) {
        writeQueryCache(key, data);
      }
      reportServiceHealth(true);
      return data;
    } catch (err) {
      if (err && (err.name === 'TypeError' || String(err.message || '').includes('Failed to fetch'))) {
        reportServiceHealth(false);
      }
      throw err;
    } finally {
      if (key) inflightRequests.delete(key);
    }
  })();

  if (key) {
    inflightRequests.set(key, promise);
  }
  return promise;
}
