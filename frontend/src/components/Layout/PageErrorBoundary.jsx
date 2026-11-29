import { Component } from 'react';
import { ErrorState } from '../Shared/StateMessage';

// What a failed import() rejects with in Chrome, Firefox and Safari (including
// Safari's error when the SPA rewrite answers a missing chunk with HTML), Vite's
// CSS preload error, and webpack's error name. After a deploy, the chunks an open
// tab was built against are gone.
const CHUNK_LOAD_ERROR =
  /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|is not a valid JavaScript MIME type|Unable to preload CSS/i;

function isChunkLoadError(error) {
  return error?.name === 'ChunkLoadError' || CHUNK_LOAD_ERROR.test(String(error?.message ?? ''));
}

const reloadPage = () => window.location.reload();

/**
 * Catches errors thrown while rendering the routed page, so a broken page shows a
 * message with a Reload button instead of a blank screen, and the top bar keeps
 * working. A new `resetKey` (the path) clears the error, so opening another page
 * recovers. `onReload` replaces the reload, for tests.
 */
export default class PageErrorBoundary extends Component {
  state = { error: null, resetKey: this.props.resetKey };

  static getDerivedStateFromError(error) {
    return { error };
  }

  static getDerivedStateFromProps(props, state) {
    return props.resetKey === state.resetKey ? null : { error: null, resetKey: props.resetKey };
  }

  render() {
    const { error } = this.state;
    const { children, onReload = reloadPage } = this.props;
    if (!error) return children;

    return isChunkLoadError(error) ? (
      <ErrorState
        title="Couldn't load this page"
        message="IntelliClaim may have been updated since this tab was opened, or the connection dropped. Reload to get the latest version."
        onRetry={onReload}
        retryLabel="Reload"
      />
    ) : (
      <ErrorState
        title="Something went wrong on this page"
        message="Reload to try again."
        onRetry={onReload}
        retryLabel="Reload"
      />
    );
  }
}
