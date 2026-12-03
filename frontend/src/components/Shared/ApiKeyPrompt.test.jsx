import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { claimsApi, documentsApi, getErrorMessage } from '../../services/api';
import { saveApiKey } from '../../services/apiKey';
import { mockApi } from '../../test/mockApi';
import UploadZone from '../Documents/UploadZone';
import ApiKeyPrompt from './ApiKeyPrompt';

const GOOD_KEY = 'good-key-0123456789';
const MISSING = { status: 401, data: { detail: 'Send an API key in X-API-Key.', code: 'api_key_missing' } };
const INVALID = { status: 401, data: { detail: 'The API key is not valid.', code: 'api_key_invalid' } };
const UPDATED = { id: 'clm-1', status: 'approved' };

/** A server that requires GOOD_KEY on PUT /claims/clm-1. */
function serverWithKey(extraRoutes = {}) {
  return mockApi({
    'PUT /claims/clm-1': ({ headers }) => {
      const key = headers.get('X-API-Key');
      if (!key) return MISSING;
      return key === GOOD_KEY ? { data: UPDATED } : INVALID;
    },
    ...extraRoutes,
  });
}

function renderPrompt(ui = null) {
  const user = userEvent.setup();
  render(
    <>
      {ui}
      <ApiKeyPrompt />
    </>,
  );
  return user;
}

const sentKeys = (requests) => requests.map((request) => request.headers.get('X-API-Key') ?? null);

async function enterKey(user, key) {
  const dialog = await screen.findByRole('dialog', { name: 'Enter API key' });
  const field = screen.getByLabelText('API key');
  expect(field).toHaveFocus();
  await user.type(field, key);
  await user.click(screen.getByRole('button', { name: 'Save and retry' }));
  return dialog;
}

async function rejectionOf(promise) {
  try {
    await promise;
  } catch (error) {
    return error;
  }
  throw new Error('Expected the request to fail');
}

