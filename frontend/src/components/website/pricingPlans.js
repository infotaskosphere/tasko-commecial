// Plan names used when Website Studio has nothing saved (or the saved website cannot be read), and by the Studio's
// ready-made pricing sections. They carry no amount on purpose: the only prices visitors see are the ones saved in
// Website Studio, so an old price can never come back.
const plan = (name, description, featured = false) => ({ name, price: "Ask for price", period: "", description, featured });

export const plansWithoutPrice = () => [
  plan("Starter Suite", "Any Three modules with AI integration"),
  plan("Professional Suite", "Customise Any Five modules with AI integration", true),
  plan("Enterprise Custom", "All the modules with AI integration"),
];

// The launch offer above the plans. It goes away by itself after the last day (Indian time), and can be switched off
// earlier in Website Studio → Pricing (data.launchOffer = false), for example once all places are taken.
export const LAUNCH_OFFER = Object.freeze({
  label: "Launch offer",
  price: "₹6,000",
  period: "for a full year",
  details: "GST included, for the Owner + 10 users",
  limit: "First 105 customers, till 15 January 2027",
  button: "Apply now",
  href: "/onboard?plan=Launch%20offer",
  endsAt: "2027-01-15T23:59:59+05:30",
});

export const launchOfferIsOn = (data = {}, now = Date.now()) =>
  data.launchOffer !== false && now <= Date.parse(LAUNCH_OFFER.endsAt);
