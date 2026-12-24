import React from "react";
import { shownIdentity, IDENTITY } from "@/lib/userIdentity";

/**
 * UserAvatar — profile photo, or a flat male/female caricature when none is uploaded.
 *
 * Square by default (matches the app's square-corner design). Pass either a `user`
 * object or individual props. The caricature follows the Male/Female setting; with no
 * gender set a neutral silhouette is shown. Every part (face shape, hair style, hair
 * colour, skin tone, clothes, background) is derived from a per-user seed, so two
 * users of the same gender get visibly different avatars.
 */
const SKINS = ["#f1c7a8", "#e0ac8a", "#d6a28d", "#c68b6b", "#a8694a", "#8a5236"];
const BGS = ["#fbe6e1", "#e3f0fb", "#e6f6ea", "#fff3d6", "#ece6fb", "#e2f4f3", "#fde4ee", "#eef1f5"];
const HAIRS = ["#15171c", "#2b1d14", "#4a3020", "#6b4a2f", "#9a6b3f", "#b4897a", "#5b5f68", "#c9b79a"];
const BODIES = ["#0b1220", "#1b5f9c", "#33353c", "#7a2e3b", "#2f6f55", "#5b3f8c", "#b4651f", "#14161c"];

const hash = (s = "") => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; } return h >>> 0; };
// independent pick per "slot" so traits don't move together
const pick = (arr, seed, slot) => arr[hash(`${slot}:${seed}`) % arr.length];
const pickN = (n, seed, slot) => hash(`${slot}:${seed}`) % n;

export const normalizeGender = (g) => {
  const v = String(g || "").trim().toLowerCase();
  if (["m", "male", "man", "boy"].includes(v)) return "male";
  if (["f", "female", "woman", "girl"].includes(v)) return "female";
  return null;
};

function Caricature({ gender, seed }) {
  const skin = pick(SKINS, seed, "skin");
  const bg = pick(BGS, seed, "bg");
  const hair = pick(HAIRS, seed, "hair");
  const body = pick(BODIES, seed, "body");
  const style = pickN(5, seed, "style");
  const neck = pickN(3, seed, "neck"); // 0 plain, 1 collar/V, 2 round
  const glasses = pickN(4, seed, "glasses") === 0;
  const beard = gender === "male" && pickN(4, seed, "beard") === 0;

  if (!gender) {
    return (
      <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true" preserveAspectRatio="xMidYMid slice">
        <rect width="100" height="100" fill="#e8edf3" />
        <path d="M10 104 C12 78 30 70 50 70 C70 70 88 78 90 104 Z" fill="#94a3b8" />
        <ellipse cx="50" cy="42" rx="13" ry="15.5" fill="#b6c2d0" />
      </svg>
    );
  }

  const male = gender === "male";
  // hair paths: back layer (behind head) and front layer (fringe)
  const maleHair = [
    "M36 40 C33 22 44 17 52 18 C63 18 68 28 64 40 C60 32 54 30 47 30 C42 30 38 34 36 40 Z", // side part
    "M36 38 C34 24 42 18 50 18 C59 18 66 24 64 38 C58 30 42 30 36 38 Z",                      // short crop
    "M35 42 C30 20 46 12 56 16 C68 18 70 32 65 42 C62 30 50 26 42 30 C38 32 36 38 35 42 Z", // quiff
    "M37 36 C38 22 62 22 63 36 C57 30 43 30 37 36 Z",                                         // buzz
    "M35 44 C30 24 40 16 50 16 C60 16 70 24 65 44 C63 34 58 28 50 28 C42 28 37 34 35 44 Z", // fuller
  ];
  const femaleBack = [
    "M31 46 C28 24 39 16 50 16 C61 16 72 24 69 46 L71 76 L29 76 Z",   // long
    "M32 44 C29 24 40 16 50 16 C60 16 71 24 68 44 L69 60 L31 60 Z",   // bob
    "M33 44 C31 24 41 16 50 16 C59 16 69 24 67 44 L66 52 L34 52 Z",   // short
    "M30 46 C27 22 39 14 50 14 C61 14 73 22 70 46 L72 82 L28 82 Z",   // very long
    "M34 40 C32 22 42 14 50 14 C58 14 68 22 66 40 C70 34 74 40 68 50 C64 46 36 46 32 50 C26 40 30 34 34 40 Z", // bun-ish
  ];
  const femaleFront = [
    "M37 40 C38 26 62 26 63 40 C58 33 42 33 37 40 Z",
    "M36 40 C36 24 64 24 64 40 C60 30 50 36 44 30 C42 34 38 36 36 40 Z",
    "M37 38 C40 26 62 26 63 38 C56 32 46 34 37 38 Z",
  ];

  return (
    <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true" preserveAspectRatio="xMidYMid slice">
      <rect width="100" height="100" fill={bg} />
      {!male && <path d={femaleBack[style]} fill={hair} />}
      <rect x={male ? 43 : 44} y="54" width={male ? 14 : 12} height="18" fill={skin} />
      <path d="M10 104 C12 78 30 70 50 70 C70 70 88 78 90 104 Z" fill={body} />
      {neck === 1 && <path d={male ? "M40 71 L50 82 L60 71 L56 69 L50 75 L44 69 Z" : "M42 71 L50 90 L58 71 L54 69 L50 78 L46 69 Z"} fill="#f1f5f9" />}
      {neck === 2 && <path d="M41 70 C45 78 55 78 59 70 C55 68 45 68 41 70 Z" fill={skin} />}
      <ellipse cx="50" cy="42" rx={male ? 13 : 12.5} ry={male ? 15.5 : 15} fill={skin} />
      {beard && <path d="M37 44 C38 60 62 60 63 44 C60 52 40 52 37 44 Z" fill={hair} opacity=".92" />}
      <path d={male ? maleHair[style] : femaleFront[style % femaleFront.length]} fill={hair} />
      {glasses && (
        <g fill="none" stroke="#1e293b" strokeWidth="1.6">
          <rect x="39" y="38" width="9" height="7" rx="1.5" /><rect x="52" y="38" width="9" height="7" rx="1.5" /><path d="M48 41 H52" />
        </g>
      )}
    </svg>
  );
}

