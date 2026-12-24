import { ErrorState } from '@aether/ui';
import { ActionError } from '@kyber/features/auth';
import { PageWrapper } from '@kyber/components/layout';
import { useReviewQueue, useSuggestionActions } from '@kyber/features/suggestions';
import { ReviewQueue } from '@kyber/features/suggestions/components/ReviewQueue';

export function ReviewQueuePage() {
  const { data, loading, error, refresh } = useReviewQueue();
  const { error: refusal, ...decisions } = useSuggestionActions(refresh);

  return (
    <PageWrapper
      title="Review Queue"
      subtitle="Suggestions awaiting operator review."
      actions={
        <a href="/intelligence/suggestions" className="text-xs text-brand-default hover:underline font-mono">
          ← Back to Suggestions
        </a>
      }
    >
      <ActionError message={refusal} />
      {error ? <ErrorState title="Review queue unavailable" message={error} /> : <ReviewQueue items={data} loading={loading} {...decisions} />}
    </PageWrapper>
  );
}
