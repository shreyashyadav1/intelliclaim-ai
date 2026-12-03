import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, KeyRound } from 'lucide-react';
import { answerApiKeyPrompt, useApiKeyPrompt } from '../../services/apiKey';
import './ApiKey.css';

/**
 * Asks for the server's API key when it refuses a change without one (the
 * backend's API_KEYS setting). The refused request waits and is sent again once
 * the key is saved; Cancel lets it fail with its usual message.
 *
 * The layout renders it once. It is a modal <dialog> in the browser's top layer,
 * which blocks everything else on the page, including a document sheet that opens
 * after it (Extract opens the sheet and sends the request together). It is
 * rendered into <body>, outside the page that such a sheet makes inert.
 */
export default function ApiKeyPrompt() {
  const prompt = useApiKeyPrompt();
  if (!prompt) return null;
  return createPortal(<ApiKeyDialog rejected={prompt.rejected} />, document.body);
}

/**
 * Puts focus back where it was. When that is gone, disabled (the button that
 * waits on the request) or covered by a modal that opened meanwhile (the
 * document sheet makes the page behind it inert), focus goes to the topmost
 * such modal, or else to the page's main content (the layout's <main>, which
 * the skip link also targets).
 */
function restoreFocus(previous) {
  const reachable = previous instanceof HTMLElement && previous !== document.body
    && previous.isConnected && !previous.closest('[inert]');
  if (reachable) {
    previous.focus();
    if (document.activeElement === previous) return;
  }
  const modals = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  const fallback = modals[modals.length - 1] ?? document.getElementById('main-content');
  fallback?.focus();
}

function ApiKeyDialog({ rejected }) {
  const [key, setKey] = useState('');
  const dialogRef = useRef(null);
  const inputRef = useRef(null);
  const returnFocusTo = useRef(null);
  const titleId = useId();
  const descriptionId = useId();
  const inputId = useId();
  const errorId = useId();

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    // Kept across StrictMode's second run of this effect, when the field inside already has focus.
    if (!dialog.contains(document.activeElement)) returnFocusTo.current = document.activeElement;
    dialog.showModal();
    inputRef.current?.focus();
    return () => {
      if (dialog.open) dialog.close();
      restoreFocus(returnFocusTo.current);
    };
  }, []);

  // Escape cancels this dialog and nothing else. Listening on window in the capture
  // phase catches it wherever focus is, even after a click on the dialog's text,
  // before a document sheet's own Escape listener on window can see it.
  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      answerApiKeyPrompt(null);
    };
    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, []);

  const cancel = () => answerApiKeyPrompt(null);

  const handleSubmit = (event) => {
    event.preventDefault();
    const value = key.trim();
    if (value) answerApiKeyPrompt(value);
  };

  // Other ways the browser asks to close a modal dialog (Android's back gesture, for one).
  const handleCancel = (event) => {
    event.preventDefault();
    cancel();
  };

  return (
    <dialog
      ref={dialogRef}
      className="api-key-dialog"
      aria-labelledby={titleId}
      aria-describedby={descriptionId}
      onCancel={handleCancel}
    >
      <h2 id={titleId} className="api-key-title">
        <KeyRound size={18} aria-hidden="true" /> Enter API key
      </h2>
      <p id={descriptionId} className="api-key-description">
        This server needs an API key before it accepts changes. The key stays in this browser tab until you close it.
      </p>
      <form className="api-key-form" onSubmit={handleSubmit} noValidate>
        <label htmlFor={inputId} className="api-key-label">API key</label>
        <input
          ref={inputRef}
          id={inputId}
          name="api-key"
          type="password"
          className="api-key-input"
          value={key}
          onChange={(event) => setKey(event.target.value)}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          required
          aria-invalid={rejected ? true : undefined}
          aria-describedby={rejected ? errorId : undefined}
        />
        {rejected && (
          <p id={errorId} className="api-key-error" role="alert">
            <AlertCircle size={14} aria-hidden="true" />
            <span>The server did not accept that key. Check it and try again.</span>
          </p>
        )}
        <div className="api-key-actions">
          <button type="submit" className="btn btn-primary btn-sm" disabled={!key.trim()}>
            Save and retry
          </button>
          <button type="button" className="btn btn-quiet btn-sm" onClick={cancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  );
}
