import { Button } from '@aether/ui';
import { buildGoogleStepUpUrl } from './session-client';

/** Why the server refused a change, with the way forward when that is a fresh sign-in. */
export function ActionError({ message }: { readonly message: string | null }) {
  if (message === null) return null;
  const needsSignIn = /step-up/i.test(message);
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 text-xs text-danger">
      <span>{needsSignIn ? 'Sign in with Google again to confirm it is you, then try once more.' : message}</span>
      {needsSignIn && (
        <Button
          size="sm"
          onClick={() => window.location.assign(buildGoogleStepUpUrl(`${window.location.pathname}${window.location.search}`))}
        >
          Confirm it is me
        </Button>
      )}
    </div>
  );
}
