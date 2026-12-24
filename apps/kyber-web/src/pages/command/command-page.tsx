import {
  Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, LoadingState, Select, Tabs, TabsContent, TabsList, TabsTrigger,
} from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { CHARStatusPanel, ControllerRoster, ObjectiveBoard } from '@kyber/components/controllers';
import { needsSomeone, useCommandData } from '@kyber/features/command';
import { cn, formatRelativeTime } from '@kyber/lib/utils';
import { controllerLabel, type ControllerDisplayMode } from '@kyber/types';
import { CommandCenterOpsPanels } from './command-center-ops';

const DISPLAY_MODE_OPTIONS = [
  { value: 'functional', label: 'Functional' },
  { value: 'named', label: 'Named' },
  { value: 'expressive', label: 'Expressive' },
];

export function CommandPage() {
  const { controllers, objectives, charStatus, displayMode, setDisplayMode, isLoading, error } = useCommandData();
  const subtitle = 'The open tenant’s agents: controllers, objectives and runs';

  if (isLoading) {
    return <PageWrapper title="Command" subtitle={subtitle}><LoadingState lines={6} /></PageWrapper>;
  }
  if (error || !charStatus) {
    return (
      <PageWrapper title="Command" subtitle={subtitle}>
        <EmptyState title="Command data unavailable" description={error ?? 'The backend did not return command status.'} />
      </PageWrapper>
    );
  }

  const blocked = objectives.filter(needsSomeone);
  const deepest = Math.max(...controllers.map(c => c.queueDepth), 1);
  const reported = controllers
    .flatMap(c => (c.lastActivity ? [{ name: c.name, at: c.lastActivity }] : []))
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at));

  return (
    <PageWrapper
      title="Command"
      subtitle={subtitle}
      actions={<Select options={DISPLAY_MODE_OPTIONS} value={displayMode} onChange={v => setDisplayMode(v as ControllerDisplayMode)} label="Display" />}
    >
      <CHARStatusPanel status={charStatus} />

      {/* Flag-gated; renders nothing when off. */}
      <CommandCenterOpsPanels />

      <Tabs defaultValue="roster">
        <TabsList>
          <TabsTrigger value="roster">Roster</TabsTrigger>
          <TabsTrigger value="objectives">Objectives <Badge className="ml-1.5">{objectives.length}</Badge></TabsTrigger>
          <TabsTrigger value="blocked">
            Blocked {blocked.length > 0 && <Badge variant="danger" className="ml-1.5">{blocked.length}</Badge>}
          </TabsTrigger>
          <TabsTrigger value="timeline">Last reports</TabsTrigger>
        </TabsList>

        <TabsContent value="roster">
          <div className="space-y-4">
            <ControllerRoster controllers={controllers} displayMode={displayMode} />
            <Card>
              <CardHeader><CardTitle>Queue depth by controller</CardTitle></CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
                  {controllers.map(c => (
                    <div key={c.name} className="space-y-1">
                      <div className="flex items-center justify-between text-xs font-mono">
                        <span className="text-text-secondary truncate">{controllerLabel(c.name, displayMode)}</span>
                        <span className="text-text-primary font-bold">{c.queueDepth}</span>
                      </div>
                      <div className="h-1.5 bg-surface-sunken rounded-full overflow-hidden">
                        <div
                          className={cn('h-full rounded-full', c.queueDepth > 30 ? 'bg-danger' : c.queueDepth > 10 ? 'bg-warning' : 'bg-accent')}
                          style={{ width: `${(c.queueDepth / deepest) * 100}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="objectives"><ObjectiveBoard objectives={objectives} /></TabsContent>

        <TabsContent value="blocked">
          {blocked.length === 0 ? <EmptyState title="No blocked items" description="No objective is blocked or failed." /> : (
            <ul className="space-y-2">
              {blocked.map(objective => (
                <li key={objective.id} className="flex items-center justify-between gap-3 rounded border border-border-subtle border-l-4 border-l-danger p-3">
                  <span className="text-sm text-text-primary">{objective.title}</span>
                  <span className="flex items-center gap-2 text-xs font-mono text-text-muted">P{objective.priority} <Badge variant="danger">{objective.status}</Badge></span>
                </li>
              ))}
            </ul>
          )}
        </TabsContent>

        <TabsContent value="timeline">
          {reported.length === 0 ? <EmptyState title="No controller has reported" /> : (
            <ul className="space-y-1">
              {reported.map(({ name, at }) => (
                <li key={name} className="flex gap-3 px-3 py-1.5 text-xs font-mono">
                  <span className="text-text-muted w-24 shrink-0 text-right">{formatRelativeTime(at)}</span>
                  <span className="text-text-primary">{controllerLabel(name, displayMode)}</span>
                </li>
              ))}
            </ul>
          )}
        </TabsContent>
      </Tabs>
    </PageWrapper>
  );
}
