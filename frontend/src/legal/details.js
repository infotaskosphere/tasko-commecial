// The business details shown on the Terms, Privacy, Refund and Support pages. Change them here only.
// A detail written in [square brackets] is shown highlighted on the page, as still to be filled in.
export const DETAILS = {
  company: "Prodigist Ventures Private Limited",
  address: "Rajeshwar Apartment, 103-104, Athugar Street, near Kailash Restaurant, Kharwawad, Nanpura, Surat, Gujarat 395001",
  gstin: "24AALCP5501B1ZW",
  email: "info.onenexa@gmail.com",
  hours: "Working days, 11:00 am to 6:30 pm (Indian time)",
  team: "OneNexa Support Team",
  court: "Surat, Gujarat",
  effective: "31 December 2026",
};

export const fill = (text) => String(text).replace(/\{(\w+)\}/g, (all, key) => DETAILS[key] ?? all);
