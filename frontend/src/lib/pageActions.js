// The boxes a page starts with when it is ticked. A page's "off_actions" (Delete or Approve on some
// pages) are offered, but an admin has to tick them on purpose.
export const startingActions = (page) =>
  (page.actions || []).filter((action) => !(page.off_actions || []).includes(action));
