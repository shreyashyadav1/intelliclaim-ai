import { lazy, Suspense } from 'react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PageErrorBoundary from './PageErrorBoundary';

const CHUNK_URL = 'https://intelliclaim.test/assets/ClaimsPage-DIREx_Hl.js';

// What a page's lazy import() rejects with when its chunk is gone after a deploy.
const CHUNK_ERRORS = [
  ['Chrome', new TypeError(`Failed to fetch dynamically imported module: ${CHUNK_URL}`)],
  ['Firefox', new TypeError(`error loading dynamically imported module: ${CHUNK_URL}`)],
  ['Safari', new TypeError('Importing a module script failed.')],
  ['Safari, given HTML for the chunk', new TypeError("'text/html' is not a valid JavaScript MIME type.")],
  ["Vite's CSS preload", new Error('Unable to preload CSS for /assets/ClaimsPage-DWIWSVP3.css')],
  ['webpack', Object.assign(new Error('Loading chunk 42 failed.'), { name: 'ChunkLoadError' })],
];

function Broken() {
  throw new Error("Cannot read properties of undefined (reading 'map')");
}

describe('PageErrorBoundary', () => {
  beforeEach(() => {
    // React logs every error a boundary catches; these ones are expected.
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  it.each(CHUNK_ERRORS)('offers a reload when a page chunk fails to load (%s)', async (_source, error) => {
    const MissingPage = lazy(() => Promise.reject(error));
    const onReload = vi.fn();
    const user = userEvent.setup();
    render(
      <PageErrorBoundary onReload={onReload}>
        <Suspense fallback={null}>
          <MissingPage />
        </Suspense>
      </PageErrorBoundary>,
    );

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent("Couldn't load this page");
    expect(alert).toHaveTextContent('IntelliClaim may have been updated since this tab was opened');
    await user.click(within(alert).getByRole('button', { name: 'Reload' }));
    expect(onReload).toHaveBeenCalledOnce();
  });

  it('shows a generic message, with the same reload, for other render errors', async () => {
    const onReload = vi.fn();
    const user = userEvent.setup();
    render(
      <PageErrorBoundary onReload={onReload}>
        <Broken />
      </PageErrorBoundary>,
    );

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Something went wrong on this page');
    expect(alert).not.toHaveTextContent('Cannot read properties');
    await user.click(within(alert).getByRole('button', { name: 'Reload' }));
    expect(onReload).toHaveBeenCalledOnce();
  });

  it('renders the next page once the path changes', () => {
    const { rerender } = render(
      <PageErrorBoundary resetKey="/rag-search">
        <Broken />
      </PageErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toBeInTheDocument();

    rerender(
      <PageErrorBoundary resetKey="/claims">
        <p>Claims page</p>
      </PageErrorBoundary>,
    );
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText('Claims page')).toBeInTheDocument();
  });
});
