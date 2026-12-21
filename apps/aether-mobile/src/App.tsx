/**
 * Aether Mobile root — typed navigator wiring the five M3b feature screens
 * (Today / Copilot / Explore / Alerts / Account).
 *
 * Navigation uses `createNavigator<AppRoutes>()` from `@aether/mobile-ui`: the app
 * holds the active tab, pushes typed routes through the navigator, and renders the
 * matching screen inside the shared `Screen` shell. All screens are read-only
 * (M2 "no offline mutation" invariant); M6 adds governed actions.
 */
import React, { useState } from 'react';
import { SafeAreaView, StyleSheet, View } from 'react-native';

import { theme } from '@aether/mobile-ui';

import { TabBar } from './components/TabBar';
import { navigate } from './navigator';
import type { AppTab, PushedRoute } from './routes';
import AccountScreen from './screens/AccountScreen';
import AlertsScreen from './screens/AlertsScreen';
import CopilotScreen from './screens/CopilotScreen';
import DevicesScreen from './screens/DevicesScreen';
import ExecutionExplainScreen from './screens/ExecutionExplainScreen';
import ExploreScreen from './screens/ExploreScreen';
import TodayScreen from './screens/TodayScreen';

export default function App(): React.JSX.Element {
  const [tab, setTab] = useState<AppTab>('Today');
  const [pushed, setPushed] = useState<PushedRoute | null>(null);

  const selectTab = (next: AppTab): void => {
    setTab(next);
    setPushed(null);
    // Keep the typed navigator in sync — root tabs are pushed routes, so deep-link
    // / goBack semantics stay coherent with the registry in `packages/ui/mobile`.
    navigate(next);
  };

  return (
    <SafeAreaView style={styles.root}>
      <View style={styles.body}>
        {pushed?.name === 'Devices' && <DevicesScreen />}
        {pushed?.name === 'ExecutionExplain' && <ExecutionExplainScreen actionId={pushed.actionId} run={pushed.run} />}
        {pushed === null && tab === 'Today' && <TodayScreen />}
        {pushed === null && tab === 'Copilot' && <CopilotScreen />}
        {pushed === null && tab === 'Explore' && <ExploreScreen />}
        {pushed === null && tab === 'Alerts' && <AlertsScreen />}
        {pushed === null && tab === 'Account' && (
          <AccountScreen onOpenDevices={() => setPushed({ name: 'Devices' })} />
        )}
      </View>
      <TabBar active={tab} onSelect={selectTab} />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: theme.colors.background },
  body: { flex: 1 },
});
