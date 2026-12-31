import { lazy, Suspense } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { LoadingState } from '@aether/ui';
import { RequireAuth } from '@aether-app/features/auth';
import { AppShell, GlassPage } from '@aether-app/components/app-shell';
import { CallbackPage } from '@aether-app/pages/callback';
import { LoginPage } from '@aether-app/pages/login/login-page';
import { DataRetentionPage } from '@aether-app/pages/legal/data-retention-page';
import { AuthenticatedTenantLanding, TenantNotFound } from './tenant-landing';
import { ErrorBoundary } from './error-boundary';

const SignupPage = lazy(() => import('@aether-app/pages/signup/signup-page').then(m => ({ default: m.SignupPage })));
const UsersPage = lazy(() => import('@aether-app/pages/users').then(m => ({ default: m.UsersPage })));
const UserProfilePage = lazy(() => import('@aether-app/pages/user-profile').then(m => ({ default: m.UserProfilePage })));
const JourneyExplorerPage = lazy(() => import('@aether-app/pages/journey-explorer').then(m => ({ default: m.JourneyExplorerPage })));
const CampaignsPage = lazy(() => import('@aether-app/pages/campaigns').then(m => ({ default: m.CampaignsPage })));
const CampaignDetail360Page = lazy(() => import('@aether-app/pages/campaigns/campaign-360-page').then(m => ({ default: m.Campaign360Page })));
const CampaignRegistryPage = lazy(() => import('@aether-app/pages/campaigns/campaign-registry-page').then(m => ({ default: m.CampaignRegistryPage })));
const CampaignSourcesPage = lazy(() => import('@aether-app/pages/campaigns/campaign-sources-page').then(m => ({ default: m.CampaignSourcesPage })));
const MappingReviewPage = lazy(() => import('@aether-app/pages/campaigns/mapping-review-page').then(m => ({ default: m.MappingReviewPage })));
const CampaignQualityPage = lazy(() => import('@aether-app/pages/campaigns/campaign-quality-page').then(m => ({ default: m.CampaignQualityPage })));
const CustomCampaignPage = lazy(() => import('@aether-app/pages/campaigns/custom-campaign-page').then(m => ({ default: m.CustomCampaignPage })));
const Choice360Page = lazy(() => import('@aether-app/pages/choice360').then(m => ({ default: m.Choice360Page })));
const CaseFilesPage = lazy(() => import('@aether-app/pages/case-files').then(m => ({ default: m.CaseFilesPage })));
const CaseFilePage = lazy(() => import('@aether-app/pages/case-files').then(m => ({ default: m.CaseFilePage })));
const SharedCasePage = lazy(() => import('@aether-app/pages/case-files').then(m => ({ default: m.SharedCasePage })));
const AgentCityPage = lazy(() => import('@aether-app/pages/agent-city').then(m => ({ default: m.AgentCityPage })));
const ExplorePage = lazy(() => import('@aether-app/pages/explore').then(m => ({ default: m.ExplorePage })));
const ComparisonPage = lazy(() => import('@aether-app/pages/comparison').then(m => ({ default: m.ComparisonPage })));
const NoesisPage = lazy(() => import('@aether-app/pages/noesis').then(m => ({ default: m.NoesisPage })));
const SettingsPage = lazy(() => import('@aether-app/pages/settings/settings-page').then(m => ({ default: m.SettingsPage })));
const BillingPage = lazy(() => import('@aether-app/pages/billing/billing-page').then(m => ({ default: m.BillingPage })));
const UsagePlanPage = lazy(() => import('@aether-app/pages/usage-plan').then(m => ({ default: m.UsagePlanPage })));
const MePage = lazy(() => import('@aether-app/pages/me/me-page').then(m => ({ default: m.MePage })));
const NotificationCenterPage = lazy(() => import('@aether-app/pages/notifications/notification-center-page').then(m => ({ default: m.NotificationCenterPage })));
const GeoPage = lazy(() => import('@aether-app/pages/geo').then(m => ({ default: m.GeoPage })));
const SignalsPage = lazy(() => import('@aether-app/pages/signals').then(m => ({ default: m.SignalsPage })));
const RiskPage = lazy(() => import('@aether-app/pages/risk').then(m => ({ default: m.RiskPage })));
const PatternsPage = lazy(() => import('@aether-app/pages/patterns').then(m => ({ default: m.PatternsPage })));
const AiVisibilityPage = lazy(() => import('@aether-app/pages/ai-visibility').then(m => ({ default: m.AiVisibilityPage })));
const WorkEvidencePage = lazy(() => import('@aether-app/pages/work-evidence').then(m => ({ default: m.WorkEvidencePage })));
const AgentEconomicsPage = lazy(() => import('@aether-app/pages/agent-economics').then(m => ({ default: m.AgentEconomicsPage })));
const SyndicatesPage = lazy(() => import('@aether-app/pages/syndicates').then(m => ({ default: m.SyndicatesPage })));
const RelationshipsPage = lazy(() => import('@aether-app/pages/relationships').then(m => ({ default: m.RelationshipsPage })));
const CommunicationsPage = lazy(() => import('@aether-app/pages/communications').then(m => ({ default: m.CommunicationsPage })));
const CommunicationDetailPage = lazy(() => import('@aether-app/pages/communications').then(m => ({ default: m.CommunicationDetailPage })));
const JourneysPage = lazy(() => import('@aether-app/pages/journeys').then(m => ({ default: m.JourneysPage })));
const JourneyDetailPage = lazy(() => import('@aether-app/pages/journeys').then(m => ({ default: m.JourneyDetailPage })));
const EpisodesPage = lazy(() => import('@aether-app/pages/episodes').then(m => ({ default: m.EpisodesPage })));
const EpisodeDetailPage = lazy(() => import('@aether-app/pages/episodes').then(m => ({ default: m.EpisodeDetailPage })));
const OnboardingPage = lazy(() => import('@aether-app/pages/onboarding').then(m => ({ default: m.OnboardingPage })));
// Canonical workspace onboarding (Workspace → Sources → SDKs and keys → Graph),
// rendered full screen at /activation. It drives the same activation, connect
// plan, imports and readiness endpoints as the guided page below, which stays
// reachable at /activation/guided for the detailed per-step view.
const OnboardingFlow = lazy(() => import('@aether-app/pages/onboarding').then(m => ({ default: m.OnboardingFlow })));
const HomePage = lazy(() => import('@aether-app/pages/home/home-page').then(m => ({ default: m.HomePage })));
const ActivatePage = lazy(() => import('@aether-app/pages/activation/activate-page').then(m => ({ default: m.ActivatePage })));
const AuditExportsPage = lazy(() => import('@aether-app/pages/audit-exports').then(m => ({ default: m.AuditExportsPage })));
const ValueReviewPage = lazy(() => import('@aether-app/pages/value-review').then(m => ({ default: m.ValueReviewPage })));
const SecurityPage = lazy(() => import('@aether-app/pages/security').then(m => ({ default: m.SecurityPage })));
const SystemStatusPage = lazy(() => import('@aether-app/pages/system-status').then(m => ({ default: m.SystemStatusPage })));
const DataQualityPage = lazy(() => import('@aether-app/pages/data-quality').then(m => ({ default: m.DataQualityPage })));
const ConnectorsPage = lazy(() => import('@aether-app/pages/settings/integrations/connectors-page').then(m => ({ default: m.ConnectorsPage })));
const RewardDecisionsPage = lazy(() => import('@aether-app/pages/rewards').then(m => ({ default: m.RewardDecisionsPage })));
const RewardApprovalQueuePage = lazy(() => import('@aether-app/pages/rewards').then(m => ({ default: m.RewardApprovalQueuePage })));
const RewardRailSetupPage = lazy(() => import('@aether-app/pages/rewards').then(m => ({ default: m.RewardRailSetupPage })));
const CampaignBuilderPage = lazy(() => import('@aether-app/pages/rewards').then(m => ({ default: m.CampaignBuilderPage })));
const SuggestionsPage = lazy(() => import('@aether-app/pages/suggestions').then(m => ({ default: m.SuggestionsPage })));
const Cluster360Page = lazy(() => import('@aether-app/pages/cluster360').then(m => ({ default: m.Cluster360Page })));
const TradingPlatformsPage = lazy(() => import('@aether-app/pages/settings/integrations/trading-platforms').then(m => ({ default: m.TradingPlatformsPage })));
const FinancialAccountsPage = lazy(() => import('@aether-app/pages/settings/integrations/financial-accounts').then(m => ({ default: m.FinancialAccountsPage })));
const DeliveryHistoryPage = lazy(() => import('@aether-app/pages/settings/integrations/delivery-history').then(m => ({ default: m.DeliveryHistoryPage })));
const DeploymentsPage = lazy(() => import('@aether-app/pages/deployments').then(m => ({ default: m.DeploymentsPage })));
const DeploymentDetailPage = lazy(() => import('@aether-app/pages/deployments').then(m => ({ default: m.DeploymentDetailPage })));
const ImportsPage = lazy(() => import('@aether-app/pages/imports').then(m => ({ default: m.ImportsPage })));
const AgentSessionsPage = lazy(() => import('@aether-app/pages/imports').then(m => ({ default: m.AgentSessionsPage })));
const ImportDetailPage = lazy(() => import('@aether-app/pages/imports').then(m => ({ default: m.ImportDetailPage })));
const PaymentRailsPage = lazy(() => import('@aether-app/pages/payment-rails').then(m => ({ default: m.PaymentRailsPage })));
const AIEfficiencyPage = lazy(() => import('@aether-app/pages/ai-efficiency').then(m => ({ default: m.AIEfficiencyPage })));
const StablecoinsPage = lazy(() => import('@aether-app/pages/stablecoins').then(m => ({ default: m.StablecoinsPage })));
const StablecoinAssetPage = lazy(() => import('@aether-app/pages/stablecoins').then(m => ({ default: m.StablecoinAssetPage })));
const DerivativesPage = lazy(() => import('@aether-app/pages/derivatives').then(m => ({ default: m.DerivativesPage })));
const DerivativesAccountPage = lazy(() => import('@aether-app/pages/derivatives').then(m => ({ default: m.DerivativesAccountPage })));
const PropagationPage = lazy(() => import('@aether-app/pages/derivatives').then(m => ({ default: m.PropagationPage })));
const VenueOAuthReturnPage = lazy(() => import('@aether-app/pages/derivatives').then(m => ({ default: m.VenueOAuthReturnPage })));
const AgentAccessPage = lazy(() => import('@aether-app/pages/agent-access').then(m => ({ default: m.AgentAccessPage })));
const Agent360Page = lazy(() => import('@aether-app/pages/agent360').then(m => ({ default: m.Agent360Page })));
const AgentWorkPage = lazy(() => import('@aether-app/pages/agent-work').then(m => ({ default: m.AgentWorkPage })));
const ExecutionExplainPage = lazy(() => import('@aether-app/pages/executions').then(m => ({ default: m.ExecutionExplainPage })));
const InteropPage = lazy(() => import('@aether-app/pages/interop').then(m => ({ default: m.InteropPage })));
const InteropMessagePage = lazy(() => import('@aether-app/pages/interop').then(m => ({ default: m.InteropMessagePage })));
const TenantActivationDashboard = lazy(() => import('@aether-app/features/identity/TenantActivationDashboard').then(m => ({ default: m.TenantActivationDashboard })));
const IdentityReviewQueue = lazy(() => import('@aether-app/features/identity/IdentityReviewQueue').then(m => ({ default: m.IdentityReviewQueue })));

