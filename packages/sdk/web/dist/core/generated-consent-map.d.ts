export declare const EVENT_CONSENT_PURPOSE: Readonly<Record<string, string>>;
/** All required grants for multi-purpose events, including the primary. */
export declare const MULTI_PURPOSE_EVENTS: Readonly<Partial<Record<string, readonly string[]>>>;
/** Every canonical event type the backend registry recognises. */
export declare const CANONICAL_EVENT_TYPES: ReadonlySet<string>;
/** True if `type` is a canonical registry event type. */
export declare function isCanonicalEventType(type: string): boolean;
