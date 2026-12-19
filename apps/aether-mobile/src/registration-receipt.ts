/**
 * Device registration and sign-out (Workstream E, T05 and T06).
 *
 * `registerThisDevice` registers the installation and stores its receipt, so the
 * continuation helpers resolve deep links against this phone even when the
 * person has another. `signOut` purges the scoped projection cache, the receipt
 * and the session token together.
 */
import { Platform } from 'react-native';
import { purgeDeviceSession, registerAndRemember, type RegistrationResult } from '@aether/mobile-core';

import { auth, client, config, secureStore } from './client';
import { currentScopedCache } from './cache';

const BUNDLE_ID = process.env.EXPO_PUBLIC_BUNDLE_ID ?? 'com.aether.mobile';

export async function registerThisDevice(): Promise<RegistrationResult> {
  const platform = Platform.OS === 'ios' || Platform.OS === 'android' ? Platform.OS : 'web';
  return registerAndRemember(client, secureStore, {
    platform,
    bundle_id: BUNDLE_ID,
    environment: config.environment,
  });
}

export async function signOut(): Promise<void> {
  const cache = await currentScopedCache();
  await purgeDeviceSession(secureStore, { caches: cache ? [cache] : [], auth });
}
