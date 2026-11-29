import { formatScore, riskColor, riskLevel } from '../../utils/format';
import Badge from './Badge';
import './Shared.css';

const LEVEL_WORDS = { high: 'High', medium: 'Medium', low: 'Low' };

export const STALE_SCORE_TEXT = "The claim's fields changed after this score was calculated. Validate the claim to update it.";

/**
 * Marks a risk score calculated from field values that have since changed
 * (a reviewer's correction or a re-extraction; the API's risk_score_stale).
 */
export function StaleScoreTag() {
  return (
    <Badge variant="pending" className="risk-stale-tag" title={STALE_SCORE_TEXT}>
      Outdated<span className="visually-hidden">: fields changed after scoring</span>
    </Badge>
  );
}

/** A claim's risk score in its band colour, with the band named beside it. */
export default function RiskValue({ score, stale = false }) {
  return (
    <span className="risk-value">
      <span className="risk-value-score" style={{ color: riskColor(score) }}>{formatScore(score)}</span>
      <span className="risk-value-band">{LEVEL_WORDS[riskLevel(score)]}</span>
      {stale && <StaleScoreTag />}
    </span>
  );
}
