import type { ConsentPurpose } from '../types';
/** Ordered device choices. Never derive grants from a restored consent snapshot. */
export declare class ReceiptSync {
    private key;
    private install;
    private pending;
    private active?;
    constructor(key: string, install: {
        endpoint: string;
        apiKey: string;
        siteId?: string;
        headers?: Record<string, string>;
    });
    private saved;
    private reconcile;
    get waiting(): boolean;
    record(anonymousId: string, purposes: ConsentPurpose[], granted: boolean): void;
    sync(): Promise<boolean>;
    private drain;
}
