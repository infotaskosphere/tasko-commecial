import React from "react";

/**
 * UserAvatar — profile photo, or a flat male/female caricature when none is uploaded.
 *
 * Pass either a `user` object ({ full_name | name | user_name, profile_picture, gender })
 * or the individual props. The caricature follows the user's Male/Female setting;
 * with no gender set a neutral silhouette is shown. A few variants per gender are
 * picked deterministically from the name so a team doesn't all look identical.
 */
const SKIN = "#d6a28d";
const BG = "#fbe6e1";

const MALE = [
  { hair: "#15171c", body: "#0b1220", collar: "#ffffff" },
  { hair: "#22252c", body: "#33353c", collar: null },
  { hair: "#1b1d22", body: "#3a3c43", collar: "#e5e7eb" },
];
const FEMALE = [
  { hair: "#b4897a", body: "#1b5f9c", v: null },
  { hair: "#2a2330", body: "#14161c", v: "#ffffff" },
  { hair: "#3a3139", body: "#1b1d24", v: "#f1f5f9" },
];

const hash = (s = "") => { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0; return h; };

export const normalizeGender = (g) => {
  const v = String(g || "").trim().toLowerCase();
  if (["m", "male", "man", "boy"].includes(v)) return "male";
  if (["f", "female", "woman", "girl"].includes(v)) return "female";
  return null;
};

function Caricature({ gender, seed, uid }) {
  const clip = `ua-clip-${uid}`;
  if (gender === "male") {
    const c = MALE[hash(seed) % MALE.length];
    return (
      <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true">
        <defs><clipPath id={clip}><circle cx="50" cy="50" r="50" /></clipPath></defs>
        <g clipPath={`url(#${clip})`}>
          <rect width="100" height="100" fill={BG} />
          <rect x="43" y="54" width="14" height="18" fill={SKIN} />
          <path d="M10 104 C12 78 30 70 50 70 C70 70 88 78 90 104 Z" fill={c.body} />
          {c.collar && <path d="M40 71 L50 82 L60 71 L56 69 L50 75 L44 69 Z" fill={c.collar} />}
          <ellipse cx="50" cy="42" rx="13" ry="15.5" fill={SKIN} />
          <path d="M36 40 C33 22 44 17 52 18 C63 18 68 28 64 40 C60 32 54 30 47 30 C42 30 38 34 36 40 Z" fill={c.hair} />
        </g>
      </svg>
    );
  }
  if (gender === "female") {
    const c = FEMALE[hash(seed) % FEMALE.length];
    return (
      <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true">
        <defs><clipPath id={clip}><circle cx="50" cy="50" r="50" /></clipPath></defs>
        <g clipPath={`url(#${clip})`}>
          <rect width="100" height="100" fill={BG} />
          <path d="M31 46 C28 24 39 16 50 16 C61 16 72 24 69 46 L71 76 L29 76 Z" fill={c.hair} />
          <rect x="44" y="54" width="12" height="18" fill={SKIN} />
          <path d="M10 104 C12 78 30 70 50 70 C70 70 88 78 90 104 Z" fill={c.body} />
          {c.v && <path d="M42 71 L50 90 L58 71 L54 69 L50 78 L46 69 Z" fill={c.v} />}
          <ellipse cx="50" cy="42" rx="12.5" ry="15" fill={SKIN} />
          <path d="M37 40 C38 26 62 26 63 40 C58 33 42 33 37 40 Z" fill={c.hair} />
        </g>
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true">
      <defs><clipPath id={clip}><circle cx="50" cy="50" r="50" /></clipPath></defs>
      <g clipPath={`url(#${clip})`}>
        <rect width="100" height="100" fill="#e8edf3" />
        <path d="M10 104 C12 78 30 70 50 70 C70 70 88 78 90 104 Z" fill="#94a3b8" />
        <ellipse cx="50" cy="42" rx="13" ry="15.5" fill="#b6c2d0" />
      </g>
    </svg>
  );
}

let _n = 0;
export default function UserAvatar({ user, name, photo, gender, size = 40, className = "", style, title, rounded = true }) {
  const uid = React.useMemo(() => `${++_n}`, []);
  const nm = name || user?.full_name || user?.name || user?.user_name || user?.email || "";
  const src = photo !== undefined ? photo : user?.profile_picture || user?.photo || user?.avatar || null;
  const g = normalizeGender(gender !== undefined ? gender : user?.gender);
  const [broken, setBroken] = React.useState(false);
  React.useEffect(() => setBroken(false), [src]);
  const box = { width: size, height: size, minWidth: size, flex: `0 0 ${size}px`, ...style };
  const cls = `inline-block overflow-hidden ${rounded ? "rounded-full" : ""} ${className}`;
  return (
    <span data-avatar className={cls} style={box} title={title || nm}>
      {src && !broken
        ? <img src={src} alt={nm} className="w-full h-full object-cover rounded-full" onError={() => setBroken(true)} />
        : <Caricature gender={g} seed={nm || uid} uid={uid} />}
    </span>
  );
}