let _n = 0;
export default function UserAvatar({ user, name, photo, gender, size = 40, className = "", style, title, rounded = false, bare = false, noBadge = false }) {
  const uid = React.useMemo(() => `${++_n}`, []);
  const nm = name || user?.full_name || user?.name || user?.user_name || user?.email || "";
  const src = photo !== undefined ? photo : user?.profile_picture || user?.photo || user?.avatar || null;
  const g = normalizeGender(gender !== undefined ? gender : user?.gender);
  const seed = String(user?.id || user?._id || user?.email || nm || uid) + "|" + nm;
  const [broken, setBroken] = React.useState(false);
  React.useEffect(() => setBroken(false), [src]);
  const box = { width: size, height: size, minWidth: size, flex: `0 0 ${size}px`, ...style };
  const cls = `inline-block overflow-hidden ${rounded ? "rounded-full" : ""} ${className}`;
  const kind = shownIdentity(user);
  const ident = kind ? IDENTITY[kind] : null;
  const badge = Math.max(10, Math.round(size * 0.34));
  return (
    <span data-avatar className={`${cls} ${ident ? "relative" : ""}`}
      style={ident && !bare ? { ...box, boxShadow: `inset 0 0 0 ${size >= 56 ? 3 : 2}px ${ident.color}` } : box}
      title={title ? title : ident ? `${nm} · ${ident.label}` : nm}>
      {src && !broken
        ? <img src={src} alt={nm} className="block w-full h-full object-cover" style={{ objectPosition: "center" }} onError={() => setBroken(true)} />
        : <Caricature gender={g} seed={seed} />}
      {ident && !noBadge && (
        <span aria-hidden="true" className="absolute right-0 bottom-0 flex items-center justify-center"
          style={{ width: badge, height: badge, background: ident.color }}>
          <svg viewBox="0 0 24 24" width={badge * 0.66} height={badge * 0.66} fill="#fff"><path d="M3 8l4.5 4L12 5l4.5 7L21 8l-2 11H5L3 8z" /></svg>
        </span>
      )}
    </span>
  );
}