/**
 * Lazy page boundary. Pages not yet rebuilt to the new design are framed in
 * the shell's glass panel (`ae-legacy` neutralises their own full-page
 * background); rebuilt pages pass `frameless` and render their own frame.
 */
export function PageSuspense({ children, frameless = false }: { readonly children: React.ReactNode; readonly frameless?: boolean }) {
  const { pathname } = useLocation();
  const content = (
    <ErrorBoundary resetKey={pathname}>
      <Suspense fallback={<LoadingState lines={5} className="p-8" />}>
        {children}
      </Suspense>
    </ErrorBoundary>
  );
  return frameless ? content : <GlassPage className="ae-legacy">{content}</GlassPage>;
}

/**
 * Compatibility redirect that carries the query string + hash with it. Public
 * handoff URLs (e.g. /activate?experience=advertising_campaigns) and contextual
 * CTAs (/integrations?return=/campaigns/..) rely on those params surviving the
 * alias hop, so a plain <Navigate to> (which drops search) is never used here.
 */
export function RedirectPreservingQuery({ to }: { readonly to: string }) {
  const location = useLocation();
  return <Navigate to={`${to}${location.search}${location.hash}`} replace />;
}

export function AppRouter() {
  return (
    <Routes>
      {/* Auth callback — outside RequireAuth */}
      <Route path="/callback" element={<CallbackPage />} />

      {/* Public auth routes */}
      <Route path="/login" element={<LoginPage />} />
      {/* The public website's "Sign in" links to /app/signin. */}
      <Route path="/signin" element={<RedirectPreservingQuery to="/login" />} />
      <Route
        path="/signup"
        element={
          <PageSuspense frameless>
            <SignupPage />
          </PageSuspense>
        }
      />

      {/* Public legal pages */}
      <Route path="/legal/data-retention" element={<DataRetentionPage />} />

      {/* Workspace onboarding — authenticated, full screen (its own setup rail,
          no app sidebar). Signup/confirmation lands here via /onboarding. */}
      <Route
        path="/activation"
        element={
          <RequireAuth>
            <PageSuspense frameless>
              <OnboardingFlow />
            </PageSuspense>
          </RequireAuth>
        }
      />
      <Route path="/activate" element={<RedirectPreservingQuery to="/activation" />} />
      <Route path="/onboarding" element={<RedirectPreservingQuery to="/activation" />} />

      {/* All authenticated routes */}
      <Route
        path="*"
        element={
          <RequireAuth>
            <AppShell>
              <Routes>
                <Route path="/" element={<AuthenticatedTenantLanding />} />
                <Route path="/home" element={<PageSuspense frameless><HomePage /></PageSuspense>} />
                {/* Detailed guided activation (intent → recommended connect plan →
                    credentials/sync → classic first-value finish). */}
                <Route path="/activation/guided" element={<PageSuspense><ActivatePage /></PageSuspense>} />
                <Route path="/identity/activation" element={<PageSuspense><TenantActivationDashboard /></PageSuspense>} />
                <Route path="/identity/reviews" element={<PageSuspense><IdentityReviewQueue /></PageSuspense>} />
                <Route path="/users" element={<PageSuspense frameless><UsersPage /></PageSuspense>} />
                <Route path="/users/:id" element={<PageSuspense frameless><UserProfilePage /></PageSuspense>} />
                <Route path="/users/:profileId/journey" element={<PageSuspense><JourneyExplorerPage /></PageSuspense>} />
                <Route path="/campaigns" element={<PageSuspense frameless><CampaignsPage /></PageSuspense>} />
                <Route path="/campaigns/:id" element={<PageSuspense frameless><CampaignDetail360Page /></PageSuspense>} />
                {/* Campaign Intelligence */}
                <Route path="/campaign-intelligence" element={<PageSuspense frameless><CampaignsPage /></PageSuspense>} />
                <Route path="/campaign-intelligence/registry" element={<PageSuspense><CampaignRegistryPage /></PageSuspense>} />
                <Route path="/campaign-intelligence/sources" element={<PageSuspense><CampaignSourcesPage /></PageSuspense>} />
                <Route path="/campaign-intelligence/mapping-review" element={<PageSuspense><MappingReviewPage /></PageSuspense>} />
                <Route path="/campaign-intelligence/quality" element={<PageSuspense><CampaignQualityPage /></PageSuspense>} />
                <Route path="/campaign-intelligence/campaigns/new" element={<PageSuspense><CustomCampaignPage /></PageSuspense>} />
                <Route path="/explore" element={<PageSuspense><ExplorePage /></PageSuspense>} />
                <Route path="/choice360/:decisionRef" element={<PageSuspense><Choice360Page /></PageSuspense>} />
                <Route path="/case-files" element={<PageSuspense><CaseFilesPage /></PageSuspense>} />
                <Route path="/case-files/:fileRef" element={<PageSuspense><CaseFilePage /></PageSuspense>} />
                <Route path="/shared-case/:releaseRef" element={<PageSuspense><SharedCasePage /></PageSuspense>} />
                <Route path="/agent-city" element={<PageSuspense><AgentCityPage /></PageSuspense>} />
                {/* Legacy graph URLs remain shareable, but Explore owns the workspace. */}
                <Route path="/graph" element={<RedirectPreservingQuery to="/explore" />} />
                <Route path="/compare" element={<PageSuspense><ComparisonPage /></PageSuspense>} />
                <Route path="/noesis" element={<PageSuspense><NoesisPage /></PageSuspense>} />
                {/* Nested Settings shell (WS-1): /settings stays the API Keys index;
                    each area is a /settings/* section rendered by the shell. */}
                <Route path="/settings" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/integrations" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/sdk-fleet" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/notifications" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/data-exchange" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/notification-preferences" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/webhooks" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/agents" element={<PageSuspense><SettingsPage /></PageSuspense>} />
                <Route path="/settings/integrations/connectors" element={<PageSuspense><ConnectorsPage /></PageSuspense>} />
                <Route path="/settings/integrations/financial-accounts" element={<PageSuspense><FinancialAccountsPage /></PageSuspense>} />
                <Route path="/settings/integrations/trading-platforms" element={<PageSuspense><TradingPlatformsPage /></PageSuspense>} />
                <Route path="/notifications" element={<PageSuspense><NotificationCenterPage /></PageSuspense>} />
                <Route path="/onboarding/implementation" element={<PageSuspense><OnboardingPage /></PageSuspense>} />
                <Route path="/billing" element={<PageSuspense><BillingPage /></PageSuspense>} />
                <Route path="/usage-plan" element={<PageSuspense><UsagePlanPage /></PageSuspense>} />
                <Route path="/me" element={<PageSuspense><MePage /></PageSuspense>} />
                <Route path="/geo" element={<PageSuspense frameless><GeoPage /></PageSuspense>} />
                <Route path="/signals" element={<PageSuspense frameless><SignalsPage /></PageSuspense>} />
                <Route path="/risk" element={<PageSuspense frameless><RiskPage /></PageSuspense>} />
                <Route path="/patterns" element={<PageSuspense><PatternsPage /></PageSuspense>} />
                <Route path="/ai-visibility" element={<PageSuspense><AiVisibilityPage /></PageSuspense>} />
                <Route path="/work-evidence" element={<PageSuspense><WorkEvidencePage /></PageSuspense>} />
                <Route path="/agent-economics" element={<PageSuspense><AgentEconomicsPage /></PageSuspense>} />
                <Route path="/syndicates" element={<PageSuspense frameless><SyndicatesPage /></PageSuspense>} />
                <Route path="/syndicates/:syndicateId" element={<PageSuspense frameless><SyndicatesPage /></PageSuspense>} />
                <Route path="/relationships" element={<PageSuspense frameless><RelationshipsPage /></PageSuspense>} />
                <Route path="/relationships/:entityId" element={<PageSuspense frameless><RelationshipsPage /></PageSuspense>} />
                <Route path="/communications" element={<PageSuspense frameless><CommunicationsPage /></PageSuspense>} />
                <Route path="/communications/:campaignId/:messageId" element={<PageSuspense frameless><CommunicationDetailPage /></PageSuspense>} />
                <Route path="/journeys" element={<PageSuspense frameless><JourneysPage /></PageSuspense>} />
                <Route path="/journeys/:profileId" element={<PageSuspense frameless><JourneyDetailPage /></PageSuspense>} />
                <Route path="/episodes" element={<PageSuspense frameless><EpisodesPage /></PageSuspense>} />
                <Route path="/episodes/:profileId/:episodeId" element={<PageSuspense frameless><EpisodeDetailPage /></PageSuspense>} />
                <Route path="/geo/:level/:geoId" element={<PageSuspense frameless><GeoPage /></PageSuspense>} />
                <Route path="/audit-exports" element={<PageSuspense><AuditExportsPage /></PageSuspense>} />
                <Route path="/value-review" element={<PageSuspense><ValueReviewPage /></PageSuspense>} />
                <Route path="/security" element={<PageSuspense><SecurityPage /></PageSuspense>} />
                <Route path="/system-status" element={<PageSuspense><SystemStatusPage /></PageSuspense>} />
                <Route path="/data-quality" element={<PageSuspense><DataQualityPage /></PageSuspense>} />
                {/* Compatibility: /integrations moved to Settings → Integrations (WS-1). */}
                <Route path="/integrations" element={<RedirectPreservingQuery to="/settings/integrations" />} />
                <Route path="/rewards" element={<PageSuspense><RewardDecisionsPage /></PageSuspense>} />
                <Route path="/rewards/decisions" element={<PageSuspense><RewardDecisionsPage /></PageSuspense>} />
                <Route path="/rewards/approval-queue" element={<PageSuspense><RewardApprovalQueuePage /></PageSuspense>} />
                <Route path="/rewards/rails" element={<PageSuspense><RewardRailSetupPage /></PageSuspense>} />
                <Route path="/rewards/campaigns/new" element={<PageSuspense><CampaignBuilderPage /></PageSuspense>} />
                <Route path="/suggestions" element={<PageSuspense><SuggestionsPage /></PageSuspense>} />
                <Route path="/clusters/:clusterId" element={<PageSuspense><Cluster360Page /></PageSuspense>} />
                <Route path="/delivery" element={<PageSuspense><DeliveryHistoryPage /></PageSuspense>} />
                <Route path="/deployments" element={<PageSuspense><DeploymentsPage /></PageSuspense>} />
                <Route path="/deployments/:id" element={<PageSuspense><DeploymentDetailPage /></PageSuspense>} />
                <Route path="/imports" element={<PageSuspense><ImportsPage /></PageSuspense>} />
                <Route path="/imports/agent-sessions" element={<PageSuspense><AgentSessionsPage /></PageSuspense>} />
                <Route path="/imports/:id" element={<PageSuspense><ImportDetailPage /></PageSuspense>} />
                <Route path="/payment-rails" element={<PageSuspense><PaymentRailsPage /></PageSuspense>} />
                <Route path="/ai-efficiency" element={<PageSuspense><AIEfficiencyPage /></PageSuspense>} />
                <Route path="/stablecoins" element={<PageSuspense><StablecoinsPage /></PageSuspense>} />
                <Route path="/stablecoins/:assetId" element={<PageSuspense><StablecoinAssetPage /></PageSuspense>} />
                <Route path="/derivatives" element={<PageSuspense><DerivativesPage /></PageSuspense>} />
                <Route path="/derivatives/accounts/:accountId" element={<PageSuspense><DerivativesAccountPage /></PageSuspense>} />
                <Route path="/derivatives/propagation" element={<PageSuspense><PropagationPage /></PageSuspense>} />
                <Route path="/derivatives/oauth/return" element={<PageSuspense><VenueOAuthReturnPage /></PageSuspense>} />
                <Route path="/agent-access" element={<PageSuspense><AgentAccessPage /></PageSuspense>} />
                <Route path="/agents/:agentId" element={<PageSuspense><Agent360Page /></PageSuspense>} />
                <Route path="/agent-work" element={<PageSuspense><AgentWorkPage /></PageSuspense>} />
                <Route path="/executions/:actionId" element={<PageSuspense><ExecutionExplainPage /></PageSuspense>} />
                <Route path="/interoperability" element={<PageSuspense><InteropPage /></PageSuspense>} />
                <Route path="/interoperability/messages/:messageId" element={<PageSuspense><InteropMessagePage /></PageSuspense>} />
                <Route path="*" element={<TenantNotFound />} />
              </Routes>
            </AppShell>
          </RequireAuth>
        }
      />
    </Routes>
  );
}
