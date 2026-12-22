import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { ThemeProvider, ToastProvider } from '@aether/ui';
import { AGENT_CATALOG } from '@olympuslabs/aether-shared/agent-catalog';
import { AgentsSection } from '@aether-app/pages/settings/agents-section';
import { mcpUrlFor, renderSnippet } from '@aether-app/features/agent-connect/catalog';

vi.mock('@aether-app/lib/env', () => ({ env: { VITE_API_BASE_URL: 'https://api.staging.example.test' } }));

function renderSection() {
  return render(
    <ThemeProvider>
      <ToastProvider>
        <MemoryRouter><AgentsSection /></MemoryRouter>
      </ToastProvider>
    </ThemeProvider>,
  );
}

describe('Connect an AI agent', () => {
  it('lists every catalog harness and uses this app’s own API origin', () => {
    renderSection();
    for (const harness of AGENT_CATALOG.harnesses) {
      expect(screen.getByRole('radio', { name: harness.name })).toBeInTheDocument();
    }
    expect(screen.getAllByText(/https:\/\/api\.staging\.example\.test\/v1\/access\/mcp/).length).toBeGreaterThan(0);
  });

  it('shows the earned status and the vendor config for the chosen tool, never a key', async () => {
    renderSection();
    await userEvent.click(screen.getByRole('radio', { name: 'Gemini CLI' }));
    const gemini = AGENT_CATALOG.harnesses.find((h) => h.id === 'gemini_cli')!;
    expect(screen.getByText('Conformant')).toBeInTheDocument();
    const snippets = document.querySelectorAll('[data-agent-snippet]');
    expect(snippets[0]?.textContent).toContain('"httpUrl": "https://api.staging.example.test/v1/access/mcp"');
    expect(snippets[0]?.textContent).not.toMatch(/ak_[A-Za-z0-9]{24}/);
    expect(gemini.status).toBe('conformant');

    await userEvent.click(screen.getByRole('radio', { name: 'Cursor' }));
    expect(screen.getByText('Conformant')).toBeInTheDocument();
    expect(document.querySelectorAll('[data-agent-snippet]')[0]?.textContent)
      .toContain('Bearer ${env:AETHER_API_KEY}');

    // A harness without confirmed vendor docs is never shown as conformant.
    await userEvent.click(screen.getByRole('radio', { name: 'Muse agent harness' }));
    expect(screen.getByText('Unverified')).toBeInTheDocument();
  });

  it('says plainly when the hosted endpoint is not enabled yet', () => {
    renderSection();
    if ((AGENT_CATALOG.transports.hosted_streamable_http.availability as string) !== 'live') {
      expect(screen.getByRole('status')).toHaveTextContent(/not yet enabled/);
    }
  });

  it('renders placeholders against a trailing-slash origin without doubling it', () => {
    expect(mcpUrlFor('https://api.example.test/')).toBe('https://api.example.test/v1/access/mcp');
    expect(renderSnippet({ url: '{{MCP_URL}}' }, { mcpUrl: 'M', apiUrl: 'A' })).toBe('{\n  "url": "M"\n}');
  });
});
