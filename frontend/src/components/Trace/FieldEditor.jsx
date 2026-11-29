import { useEffect, useId, useRef, useState } from 'react';
import { AlertCircle, Loader2 } from 'lucide-react';
import { isBlank } from '../../utils/trace';

/** Longest value the API accepts for a claim field. */
const MAX_LENGTH = 300;

const HINTS = {
  currency: 'An amount such as 1250.00 or $1,250.00. Leave it empty to remove the value.',
  date: 'A date such as 2026-03-14, 03/14/2026 or Mar 14, 2026. Leave it empty to remove the value.',
};

function hintFor(field) {
  if (field.key === 'claim_number') return 'Every claim keeps a claim number.';
  return HINTS[field.kind] ?? 'Leave it empty to remove the value.';
}

/**
 * Inline form that corrects one claim field, rendered as the field's term and
 * description. Enter saves; Escape or Cancel closes it unchanged, and so does
 * saving an unchanged value. An empty value is sent as null, which clears the
 * field. The server reads and validates the value (so "$1,250" and "Mar 14,
 * 2026" work) and its message for a rejected one is shown under the input.
 */
export default function FieldEditor({ field, saving = false, error = null, disabled = false, onSave, onCancel }) {
  const initial = isBlank(field.value) ? '' : String(field.value);
  const [draft, setDraft] = useState(initial);
  const inputRef = useRef(null);
  const inputId = useId();
  const hintId = useId();
  const errorId = useId();

  // Open with the value selected, so typing replaces it and arrow keys edit it.
  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  // After a rejected save, focus goes back to the input to fix the value.
  useEffect(() => {
    if (error) inputRef.current?.focus();
  }, [error]);

  const handleSubmit = (event) => {
    event.preventDefault();
    if (saving || disabled) return;
    const value = draft.trim();
    if (value === initial.trim()) {
      onCancel();
      return;
    }
    onSave(field.key, value === '' ? null : value);
  };

  const handleKeyDown = (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    if (!saving) onCancel();
  };

  return (
    <>
      <dt className="field-label">
        <label htmlFor={inputId}>{field.label}</label>
      </dt>
      <dd className="field-editor">
        <form className="field-editor-form" onSubmit={handleSubmit} onKeyDown={handleKeyDown} noValidate>
          <input
            ref={inputRef}
            id={inputId}
            className="field-editor-input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            readOnly={saving}
            maxLength={MAX_LENGTH}
            inputMode={field.kind === 'currency' ? 'decimal' : undefined}
            autoComplete="off"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${errorId} ${hintId}` : hintId}
          />
          {error && (
            <p id={errorId} className="field-editor-error" role="alert">
              <AlertCircle size={14} aria-hidden="true" />
              <span>{error}</span>
            </p>
          )}
          <p id={hintId} className="field-editor-hint">{hintFor(field)}</p>
          <div className="field-editor-actions">
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving || disabled}>
              {saving && <Loader2 size={14} className="spin" aria-hidden="true" />}
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn btn-quiet btn-sm" onClick={onCancel} disabled={saving}>
              Cancel
            </button>
          </div>
        </form>
      </dd>
    </>
  );
}
