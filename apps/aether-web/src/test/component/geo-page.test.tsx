import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { ThemeProvider } from '@aether/ui';
import { GeoPage } from '@aether-app/pages/geo/geo-page';

const state = vi.hoisted(() => ({
  summary: {} as Record<string, unknown>,
  entities: {} as Record<string, unknown>,
}));

vi.mock('@aether-app/features/geo/use-geo', () => ({
  useGeoSummary: () => state.summary,
  useGeoEntities: () => state.entities,
}));

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname}</div>;
}

function renderPage(path = '/geo') {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/agents/:agentId" element={<Where />} />
          <Route path="/geo" element={<><GeoPage /><Where /></>} />
          <Route path="/geo/:level/:geoId" element={<><GeoPage /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );
}

const settled = (data: unknown) => ({ data, isLoading: false, error: null, refetch: vi.fn() });

describe('Geography dot map and location insights', () => {
  beforeEach(() => {
    state.summary = settled({
      geo_name: 'Global',
      entity_count: 100,
      avg_edges_per_entity: 2,
      conversion_rate: 0.1,
      anomaly_flags: 1,
      tier_distribution: { gold: 30, silver: 70 },
      computed_at: null,
      children: [
        { geo_id: 'us', geo_name: 'United States', entity_count: 60, conversion_rate: 0.12, anomaly_flags: 1 },
        { geo_id: 'gb', geo_name: 'United Kingdom', entity_count: 30, conversion_rate: 0.08, anomaly_flags: 0 },
        { geo_id: 'zz-unknown', geo_name: 'Unmapped region', entity_count: 10, conversion_rate: null, anomaly_flags: 0 },
      ],
    });
    state.entities = settled({ entities: [], total: 0 });
  });

  it('plots summary children on the dot map and lists unplaceable ones honestly', () => {
    renderPage();
    const map = screen.getByTestId('geo-dot-map');
    expect(within(map).getByRole('button', { name: 'United States: 60' })).toBeInTheDocument();
    expect(within(map).getByRole('button', { name: 'United Kingdom: 30' })).toBeInTheDocument();
    expect(screen.getByText(/1 region without a map position is listed alongside/)).toBeInTheDocument();
    const drill = screen.getByTestId('geo-drill');
    expect(within(drill).getByText('60.0% · 60')).toBeInTheDocument();
    expect(within(screen.getByTestId('geo-current')).getByText('gold')).toBeInTheDocument();
  });

  it('switches the lens and drills into a country', async () => {
    renderPage();
    await userEvent.click(screen.getByRole('tab', { name: 'Conversion' }));
    expect(within(screen.getByTestId('geo-drill')).getByText('12.0%')).toBeInTheDocument();
    await userEvent.click(within(screen.getByTestId('geo-drill')).getByRole('button', { name: /United States/ }));
    expect(screen.getByTestId('where')).toHaveTextContent('/geo/country/us');
  });

  it('shares are of the distinct people, and overlap is said, not hidden', () => {
    state.summary = settled({
      geo_name: 'Global', entity_count: 100, tier_distribution: {}, computed_at: null,
      conversion_rate: null, anomaly_flags: null, avg_edges_per_entity: null,
      roles: ['billing_address', 'observed_presence'], roles_mixed: true, subjects_in_multiple_children: 20,
      unavailable_metrics: { conversion_rate: 'not_computed_for_places', anomaly_flags: 'not_evaluated_for_places' },
      children: [
        { geo_id: 'us', geo_name: 'United States', geo_level: 'country', entity_count: 70, conversion_rate: null, anomaly_flags: null },
        { geo_id: 'gb', geo_name: 'United Kingdom', geo_level: 'country', entity_count: 50, conversion_rate: null, anomaly_flags: null },
      ],
    });
    renderPage();
    const drill = screen.getByTestId('geo-drill');
    // 70 of 100 distinct people, not 70 of the 120 bucket total.
    expect(within(drill).getByText('70.0% · 70')).toBeInTheDocument();
    expect(screen.getByTestId('geo-overlap-note')).toHaveTextContent('20 have a location in more than one place');
    const current = screen.getByTestId('geo-current');
    expect(within(current).getByText('Not evaluated')).toBeInTheDocument();
    expect(within(current).getByText('Not measured')).toBeInTheDocument();
    expect(screen.getByTestId('geo-measure-note')).toHaveTextContent('combine these kinds of location: billing address, observed presence');
    expect(screen.getByTestId('geo-measure-note')).toHaveTextContent('does not mean the person is there now');
  });

  it('drills a metro child to the metro level and a city child to the city level', async () => {
    state.summary = settled({
      geo_name: 'Florida', entity_count: 40, tier_distribution: {}, computed_at: null,
      conversion_rate: null, anomaly_flags: null, avg_edges_per_entity: null,
      children: [
        { geo_id: 'geo:metro:US:miami', geo_name: 'Miami metro', geo_level: 'metro', entity_count: 20, conversion_rate: null, anomaly_flags: null },
        { geo_id: 'geo:city:US-FL:tampa', geo_name: 'Tampa', geo_level: 'city', entity_count: 20, conversion_rate: null, anomaly_flags: null },
      ],
    });
    renderPage('/geo/state/geo%3Aadmin_region%3AUS-FL');
    expect(within(screen.getByTestId('geo-drill')).getByText('Drill: Metro area and City')).toBeInTheDocument();
    await userEvent.click(within(screen.getByTestId('geo-drill')).getByRole('button', { name: /Tampa/ }));
    expect(screen.getByTestId('where')).toHaveTextContent('/geo/city/geo%3Acity%3AUS-FL%3Atampa');
  });

  it.each(['continent', 'subregion', 'admin_subregion'])('opens the evidenced %s level', async level => {
    state.summary = settled({
      entity_count: 20,
      children: [{ geo_id: 'place', geo_name: 'Example region', geo_level: level, entity_count: 20 }],
    });
    renderPage();
    await userEvent.click(within(screen.getByTestId('geo-drill')).getByRole('button', { name: /Example region/ }));
    expect(screen.getByTestId('where')).toHaveTextContent(`/geo/${level}/place`);
  });

  it('shows the comparison only for historical views with complete evidence', async () => {
    state.summary = settled({
      entity_count: 40,
      children: [{ geo_id: 'us', geo_name: 'United States', geo_level: 'country', entity_count: 20 }],
      regional_baseline: { observed_history: { regions: {
        us: { shares: [0.25, 0.5, 0.75, 0.75], prior_mean: 0.5, change: 0.25 },
      } } },
    });
    renderPage();
    expect(screen.queryByTestId('geo-history')).toBeNull();
    await userEvent.click(screen.getByRole('tab', { name: 'Seen in period' }));
    const comparison = within(screen.getByTestId('geo-history'));
    expect(comparison.getByText('50.0%')).toBeInTheDocument();
    expect(comparison.getByText('75.0%')).toBeInTheDocument();
    expect(comparison.getByText('+25.0 pp')).toBeInTheDocument();
  });

  it('keeps agent and person destinations separate for a shared ID', async () => {
    state.entities = settled({ entities: [
      { entity_id: 'shared', subject_type: 'entity' },
      { entity_id: 'shared', subject_type: 'agent' },
    ], total: 2 });
    renderPage();
    await userEvent.click(screen.getByRole('button', { name: 'shared · agent' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/agents/shared');
  });
});
