// Attribution TradeMarx requires for its API key: this exact link, visible on the registered domain (not in the site footer).
import React from 'react';

export const TRADEMARX_ATTRIBUTION_URL = 'https://trademarx.in/?utm_source=api&utm_medium=attribution&utm_content=61005551';

export default function TradeMarxAttribution({ className = '' }) {
  return (
    <a href={TRADEMARX_ATTRIBUTION_URL} rel="noopener" className={`underline underline-offset-2 ${className}`} data-testid="trademarx-attribution">
      Trademark data powered by TradeMarx
    </a>
  );
}
