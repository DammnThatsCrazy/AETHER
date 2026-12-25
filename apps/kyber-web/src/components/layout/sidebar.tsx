import { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { cn } from '@kyber/lib/utils';
import { isFeatureEnabled } from '@kyber/lib/featureFlags';
import { useKyberCapabilities } from '@kyber/features/auth/hooks';
import {
  KyberLockup,
  NavigationIcon,
  resolveDestinationAvailability,
  useBuildInfo,
  useCapabilities,
  type NavigationIconProps,
  type CapabilityRequirement,
} from '@aether/ui';

type EnvFlag = Parameters<typeof isFeatureEnabled>[0];
type NavigationDestination = NavigationIconProps['destination'];

/** Fleet → Tenant → Platform, with go-to-market tools in their own area. */
export type KyberWorkspace = 'fleet' | 'tenant' | 'platform' | 'business';

export const KYBER_WORKSPACES: readonly { readonly id: KyberWorkspace; readonly label: string; readonly question: string }[] = [
  { id: 'fleet', label: 'Fleet', question: 'How is every customer doing, and where do I look first?' },
  { id: 'tenant', label: 'Tenant', question: 'What does this customer have going on?' },
  { id: 'platform', label: 'Platform', question: 'Is the machinery every tenant depends on healthy?' },
  { id: 'business', label: 'Business', question: 'Go-to-market tools' },
];

interface NavItem {
  readonly path: string;
  /** Plain language: named by what an operator is trying to do. */
  readonly label: string;
  readonly workspace: KyberWorkspace;
  readonly section: string;
  /** Shared semantic taxonomy; visual geometry lives only in @aether/ui. */
  readonly destination: NavigationDestination;
  /** Backend capability this destination requires (domain excluded / flag off → hidden). */
  readonly requirement?: CapabilityRequirement;
  /** Role templates the page's routes admit, where they admit by role. Hides a dead end; the server decides. */
  readonly roles?: readonly string[];
  /** Capability the page's routes ask for. */
  readonly capability?: string;
  /** Frontend-only feature flag (no backend capability mapping). */
  readonly envFlag?: EnvFlag;
}

/** The roles that hold the `admin` permission (`access/roles.py`: `olympus_admin`). */
const ADMIN = ['founder_operator', 'emergency_root'] as const;

export const KYBER_NAV_ITEMS: readonly NavItem[] = [
  { path: '/mission',         label: 'Fleet health',         workspace: 'fleet', section: 'Overview', destination: 'kyber-mission' },
  // Kyber's own operating plane. Deliberately carries no `requirement`:
  // CapabilityRequirement expresses `{ domain }` or `{ flag }`, and the real
  // gate on all four is a backend capability string plus — for the tenant
  // surfaces — an active, purpose-bound access scope that is per tenant and
  // therefore unknowable at nav time. Inventing a domain to hide the entry
  // would be a guess dressed as a permission; each page renders its own
  // forbidden state from what the backend actually returns instead. Routing is
  // not a grant.
  { path: '/kyber-graph',     label: 'Combined graph',     workspace: 'fleet', section: 'Combined graph', destination: 'kyber-graph' },
  { path: '/tenant-mirror',   label: 'See it as they do',   workspace: 'tenant', section: 'See it as they do', destination: 'kyber-tenant-mirror' },
  { path: '/kyber-exceptions', label: 'Stuck data',     workspace: 'fleet', section: 'Waiting on you', destination: 'kyber-exceptions' },
  { path: '/kyber-commands',  label: 'Fix it',        workspace: 'tenant', section: 'Fix it', destination: 'kyber-commands' },
  { path: '/live',            label: 'Live',            workspace: 'fleet', section: 'Overview', destination: 'kyber-live' },
  { path: '/command',         label: 'Command',         workspace: 'fleet', section: 'Overview', destination: 'kyber-command' },
  { path: '/review',          label: 'Waiting on you',          workspace: 'fleet', section: 'Waiting on you', destination: 'kyber-review' },
  // Reuses the review icon.
  { path: '/platform-agent',  label: 'Platform agent', workspace: 'fleet', section: 'Waiting on you', destination: 'kyber-review', capability: 'kyber.agent.manage' },
  { path: '/entities',        label: 'Entities',        workspace: 'fleet', section: 'Combined graph', destination: 'kyber-entities' },
  { path: '/noesis',          label: 'Noesis',          workspace: 'fleet', section: 'Combined graph', destination: 'kyber-noesis' },
  { path: '/tenants',         label: 'Tenants',         workspace: 'fleet', section: 'Customers', destination: 'kyber-tenants' },
  { path: '/imports',         label: 'Import Engine',   workspace: 'fleet', section: 'Customers', destination: 'kyber-imports' },
  { path: '/implementation', label: 'Implementation',   workspace: 'fleet', section: 'Customers', destination: 'kyber-implementation', roles: ADMIN },
  { path: '/investigations',  label: 'Investigations',  workspace: 'fleet', section: 'Waiting on you', destination: 'kyber-investigations' },
  { path: '/cis',             label: 'CIS',             workspace: 'platform', section: 'Pipeline', destination: 'kyber-cis' },
  { path: '/packages',        label: 'Packages',        workspace: 'platform', section: 'Pipeline', destination: 'kyber-packages', roles: ADMIN },
  { path: '/deployment-readiness', label: 'Deployment Review', workspace: 'platform', section: 'Security and reliability', destination: 'kyber-deployment-readiness', roles: ADMIN },
  { path: '/reliability',     label: 'Reliability',     workspace: 'platform', section: 'Security and reliability', destination: 'kyber-reliability' },
  { path: '/graph-history',   label: 'Graph History',   workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-graph-history' },
  { path: '/journey-health',  label: 'Journey Health',  workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-journey-health', roles: ADMIN },
  { path: '/intelligence-quality', label: 'Intel Quality', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-intelligence-quality' },
  { path: '/intelligence/suggestions', label: 'Suggestions', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-suggestions', requirement: { flag: 'suggestions_enabled' } },
  { path: '/intelligence/semantic-review', label: 'Semantic Ops', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-semantic-ops' },
  // Reuses the investigations icon taxonomy (no new brand destination). Gated on the
  // backend AETHER_PATTERN_DISCOVERY_ENABLED capability; the routes are the real grant.
  { path: '/intelligence/patterns', label: 'Pattern Discovery', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-investigations', requirement: { flag: 'pattern_discovery_enabled' } },
  { path: '/measurement/traffic-intelligence', label: 'Traffic Intel', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-traffic-intelligence' },
  // Operator-gated by the backend; reuses the connectors icon taxonomy.
  { path: '/system-sources', label: 'System Sources', workspace: 'platform', section: 'Providers and sources', destination: 'kyber-connectors' },
  { path: '/connectors', label: 'Connectors', workspace: 'platform', section: 'Providers and sources', destination: 'kyber-connectors', requirement: { flag: 'connectors_enabled' } },
  { path: '/agent-lineage', label: 'Agent Lineage', workspace: 'tenant', section: 'Agents', destination: 'kyber-agent-lineage', envFlag: 'enableExternalAgentTelemetry' },
  { path: '/agent-telemetry', label: 'Agent Telemetry', workspace: 'tenant', section: 'Agents', destination: 'kyber-agent-telemetry', roles: ADMIN, envFlag: 'enableExternalAgentTelemetry' },
  { path: '/payment-rails', label: 'Payment Rails', workspace: 'platform', section: 'Providers and sources', destination: 'kyber-payment-rails', requirement: { domain: 'payments' }, envFlag: 'enablePaymentRails' },
  { path: '/ai-efficiency', label: 'AI Efficiency', workspace: 'platform', section: 'Models', destination: 'kyber-ai-efficiency', requirement: { domain: 'economic' }, envFlag: 'enableAiEfficiency' },
  { path: '/targeting', label: 'Targeting', workspace: 'platform', section: 'Intelligence quality', destination: 'kyber-targeting', envFlag: 'enableTargetingIntelligence' },
  // Provider Runtime reuses the 'kyber-connectors' icon taxonomy — adding a brand
  // destination for it would touch packages/ui/brand (out of scope). Frontend-only
  // flag mirrors the backend KYBER_PROVIDER_RUNTIME_UI_ENABLED; the admin
  // provider-connections routes it reads mount when EITHER that flag OR
  // KYBER_PROVIDER_RUNTIME_HEALTH_ENABLED is set.
  { path: '/provider-connections', label: 'Provider Runtime', workspace: 'platform', section: 'Providers and sources', destination: 'kyber-connectors', envFlag: 'enableProviderRuntime' },
  // Model-runtime control-plane admin surfaces (ADR-008 D8/D9). Frontend-only
  // flag mirrors the Aether harness surface (enableModelHarness, default OFF);
  // the backend /v1/model-runtime/* endpoints are the real grant gate. Icon
  // taxonomy reuses existing kyber destinations — adding brand destinations
  // would touch packages/ui/brand (out of scope), same as Provider Runtime.
  { path: '/model-runtime/registry', label: 'Model Registry', workspace: 'platform', section: 'Models', destination: 'kyber-packages', envFlag: 'enableModelHarness' },
  { path: '/model-runtime/health', label: 'Model Health', workspace: 'platform', section: 'Models', destination: 'kyber-reliability', envFlag: 'enableModelHarness' },
  { path: '/model-runtime/entitlements', label: 'What they can use', workspace: 'platform', section: 'Models', destination: 'kyber-tenants', envFlag: 'enableModelHarness' },
  { path: '/model-runtime/usage', label: 'Model Usage', workspace: 'platform', section: 'Models', destination: 'kyber-ai-efficiency', envFlag: 'enableModelHarness' },
  { path: '/model-runtime/traces', label: 'Model Traces', workspace: 'platform', section: 'Models', destination: 'kyber-flow-trace', envFlag: 'enableModelHarness' },
  // Ingestion control plane (WS-E, blueprint Gate G). Frontend-only flag mirrors
  // the backend AETHER_INGESTION_OBSERVABILITY_ENABLED (default OFF); the
  // /v1/kyber/ingest/observability + /v1/kyber/ingest/replay endpoints are the
  // real grant gate. Icon taxonomy reuses the reliability destination.
  { path: '/ingestion-ops', label: 'Data coming in', workspace: 'platform', section: 'Pipeline', destination: 'kyber-reliability', envFlag: 'enableIngestionOps' },
  { path: '/dune-feeder', label: 'Dune Feeder', workspace: 'platform', section: 'Providers and sources', destination: 'kyber-dune-feeder', roles: ADMIN },
  { path: '/revops',          label: 'RevOps',          workspace: 'business', section: 'Go to market', destination: 'kyber-revops', roles: ADMIN },
  { path: '/sales-readiness', label: 'Sales Ready',     workspace: 'business', section: 'Go to market', destination: 'kyber-sales-readiness', roles: ADMIN },
  { path: '/pricing-architecture', label: 'Pricing',    workspace: 'business', section: 'Go to market', destination: 'kyber-pricing', roles: ADMIN },
  { path: '/gtm-materials', label: 'GTM Materials',     workspace: 'business', section: 'Go to market', destination: 'kyber-gtm-materials', roles: ADMIN },
  { path: '/buyer-personas', label: 'Personas',         workspace: 'business', section: 'Go to market', destination: 'kyber-personas', roles: ADMIN },
  { path: '/roi-calculators', label: 'ROI Calcs',       workspace: 'business', section: 'Go to market', destination: 'kyber-roi-calculators', roles: ADMIN },
  { path: '/fraud-networks',  label: 'Fraud Networks',  workspace: 'tenant', section: 'Risk', destination: 'kyber-fraud-networks' },
  { path: '/fraud-networks/flow-trace', label: 'Flow Trace', workspace: 'tenant', section: 'Risk', destination: 'kyber-flow-trace' },
  // Risk/Fraud 360 operator convergence surfaces. These carry no `envFlag`: the
  // plane gate is the backend AETHER_RISK360_ENABLED / AETHER_FRAUD360_ENABLED
  // env flags (default OFF), which is not a frontend capability or flag — each
  // page renders its own honest "plane not enabled / no projection" state from
  // what the backend returns, so routing is never a grant. Icon taxonomy reuses
  // existing kyber destinations (kyber-risk-360/kyber-fraud-360 are not in
  // @olympus/brand; packages/ui/brand is out of scope) — same as Provider Runtime.
  { path: '/fraud-networks/risk-360', label: 'Risk 360', workspace: 'tenant', section: 'Risk', destination: 'kyber-reliability' },
  { path: '/fraud-networks/fraud-360', label: 'Fraud 360', workspace: 'tenant', section: 'Risk', destination: 'kyber-fraud-networks' },
  { path: '/security',        label: 'Security',        workspace: 'platform', section: 'Security and reliability', destination: 'kyber-security' },
  { path: '/diagnostics',     label: 'Diagnostics',     workspace: 'platform', section: 'Security and reliability', destination: 'kyber-diagnostics' },
  { path: '/lab',             label: 'Lab',             workspace: 'platform', section: 'Security and reliability', destination: 'kyber-lab' },
];

/** Visible items grouped workspace → section, in navigation order. */
export function groupNavItems(items: readonly NavItem[]) {
  return KYBER_WORKSPACES.map(workspace => {
    const sections: { readonly name: string; readonly items: NavItem[] }[] = [];
    for (const item of items) {
      if (item.workspace !== workspace.id) continue;
      let section = sections.find(candidate => candidate.name === item.section);
      if (!section) {
        section = { name: item.section, items: [] };
        sections.push(section);
      }
      section.items.push(item);
    }
    return { ...workspace, sections };
  }).filter(group => group.sections.length > 0);
}

interface SidebarProps {
  /** On a phone the menu is hidden until opened. */
  readonly open?: boolean;
  readonly onNavigate?: () => void;
}

export function Sidebar({ open: shown = false, onNavigate }: SidebarProps) {
  const { roleTemplateIds, capabilities: granted } = useKyberCapabilities();
  const { capabilities } = useCapabilities();
  const build = useBuildInfo();
  const { pathname } = useLocation();

  const items = KYBER_NAV_ITEMS.filter(item => {
    // Frontend-only flags gate first (no backend capability signal for these).
    if (item.envFlag && !isFeatureEnabled(item.envFlag)) return false;
    if (item.roles && !item.roles.some(role => roleTemplateIds.includes(role))) return false;
    if (item.capability && !granted.includes(item.capability)) return false;
    // Then the backend capability contract: hide excluded domains / off flags.
    return resolveDestinationAvailability(capabilities, item.requirement) === 'available';
  });
  const groups = groupNavItems(items);
  const activeWorkspace = items.find(item => pathname === item.path || pathname.startsWith(`${item.path}/`))?.workspace;
  const [closed, setClosed] = useState<ReadonlySet<KyberWorkspace>>(() => new Set(['business']));

  const toggle = (id: KyberWorkspace) =>
    setClosed(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <nav
      id="kyber-menu"
      className={cn(
        'w-56 shrink-0 flex-col border-r border-border-default bg-surface-sunken md:static md:flex',
        shown ? 'fixed inset-y-0 left-0 z-40 flex' : 'hidden',
      )}
      aria-label="Main navigation"
    >
      <div className="flex min-w-0 items-center gap-2 px-4 py-3 border-b border-border-default">
        <KyberLockup variant="responsive" size={24} className="min-w-0 flex-1" />
        <span className="text-[10px] text-text-muted font-mono">v{build?.version ?? 'dev'}</span>
      </div>
      <div className="flex-1 overflow-auto py-2">
        {groups.map(group => {
          // The workspace holding the current page is always open.
          const open = group.id === activeWorkspace || !closed.has(group.id);
          return (
            <div key={group.id} className="pb-1" data-testid={`kyber-workspace-${group.id}`}>
              <button
                type="button"
                onClick={() => toggle(group.id)}
                aria-expanded={open}
                title={group.question}
                className="aether-focus-visible flex w-full items-center justify-between px-4 pb-1 pt-3 text-[10px] font-semibold uppercase tracking-[0.08em] text-text-muted transition-colors hover:text-text-primary"
              >
                <span>{group.label}</span>
                <span aria-hidden="true" className={cn('transition-transform', open ? 'rotate-90' : '')}>›</span>
              </button>
              {open
                ? group.sections.map(section => (
                    <div key={section.name} className="pb-1">
                      {section.items.length > 1 || section.items[0]?.label !== section.name ? (
                        <div className="px-4 pb-0.5 pt-1.5 text-[10px] text-text-muted">{section.name}</div>
                      ) : null}
                      {section.items.map(item => (
                        <NavLink
                          key={item.path}
                          to={item.path}
                          onClick={onNavigate}
                          end={item.path === '/fraud-networks'}
                          className={({ isActive }) =>
                            cn(
                              'flex items-center gap-3 px-4 py-1.5 text-xs font-medium transition-colors',
                              isActive
                                ? 'text-accent bg-accent/10 border-r-2 border-accent'
                                : 'text-text-secondary hover:text-text-primary hover:bg-surface-raised',
                            )
                          }
                        >
                          <NavigationIcon destination={item.destination} decorative size="sm" className="w-5 text-center" />
                          <span>{item.label}</span>
                        </NavLink>
                      ))}
                    </div>
                  ))
                : null}
            </div>
          );
        })}
      </div>
      <div className="border-t border-border-default px-4 py-3">
        <div className="text-[10px] text-text-muted font-mono">Aether Internal</div>
        {build ? (
          <div className="text-[9px] text-text-muted font-mono mt-1">
            {build.gitSha.slice(0, 7)} · {build.profile}
          </div>
        ) : null}
      </div>
    </nav>
  );
}
