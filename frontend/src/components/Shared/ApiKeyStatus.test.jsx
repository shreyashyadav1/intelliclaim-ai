import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { claimsApi } from '../../services/api';
import { saveApiKey } from '../../services/apiKey';
import { mockApi } from '../../test/mockApi';
import ApiKeyStatus from './ApiKeyStatus';

describe('ApiKeyStatus', () => {
  it('shows nothing until a key is saved', () => {
    const { container } = render(<ApiKeyStatus />);

    expect(container).toBeEmptyDOMElement();
    act(() => saveApiKey('saved-key-0123456789'));
    expect(screen.getByText('API key saved for this tab.')).toBeInTheDocument();
  });

  it('forgets the key, so later changes go without it', async () => {
    const user = userEvent.setup();
    const requests = mockApi({ 'PUT /claims/clm-1': { data: { id: 'clm-1' } } });
    saveApiKey('saved-key-0123456789');
    render(<ApiKeyStatus />);

    await user.click(screen.getByRole('button', { name: 'Forget key' }));
    await claimsApi.update('clm-1', { status: 'approved' });

    expect(screen.queryByText('API key saved for this tab.')).not.toBeInTheDocument();
    expect(sessionStorage.getItem('intelliclaim.apiKey')).toBeNull();
    expect(requests[0].headers.get('X-API-Key')).toBeUndefined();
  });
});
