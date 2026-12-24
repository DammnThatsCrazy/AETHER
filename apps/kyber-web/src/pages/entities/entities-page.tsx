import { useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  Card, CardContent, CardHeader, CardTitle, EmptyState, LoadingState, Tabs, TabsContent, TabsList, TabsTrigger,
} from '@aether/ui';
import { PageWrapper } from '@kyber/components/layout';
import { EntityListTable } from '@kyber/components/entities';
import { useEntityData, type RegisteredEntityType } from '@kyber/features/entities';
import { entityDetailPath } from '@kyber/routes';
import { Entity360Page } from './entity-360';

const KINDS: { type: RegisteredEntityType; label: string }[] = [
  { type: 'human', label: 'Humans' },
  { type: 'agent', label: 'Agents' },
  { type: 'organization', label: 'Organizations' },
  { type: 'system', label: 'Systems' },
];

function EntityList({ type, label }: { readonly type: RegisteredEntityType; readonly label: string }) {
  const navigate = useNavigate();
  const { entities, isLoading, error } = useEntityData(type);
  return (
    <Card>
      <CardHeader><CardTitle>{label}</CardTitle></CardHeader>
      <CardContent>
        {error ? <EmptyState title="Entities unavailable" description={error} />
          : isLoading ? <LoadingState lines={4} />
            : <EntityListTable entities={entities} onSelect={entity => navigate(entityDetailPath(entity.type, entity.id))} />}
      </CardContent>
    </Card>
  );
}

export function EntitiesPage() {
  const { id } = useParams<{ id?: string }>();
  const navigate = useNavigate();
  const [kind, setKind] = useState<RegisteredEntityType>('human');

  if (id) {
    return (
      <PageWrapper title="Entity 360">
        <Entity360Page entityId={id} onBack={() => navigate('/entities')} />
      </PageWrapper>
    );
  }

  return (
    <PageWrapper title="Entities">
      <Tabs value={kind} onValueChange={value => setKind(value as RegisteredEntityType)}>
        <TabsList>
          {KINDS.map(({ type, label }) => <TabsTrigger key={type} value={type}>{label}</TabsTrigger>)}
        </TabsList>
        {KINDS.map(({ type, label }) => (
          <TabsContent key={type} value={type}><EntityList type={type} label={label} /></TabsContent>
        ))}
      </Tabs>
    </PageWrapper>
  );
}