describe('ApiKeyPrompt', () => {
  it('asks for a key when a change is refused without one, then sends the change again with it', async () => {
    const requests = serverWithKey();
    const user = renderPrompt();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    const field = await screen.findByLabelText('API key');
    expect(field).toHaveAttribute('type', 'password');
    expect(field).toHaveAttribute('autocomplete', 'off');
    expect(screen.getByRole('button', { name: 'Save and retry' })).toBeDisabled();
    await enterKey(user, GOOD_KEY);

    await expect(update).resolves.toEqual(UPDATED);
    expect(sentKeys(requests)).toEqual([null, GOOD_KEY]);
    expect(requests[1].body).toEqual({ status: 'approved' });
    expect(sessionStorage.getItem('intelliclaim.apiKey')).toBe(GOOD_KEY);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Later changes send the saved key straight away.
    await claimsApi.update('clm-1', { status: 'approved' });
    expect(sentKeys(requests)).toEqual([null, GOOD_KEY, GOOD_KEY]);
  });

  it('says when the server does not accept the key, and asks again', async () => {
    const requests = serverWithKey();
    const user = renderPrompt();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    await enterKey(user, 'wrong-key-zyxwvu');

    expect(await screen.findByRole('alert')).toHaveTextContent('The server did not accept that key.');
    const field = screen.getByLabelText('API key');
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(field).toHaveAccessibleDescription(/did not accept that key/);
    expect(field).toHaveValue('');
    expect(sessionStorage.getItem('intelliclaim.apiKey')).toBeNull();
    await enterKey(user, GOOD_KEY);

    await expect(update).resolves.toEqual(UPDATED);
    expect(sentKeys(requests)).toEqual([null, 'wrong-key-zyxwvu', GOOD_KEY]);
  });

  it('asks again when the server stops accepting a saved key', async () => {
    saveApiKey('rotated-key-0000000');
    const requests = serverWithKey();
    const user = renderPrompt();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    expect(await screen.findByRole('alert')).toHaveTextContent('The server did not accept that key.');
    await enterKey(user, GOOD_KEY);

    await expect(update).resolves.toEqual(UPDATED);
    expect(sentKeys(requests)).toEqual(['rotated-key-0000000', GOOD_KEY]);
  });

  it('lets the change fail with its usual message when the user cancels', async () => {
    const requests = serverWithKey();
    const user = renderPrompt();

    const failure = rejectionOf(claimsApi.update('clm-1', { status: 'approved' }));
    await screen.findByRole('dialog', { name: 'Enter API key' });
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    const error = await failure;
    expect(error.status).toBe(401);
    expect(getErrorMessage(error, { 401: 'Disabled on the public demo.' })).toBe('This change needs an API key.');
    expect(requests).toHaveLength(1);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(sessionStorage.getItem('intelliclaim.apiKey')).toBeNull();
  });

  it.each([
    ['in the field', () => {}],
    // A click on the dialog's text can leave focus on <body>.
    ['elsewhere', () => screen.getByLabelText('API key').blur()],
  ])('cancels on Escape with focus %s, without closing a sheet open underneath', async (_, moveFocus) => {
    serverWithKey();
    const sheetClosed = vi.fn();
    // The document sheet closes on Escape from a listener on window.
    const closeSheetOnEscape = (event) => event.key === 'Escape' && sheetClosed();
    window.addEventListener('keydown', closeSheetOnEscape);
    const user = renderPrompt();

    const failure = rejectionOf(claimsApi.update('clm-1', { status: 'approved' }));
    await screen.findByRole('dialog', { name: 'Enter API key' });
    moveFocus();
    await user.keyboard('{Escape}');

    expect((await failure).message).toBe('This change needs an API key.');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(sheetClosed).not.toHaveBeenCalled();
    window.removeEventListener('keydown', closeSheetOnEscape);
  });

  it('opens as a modal dialog and gives focus back afterwards', async () => {
    serverWithKey();
    const showModal = vi.spyOn(HTMLDialogElement.prototype, 'showModal');
    const user = renderPrompt(<button type="button">Approve</button>);
    const approve = screen.getByRole('button', { name: 'Approve' });
    approve.focus();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    const dialog = await screen.findByRole('dialog', { name: 'Enter API key' });
    expect(showModal).toHaveBeenCalledOnce();
    expect(dialog).toHaveAttribute('open');
    expect(dialog).toHaveAccessibleDescription(/needs an API key before it accepts changes/);
    await enterKey(user, GOOD_KEY);
    await update;

    expect(approve).toHaveFocus();
  });

  it('gives focus to a sheet that opened behind it while it was asking', async () => {
    serverWithKey();
    const user = renderPrompt(<button type="button">Extract</button>);
    const extract = screen.getByRole('button', { name: 'Extract' });
    extract.focus();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    await screen.findByRole('dialog', { name: 'Enter API key' });
    // What the document sheet does when it opens: it covers the page and makes it inert.
    const sheet = Object.assign(document.createElement('div'), { tabIndex: -1 });
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    document.body.append(sheet);
    extract.parentElement.setAttribute('inert', '');
    await enterKey(user, GOOD_KEY);
    await update;

    expect(sheet).toHaveFocus();
    sheet.remove();
  });

  it('gives focus to the main content when the button it came from is still disabled', async () => {
    serverWithKey();
    const user = renderPrompt(
      <main id="main-content" tabIndex={-1}>
        <button type="button">Approve</button>
      </main>,
    );
    const approve = screen.getByRole('button', { name: 'Approve' });
    approve.focus();

    const update = claimsApi.update('clm-1', { status: 'approved' });
    await screen.findByRole('dialog', { name: 'Enter API key' });
    // What the claim page does while the change waits.
    approve.disabled = true;
    await enterKey(user, GOOD_KEY);
    await update;

    expect(screen.getByRole('main')).toHaveFocus();
  });

  it('asks once for changes refused at the same time, and sends each of them again', async () => {
    const requests = serverWithKey();
    const user = renderPrompt();

    const first = claimsApi.update('clm-1', { status: 'approved' });
    const second = claimsApi.update('clm-1', { status: 'approved' });
    await screen.findByRole('dialog', { name: 'Enter API key' });
    await waitFor(() => expect(requests).toHaveLength(2));
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    await enterKey(user, GOOD_KEY);

    await expect(Promise.all([first, second])).resolves.toEqual([UPDATED, UPDATED]);
    expect(sentKeys(requests)).toEqual([null, null, GOOD_KEY, GOOD_KEY]);
  });

  it('does not ask for an API key when the admin key is what is missing', async () => {
    mockApi({ 'DELETE /documents/doc-1': { status: 401, data: { detail: 'Missing or invalid X-Admin-Key header' } } });
    renderPrompt();

    const error = await rejectionOf(documentsApi.delete('doc-1'));

    expect(getErrorMessage(error, { 401: 'Deleting is disabled on the public demo.' }))
      .toBe('Deleting is disabled on the public demo.');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('gets an upload through once the key is entered', async () => {
    const requests = mockApi({
      'POST /documents/upload': ({ headers }) => (headers.get('X-API-Key') === GOOD_KEY
        ? { data: { id: 'doc-1', filename: 'claim_form.pdf', document_class: 'claim_form', processing_status: 'processed' } }
        : MISSING),
    });
    const user = renderPrompt(<UploadZone />);

    await user.upload(
      screen.getByLabelText('Upload a document'),
      new File(['%PDF-1.7 test'], 'claim_form.pdf', { type: 'application/pdf' }),
    );
    await enterKey(user, GOOD_KEY);

    expect(await screen.findByText('claim form')).toBeInTheDocument();
    expect(sentKeys(requests)).toEqual([null, GOOD_KEY]);
    expect(requests[1].body.get('file').name).toBe('claim_form.pdf');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
