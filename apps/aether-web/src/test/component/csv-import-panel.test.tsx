import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { CsvImportPanel } from '@aether-app/pages/onboarding/csv-import-panel';

const api = vi.hoisted(() => ({
  createImport: vi.fn(),
  uploadImportFile: vi.fn(),
  analyzeImport: vi.fn(),
  fetchSuggestedMapping: vi.fn(),
  acceptImportMapping: vi.fn(),
  fetchImportDetail: vi.fn(),
  cancelImport: vi.fn(),
}));
vi.mock('@aether-app/features/imports', () => api);

const STARTERS = [
  { id: 'starter:contacts', name: 'Contacts' },
  { id: 'starter:orders', name: 'Orders' },
  { id: 'starter:products', name: 'Products' },
  { id: 'starter:events', name: 'Events' },
];
const RULE = (source_column: string, primitive: string, target_field: string, constant?: string) => ({
  source_column, primitive, target_field, transform: 'none', required: false, ...(constant ? { constant } : {}),
});
const CONTACTS = {
  import_id: 'imp-1',
  source: 'starter',
  template: STARTERS[0],
  fields: [
    RULE('email', 'identifier', 'value'),
    RULE('email', 'entity', 'external_id'),
    RULE('full_name', 'entity', 'display_name'),
    RULE('', 'entity', 'entity_type', 'person'),
    RULE('', 'identifier', 'identifier_type', 'email'),
  ],
  columns: [
    { column: 'email', role: 'email', confidence: 'high', targets: ['identifier.value', 'entity.external_id'], mapped: true },
    { column: 'full_name', role: 'name', confidence: 'medium', targets: ['entity.display_name'], mapped: true },
    { column: 'plan', role: null, confidence: 'low', targets: [], mapped: false },
  ],
  unmapped: ['plan'],
  starter_templates: STARTERS,
};

async function upload() {
  const user = userEvent.setup();
  render(<MemoryRouter><CsvImportPanel /></MemoryRouter>);
  const file = new File(['email,full_name,plan\na@x.io,A,pro\n'], 'customers.csv', { type: 'text/csv' });
  await user.upload(screen.getByTestId('csv-file-input'), file);
  await screen.findByTestId('csv-columns');
  return user;
}

describe('CsvImportPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.createImport.mockResolvedValue({ id: 'imp-1' });
    api.uploadImportFile.mockResolvedValue({});
    api.analyzeImport.mockResolvedValue({ row_count: 1, schemas: [] });
    api.fetchSuggestedMapping.mockResolvedValue(CONTACTS);
    api.fetchImportDetail.mockResolvedValue({ session: { status: 'committed' } });
  });

  it('shows the suggested starter, every column, and what is not imported', async () => {
    await upload();
    expect(screen.getByTestId('csv-template-contacts')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getAllByRole('radio')).toHaveLength(4);
    expect(screen.getByTestId('csv-column-email')).toHaveTextContent('identifier');
    expect(screen.getByTestId('csv-column-plan')).toHaveTextContent('not imported');
    expect(screen.getByTestId('csv-column-plan')).toBeDisabled();
  });

  it('switches template through the API', async () => {
    const user = await upload();
    await user.click(screen.getByTestId('csv-template-orders'));
    expect(api.fetchSuggestedMapping).toHaveBeenLastCalledWith('imp-1', 'starter:orders');
  });

  it('accepts in the panel, dropping a left-out column and its orphaned constants', async () => {
    api.acceptImportMapping.mockResolvedValue({ import_id: 'imp-1', status: 'committing', template_id: 't1' });
    const user = await upload();
    await user.click(screen.getByTestId('csv-column-full_name'));
    await user.click(screen.getByTestId('csv-accept-import'));
    await waitFor(() => expect(api.acceptImportMapping).toHaveBeenCalled());
    const body = api.acceptImportMapping.mock.calls[0]![1];
    expect(body.fields.map((f: { source_column: string; target_field: string }) => `${f.source_column}:${f.target_field}`)).toEqual([
      'email:value', 'email:external_id', ':entity_type', ':identifier_type',
    ]);
    expect(await screen.findByText('1 records imported', {}, { timeout: 4000 })).toBeInTheDocument();
  });

  it('tells a non-approver the import awaits approval', async () => {
    api.acceptImportMapping.mockResolvedValue({ import_id: 'imp-1', status: 'awaiting_approval' });
    const user = await upload();
    await user.click(screen.getByTestId('csv-accept-import'));
    expect(await screen.findByText(/An admin approves it/)).toBeInTheDocument();
  });
});
