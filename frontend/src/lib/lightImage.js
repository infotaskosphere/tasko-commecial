// The large logos have a much smaller WebP copy beside them in public/. Saved website settings, emails and
// documents still name the PNG, so a screen that draws whatever it was given asks for the copy here.
const WITH_COPY = new Set([
  '/clientsync-logo-dark.png', '/clientsync-logo-light.png', '/compligenie-logo.png', '/finix-icon.png',
  '/finix-logo.png', '/leadsense-logo.png', '/meetrix/meetrix-logo-light.png', '/meetrix/meetrix-logo.png',
  '/onenexa-logo.png', '/people-matrix-logo.png',
]);

export const lighter = (src) => (WITH_COPY.has(src) ? `${src.slice(0, -4)}.webp` : src);
