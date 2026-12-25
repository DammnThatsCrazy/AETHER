import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { PageSuspense } from '@aether-app/app/router';

let broken = true;
function Crashing() {
  if (broken) throw new Error('this page broke');
  return <p>Repaired page</p>;
}
function Healthy() {
  const [count, setCount] = useState(0);
  return <button onClick={() => setCount(count + 1)}>Pressed {count}</button>;
}

beforeEach(() => { broken = true; vi.spyOn(console, 'error').mockImplementation(() => undefined); });
afterEach(() => { vi.restoreAllMocks(); });

const open = (at: string) => render(
  <MemoryRouter initialEntries={[at]}>
    <Link to="/broken">To broken</Link><Link to="/healthy">To healthy</Link><Link to="/healthy?view=two">To view two</Link><Link to="/healthy/two">To record two</Link>
    <Routes>
      <Route path="/broken" element={<PageSuspense><Crashing /></PageSuspense>} />
      <Route path="/healthy/:id?" element={<PageSuspense><Healthy /></PageSuspense>} />
    </Routes>
  </MemoryRouter>,
);

it('shows the next page after one broke, and the error again on the way back', async () => {
  const user = userEvent.setup();
  open('/broken');
  expect(screen.getByText('this page broke')).toBeInTheDocument();
  await user.click(screen.getByRole('link', { name: 'To healthy' }));
  expect(screen.getByRole('button', { name: 'Pressed 0' })).toBeInTheDocument();
  expect(screen.queryByText('this page broke')).toBeNull();
  await user.click(screen.getByRole('link', { name: 'To broken' }));
  expect(screen.getByText('this page broke')).toBeInTheDocument();
});

it('keeps what a healthy page holds when only the query or the record changes', async () => {
  const user = userEvent.setup();
  open('/healthy');
  await user.click(screen.getByRole('button', { name: 'Pressed 0' }));
  await user.click(screen.getByRole('link', { name: 'To view two' }));
  expect(screen.getByRole('button', { name: 'Pressed 1' })).toBeInTheDocument();
  await user.click(screen.getByRole('link', { name: 'To record two' }));
  expect(screen.getByRole('button', { name: 'Pressed 1' })).toBeInTheDocument();
});

it('still retries in place', async () => {
  const user = userEvent.setup();
  open('/broken');
  broken = false;
  await user.click(screen.getByRole('button', { name: 'Retry' }));
  expect(screen.getByText('Repaired page')).toBeInTheDocument();
});
