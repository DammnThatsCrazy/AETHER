import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { GraphObjectRef } from '@olympuslabs/aether-shared/graph-context-contract';
import { useGraphActions, useGraphContext } from '@aether/ui/exploration';
import type { GraphNode } from '@aether-app/components/graph/graph-canvas';
import { ExploreAdvancedView } from './explore-advanced-view';
import { ExploreNetworkView } from './explore-network-view';
import { ExplorePatternsPanel, PatternHighlightBridge } from '@aether-app/features/pattern-discovery';
import { AgentLeaderboard } from '@aether-app/features/agent-leaderboard';
import { AgentPatterns } from '@aether-app/features/agent-patterns';
import { AgentWeather } from '@aether-app/features/agent-weather';
import { GhostMarket } from '@aether-app/features/ghost-market';
import { ParallelWorlds } from '@aether-app/features/parallel-worlds';
import { FlightWorkspace } from './flight-workspace';
import { useExploreGraphRead } from './explore-read';
import { ExploreTraceView, type TraceVisual } from './explore-trace-view';

/**
 * Graph (`/explore`; Claude Design handoff: Aether Explore → Graph, Aether
 * Graph Trace). One route, nine views chosen by `?view=`:
 *
 * - default: the network view — toolbar, principal cards, inspector, path strip;
 * - `view=trace`: the flow, globe, lenses and replay, scoped to `entity` when
 *   present (`tv=globe|flow|both` picks the visual);
 * - `view=advanced`: the Entity Graph explorer, registered lenses, query
 *   builder and snapshots (GraphPage composed as before);
 * - `view=flight`: the Flight Recorder for the imported agent session named by
 *   `session`, with Choice 360 beside it when a decision is opened. It reads
 *   that session only, never the graph;
 * - `view=ghosts`: Ghost Market, the options that agents could see and did not
 *   use (`option`, `kind` and `agent` narrow it). It never reads the graph;
 * - `view=weather`: Agent Weather, what agents' tasks shared (`kind`, `name` and
 *   `version` open one change). It never reads the graph;
 * - `view=worlds`: Parallel Worlds, past decisions replayed with one recorded rule
 *   changed (`change` and what it names, or a saved `recipe`). It never reads the
 *   graph and changes no real rule;
 * - `view=leaderboard`: tracked agents by accepted work that held, and what came
 *   back to people. It never reads the graph and never ranks a person;
 * - `view=choices`: patterns across agents' decisions (`about` picks one of five
 *   readings, `option` and `agent` narrow the first). It never reads the graph.
 *
 * Existing deep links keep working: `entity` / `selected_entity` scope the
 * network view (and still deep-select inside the advanced explorer), `cluster`
 * and every graph-context parameter are left in place for GraphPage and the
 * graph provider.
 */
export function ExplorePage() {
  const [params, setParams] = useSearchParams();
  const context = useGraphContext();
  const actions = useGraphActions();
  const view = params.get('view');
  const scopeId = params.get('entity') ?? params.get('selected_entity');

  const update = useCallback((mutate: (next: URLSearchParams) => void) => {
    const next = new URLSearchParams(params);
    mutate(next);
    setParams(next);
  }, [params, setParams]);

  const setView = useCallback((value: string | null, extra?: (next: URLSearchParams) => void) => update(next => {
    if (value) next.set('view', value);
    else next.delete('view');
    next.delete('pull');
    if (value !== 'trace') next.delete('tv');
    extra?.(next);
  }), [update]);

  const setScope = useCallback((id: string | null) => update(next => {
    next.delete('selected_entity');
    if (id) next.set('entity', id);
    else next.delete('entity');
  }), [update]);

  const selectObject = useCallback((node: Pick<GraphNode, 'id' | 'kind'>) => {
    const ref = {
      tenant_id: context.scope.tenant_id,
      environment_id: context.scope.environment_id,
      kind: node.kind,
      id: node.id,
    } satisfies GraphObjectRef;
    actions.selectObject(ref);
    actions.focusObject(ref);
  }, [actions, context.scope.environment_id, context.scope.tenant_id]);

  if (view === 'advanced') {
    return <ExploreAdvancedView onBack={() => setView(null)} />;
  }
  if (view === 'flight') {
    return <FlightWorkspace key={params.get('session')} sessionRef={params.get('session')} />;
  }
  if (view === 'ghosts') return <GhostMarket />;
  if (view === 'weather') return <AgentWeather />;
  if (view === 'worlds') return <ParallelWorlds />;
  if (view === 'leaderboard') return <AgentLeaderboard />;
  if (view === 'choices') return <AgentPatterns />;
  return <ExploreReadViews view={view} scopeId={scopeId} params={params} setView={setView} setScope={setScope} selectObject={selectObject} />;
}

/** Views drawn from the page's one graph read (kept apart so the advanced explorer does not double-read). */
function ExploreReadViews({ view, scopeId, params, setView, setScope, selectObject }: {
  readonly view: string | null;
  readonly scopeId: string | null;
  readonly params: URLSearchParams;
  readonly setView: (value: string | null, extra?: (next: URLSearchParams) => void) => void;
  readonly setScope: (id: string | null) => void;
  readonly selectObject: (node: Pick<GraphNode, 'id' | 'kind'>) => void;
}) {
  const snapshot = useExploreGraphRead();
  const openTrace = (id: string | null, visual: TraceVisual) => setView('trace', next => {
    next.set('tv', visual);
    next.delete('selected_entity');
    if (id) next.set('entity', id);
  });

  if (view === 'trace') {
    const tv = params.get('tv');
    const visual: TraceVisual = tv === 'flow' || tv === 'both' ? tv : 'globe';
    return (
      <ExploreTraceView
        snapshot={snapshot}
        scopeId={scopeId}
        visual={visual}
        onVisual={(v) => openTrace(scopeId, v)}
        onBack={() => setView(null)}
        onShowInGraph={(node) => {
          selectObject(node);
          setView(null, next => { next.delete('selected_entity'); next.set('entity', node.id); });
        }}
      />
    );
  }

  const patternId = params.get('pattern');
  const nodeIds = snapshot.nodes.map(n => n.id);
  return (
    <>
      <ExplorePatternsPanel
        nodeIds={nodeIds}
        patternId={patternId}
        onPattern={(id) => setView(view, next => { if (id) next.set('pattern', id); else next.delete('pattern'); })}
        onFocusNode={(id) => setScope(id)}
      />
      <PatternHighlightBridge patternId={patternId} nodeIds={nodeIds}>
        {(ids) => (
          <ExploreNetworkView
            snapshot={snapshot}
            scopeId={scopeId}
            onScope={setScope}
            onSelectObject={selectObject}
            onOpenTrace={openTrace}
            onOpenMcp={() => setView('advanced', next => next.set('pull', 'mcp'))}
            onOpenAdvanced={() => setView('advanced')}
            highlightIds={ids}
          />
        )}
      </PatternHighlightBridge>
    </>
  );
}
