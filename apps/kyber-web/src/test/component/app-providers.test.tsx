import { fireEvent, render, screen } from '@testing-library/react';
import { useToast } from '@aether/ui';
import { expect, it, vi } from 'vitest';
import { Providers } from '@kyber/app/providers';

function Page() {
  const { toast } = useToast();
  return <button onClick={() => toast.success('Fraud network built')}>Build</button>;
}

// Page tests stand in for useToast, so only the app's own frame can show that it works there.
it('lets a page say what happened', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 401 })));
  render(<Providers><Page /></Providers>);
  fireEvent.click(await screen.findByRole('button', { name: 'Build' }));
  expect(await screen.findByText('Fraud network built')).toBeInTheDocument();
  vi.unstubAllGlobals();
});
