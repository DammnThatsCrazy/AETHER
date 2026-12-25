import { Sidebar } from './sidebar';
import { TopBar } from './top-bar';
import { useEffect, useState, type ReactNode } from 'react';
import { DemoTenantBanner, Icon } from '@aether/ui';
import { useKyberScope } from '@kyber/features/auth/hooks';
import { KyberSessionBanners } from '@kyber/features/auth';
import { useDemoSeedStatus } from '@kyber/features/demo-seed/use-demo-seed-status';

interface AppShellProps {
  readonly children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const { tenantId } = useKyberScope();
  const demoSeed = useDemoSeedStatus(tenantId);
  const showDemoBanner = demoSeed.data?.seeded === true && demoSeed.data.is_demo_tenant === true;

  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenuOpen(false); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [menuOpen]);

  return (
    <div className="flex h-screen overflow-hidden bg-surface-base">
      <Sidebar open={menuOpen} onNavigate={() => setMenuOpen(false)} />
      {menuOpen && <div className="fixed inset-0 z-30 bg-black/50 md:hidden" aria-hidden="true" onClick={() => setMenuOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <TopBar
          menu={
            <button
              type="button"
              className="aether-focus-visible p-1 text-text-secondary hover:text-text-primary md:hidden"
              aria-label="Open menu"
              aria-expanded={menuOpen}
              aria-controls="kyber-menu"
              onClick={() => setMenuOpen(true)}
            >
              <Icon name="menu" size="sm" decorative />
            </button>
          }
        />
        {/* Session state (step-up required, restricted, device, scope) on every page. */}
        <KyberSessionBanners />
        {showDemoBanner && (
          <DemoTenantBanner
            tenantName={demoSeed.data?.tenant_name}
            datasetVersion={demoSeed.data?.dataset_version}
          />
        )}
        <main className="flex-1 overflow-auto p-4">
          {children}
        </main>
      </div>
    </div>
  );
}
