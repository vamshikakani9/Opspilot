import { useEffect, useState } from "react";
import { PHOTOS } from "./content/product.js";

/** Tells whether the visitor asked their system for less motion. */
export function prefersReducedMotion() {
  return typeof window !== "undefined" && !!window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Returns the caption with words revealed one at a time (all of it at once for reduced motion), restarting when the text changes. */
export function useWordByWord(text, ms = 260) {
  const words = text.split(" ");
  const [n, setN] = useState(prefersReducedMotion() ? words.length : 0);
  useEffect(() => {
    if (prefersReducedMotion()) { setN(words.length); return undefined; }
    setN(0);
    const timer = setInterval(() => setN((v) => (v >= words.length ? v : v + 1)), ms);
    return () => clearInterval(timer);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return words.slice(0, n).join(" ");
}

/** A detailed drawing of the Lumo glasses with soft light; decorative, so hidden from screen readers. */
export function GlassesArt() {
  return (
    <svg className="art-glasses" viewBox="0 0 800 300" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id="g-glow" cx="50%" cy="50%" r="60%"><stop offset="0" stopColor="#ccff4d" stopOpacity="0.35" /><stop offset="1" stopColor="#ccff4d" stopOpacity="0" /></radialGradient>
        <linearGradient id="g-lens" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#2b3342" /><stop offset="0.55" stopColor="#10131a" /><stop offset="1" stopColor="#1d2a1a" /></linearGradient>
        <linearGradient id="g-frame" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#4a5163" /><stop offset="1" stopColor="#0d0f14" /></linearGradient>
      </defs>
      <ellipse cx="400" cy="150" rx="380" ry="130" fill="url(#g-glow)" />
      <path d="M40 120 Q20 118 14 96" stroke="url(#g-frame)" strokeWidth="14" strokeLinecap="round" fill="none" />
      <path d="M760 120 Q780 118 786 96" stroke="url(#g-frame)" strokeWidth="14" strokeLinecap="round" fill="none" />
      <rect x="44" y="84" width="320" height="170" rx="78" fill="url(#g-frame)" />
      <rect x="436" y="84" width="320" height="170" rx="78" fill="url(#g-frame)" />
      <rect x="58" y="98" width="292" height="142" rx="66" fill="url(#g-lens)" />
      <rect x="450" y="98" width="292" height="142" rx="66" fill="url(#g-lens)" />
      <path d="M364 130 Q400 100 436 130" stroke="url(#g-frame)" strokeWidth="14" fill="none" strokeLinecap="round" />
      <path d="M90 130 Q150 108 250 118" stroke="#ffffff" strokeOpacity="0.28" strokeWidth="6" strokeLinecap="round" fill="none" />
      <path d="M482 130 Q542 108 642 118" stroke="#ffffff" strokeOpacity="0.28" strokeWidth="6" strokeLinecap="round" fill="none" />
      <circle cx="68" cy="112" r="6" fill="#ccff4d" /><circle cx="68" cy="112" r="11" fill="none" stroke="#ccff4d" strokeOpacity="0.4" />
      <rect x="230" y="190" width="90" height="10" rx="5" fill="#ccff4d" fillOpacity="0.8" />
    </svg>
  );
}

/** The hero picture: the glasses drawing with the live translation caption (or a real photo when one is set in product.js). */
export function HeroVisual({ children }) {
  return (
    <div className="hero-visual">
      {PHOTOS.hero ? <img src={PHOTOS.hero} alt="A person wearing Lumo glasses" className="hero-img" /> : <GlassesArt />}
      {children}
    </div>
  );
}

/** A landmark outline with a caption bubble, for the "Ask what you see" tile (or a real photo when one is set). */
export function LandmarkArt() {
  if (PHOTOS.landmark) return <img src={PHOTOS.landmark} alt="Lumo looking at a landmark" className="tile-img" />;
  return (
    <svg className="art-landmark" viewBox="0 0 400 240" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
      <rect width="400" height="240" fill="#ddd8cc" />
      <circle cx="320" cy="50" r="26" fill="#ccff4d" opacity="0.8" />
      <path d="M0 200 H400 V240 H0Z" fill="#c9c3b5" />
      <path d="M110 200 V120 H290 V200Z" fill="none" stroke="#07080b" strokeWidth="3" />
      <path d="M130 120 Q200 30 270 120" fill="none" stroke="#07080b" strokeWidth="3" />
      <path d="M200 52 V28 M192 36 H208" stroke="#07080b" strokeWidth="3" strokeLinecap="round" />
      {[140, 180, 220, 260].map((x) => <path key={x} d={`M${x} 200 V150 Q${x} 138 ${x + 8} 138 Q${x + 16} 138 ${x + 16} 150 V200`} fill="none" stroke="#07080b" strokeWidth="2" />)}
      <rect x="60" y="150" width="46" height="50" fill="none" stroke="#07080b" strokeWidth="2" />
      <rect x="294" y="150" width="46" height="50" fill="none" stroke="#07080b" strokeWidth="2" />
      <path d="M175 118 L200 92 L225 118" fill="none" stroke="#07080b" strokeOpacity="0.35" strokeWidth="2" strokeDasharray="4 5" />
    </svg>
  );
}

/** A battery drawing, filled most of the way, for the battery tile. */
export function BatteryArt() {
  return (
    <svg className="art-battery" viewBox="0 0 120 56" aria-hidden="true" focusable="false">
      <rect x="2" y="6" width="100" height="44" rx="10" fill="none" stroke="#ccff4d" strokeWidth="3" />
      <rect x="104" y="20" width="10" height="16" rx="3" fill="#ccff4d" />
      <rect x="9" y="13" width="72" height="30" rx="6" fill="#ccff4d" />
      <path d="M52 16 L40 30 H50 L46 42 L62 26 H52Z" fill="#07080b" />
    </svg>
  );
}
