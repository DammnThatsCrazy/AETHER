// =============================================================================
// Aether SDK — TRAFFIC SOURCE TRACKER (Tier 2 Thin Client)
// Reads raw referrer, URL params, and click IDs. Ships to backend.
// No source classification, no channel grouping, no regex matching.
// =============================================================================

import { sanitizeUrl, isClickToken, CLICK_TOKEN_PARAM } from '../utils';

const CLICK_ID_PARAMS = [
  'gclid', 'msclkid', 'fbclid', 'ttclid', 'twclid',
  'li_fat_id', 'rdt_cid', 'scid', 'dclid', 'epik',
  'irclickid', 'aff_id', 'gbraid', 'wbraid',
];

export interface TrafficSourceData {
  referrer: string;
  referrerDomain: string;
  utmSource?: string | null;
  utmMedium?: string | null;
  utmCampaign?: string | null;
  utmTerm?: string | null;
  utmContent?: string | null;
  referralToken?: string | null;
  /** Signed per-recipient email click token from `?ae=`; verified server-side. */
  clickToken?: string | null;
  clickIds: Record<string, string>;
  landingPage: string;
}

export class TrafficSourceTracker {
  private data: TrafficSourceData | null = null;

  constructor() {
    // Intentionally empty -- detect() called explicitly
  }

  /** Detect traffic source on page load and return raw data */
  detect(): TrafficSourceData {
    if (typeof window === 'undefined') {
      this.data = { referrer: '', referrerDomain: '', clickIds: {}, landingPage: '' };
      return this.data;
    }

    // SPA persistence: return stored data if already detected this session
    const STORAGE_KEY = 'aether_traffic_source';
    try {
      const stored = sessionStorage.getItem(STORAGE_KEY);
      if (stored) {
        this.data = JSON.parse(stored);
        return this.data!;
      }
    } catch { /* sessionStorage unavailable or parse error — fall through */ }

    const params = new URLSearchParams(window.location.search);

    // Extract click IDs
    const clickIds: Record<string, string> = {};
    for (const param of CLICK_ID_PARAMS) {
      const val = params.get(param);
      if (val) clickIds[param] = val;
    }

    // Extract referrer domain (strip www. prefix)
    let referrerDomain = '';
    if (document.referrer) {
      try {
        referrerDomain = new URL(document.referrer).hostname.replace(/^www\./, '');
      } catch { /* malformed referrer URL */ }
    }

    this.data = {
      referrer: document.referrer || '',
      referrerDomain,
      utmSource: params.get('utm_source'),
      utmMedium: params.get('utm_medium'),
      utmCampaign: params.get('utm_campaign'),
      utmTerm: params.get('utm_term'),
      utmContent: params.get('utm_content'),
      // Opaque server-verified referral evidence; no client-side interpretation.
      // The typed referralToken field is the ONLY carrier — the landing page
      // URL below is sanitized so aether_ref never travels inside a URL.
      referralToken: params.get('aether_ref'),
      // Signed per-recipient email click token. Opaque here: the backend
      // verifies tenant, signature and expiry and attributes the visit to the
      // recipient. Like aether_ref it never travels inside a URL.
      clickToken: isClickToken(params.get(CLICK_TOKEN_PARAM)) ? params.get(CLICK_TOKEN_PARAM) : null,
      clickIds,
      landingPage: sanitizeUrl(window.location.href),
    };

    // Persist to sessionStorage so SPA navigations retain the original source
    try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(this.data)); } catch {}

    return this.data;
  }

  /** Get the detected source data for event payload */
  toEventPayload(): Record<string, unknown> {
    if (!this.data) return {};
    return { ...this.data };
  }
}
