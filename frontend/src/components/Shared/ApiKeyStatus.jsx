import { KeyRound } from 'lucide-react';
import { forgetApiKey, useApiKey } from '../../services/apiKey';
import './ApiKey.css';

/** While an API key is saved in this tab: says so, and forgets it on request. Nothing otherwise. */
export default function ApiKeyStatus() {
  const key = useApiKey();
  if (!key) return null;
  return (
    <span className="api-key-status">
      <KeyRound size={14} aria-hidden="true" />
      <span>API key saved for this tab.</span>
      <button type="button" className="api-key-forget" onClick={forgetApiKey}>
        Forget key
      </button>
    </span>
  );
}
