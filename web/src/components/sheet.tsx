import type { CSSProperties } from "react";
import type { Placement, Size } from "@/lib/layout";

/** One printed side of paper. */
export type SheetContent = {
  paper: Size;
  pages: (Placement & { url: string | null })[];
  gray: boolean;
};

/** Draws a side of paper. Pages move to their new place when the settings change. */
export function Sheet({ paper, pages, gray }: SheetContent) {
  return (
    <div
      className="sheet"
      data-gray={gray}
      style={{ aspectRatio: `${paper.width} / ${paper.height}`, "--ratio": paper.width / paper.height } as CSSProperties}
    >
      {pages.map((p) => {
        // Before turning, so that the picture keeps its own shape.
        const [width, height] = p.turned ? [p.height, p.width] : [p.width, p.height];
        const style = {
          width: `${(width / paper.width) * 100}%`,
          height: `${(height / paper.height) * 100}%`,
          left: `${((p.x + (p.width - width) / 2) / paper.width) * 100}%`,
          top: `${((p.y + (p.height - height) / 2) / paper.height) * 100}%`,
          rotate: p.turned ? "90deg" : "0deg",
        } satisfies CSSProperties;
        return (
          <div key={p.page} className="sheet-page" style={style}>
            {p.url && <img src={p.url} alt="" draggable={false} />}
          </div>
        );
      })}
    </div>
  );
}

/** Stands for a document that this browser does not have. */
export function PlainSheet() {
  return (
    <div className="sheet plain-sheet" aria-hidden>
      <b />
      {[92, 86, 95, 70, 0, 90, 94, 60].map((width, i) => (
        <i key={i} style={{ width: `${width}%` }} />
      ))}
    </div>
  );
}

/** The example page on the sign-in screens. */
export function SampleSheet() {
  return (
    <svg className="sheet" viewBox="0 0 420 594" aria-hidden>
      <g fill="var(--ink)">
        <g fontSize="32" fontWeight="700" letterSpacing="-1">
          <text x="40" y="68">Why the tide</text>
          <text x="40" y="102">turns twice a day</text>
        </g>
        <g fontSize="11">
          <text x="40" y="136">The Moon pulls hardest on the side of the Earth</text>
          <text x="40" y="153">that faces it, and least on the far side. The sea</text>
          <text x="40" y="170">bulges on both, so most coasts pass through two</text>
          <text x="40" y="187">high tides every day.</text>
          <text x="40" y="492">The gap is a little over twelve</text>
          <text x="40" y="509">hours because the Moon</text>
          <text x="40" y="526">moves on while the Earth</text>
          <text x="40" y="543">turns.</text>
          <text x="220" y="492">Twice a month the Sun adds its</text>
          <text x="220" y="509">pull and the range grows.</text>
          <text x="220" y="526">These are the spring tides.</text>
        </g>
      </g>
      <g transform="translate(0 228)">
        <path d="M0 0H420V230H0Z" fill="var(--cyan-soft)" />
        <circle cx="260" cy="52" r="30" fill="#ffdd00" />
        <path d="M0 150C40 90 80 90 120 150C160 210 200 210 240 150C280 90 320 90 360 150C400 210 400 200 420 186V230H0Z" fill="#00aeef" />
        <path d="M0 184C50 150 90 160 140 188C190 216 240 214 290 186C340 158 380 170 420 196V230H0Z" fill="#006688" />
        <path d="M60 104V62M340 121V104" stroke="#e5007d" strokeWidth="1.5" />
        <circle cx="60" cy="106" r="4" fill="#e5007d" />
        <circle cx="340" cy="121" r="4" fill="#e5007d" />
        <g fontSize="10" fontWeight="600" fill="var(--ink)">
          <text x="34" y="54">High, 06:10</text>
          <text x="312" y="96">High, 18:35</text>
        </g>
      </g>
    </svg>
  );
}
