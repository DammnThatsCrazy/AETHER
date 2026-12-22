/**
 * The tenant the operator is working in, shared by the top-bar switcher and
 * every Tenant-workspace page (the Mirror opens on it).
 *
 * Selecting a tenant is navigation, never a grant: the backend's purpose-bound
 * access scope still decides what a tenant read returns. The selection lives
 * in the URL (`?tenant=`) when a page carries it, and is remembered per
 * browser so "the last tenant viewed" is one click from Fleet health.
 */
import { useSyncExternalStore } from 'react';

const STORAGE_KEY = 'kyber-selected-tenant';
const listeners = new Set<() => void>();
let memory: string | null = null;

function read(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? memory;
  } catch {
    return memory;
  }
}

export function getSelectedTenant(): string | null {
  return read();
}

export function setSelectedTenant(tenantId: string | null): void {
  const value = tenantId && tenantId.trim() ? tenantId.trim() : null;
  memory = value;
  try {
    if (value) window.localStorage.setItem(STORAGE_KEY, value);
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage blocked (private window): the in-memory value still applies.
  }
  listeners.forEach(listener => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSelectedTenant(): readonly [string | null, (tenantId: string | null) => void] {
  const value = useSyncExternalStore(subscribe, read, () => null);
  return [value, setSelectedTenant] as const;
}
