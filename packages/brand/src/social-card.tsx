import type { ReactNode } from "react";

import { HorizontalLockup } from "./lockups.tsx";
import { palettes } from "./theme.ts";

export const CARD = { width: 1200, height: 630 };

const { ground, ink, muted, ring, frame } = palettes.dark;
const SIDE = 64;

/**
 * The image a link to the project unfolds into: a histogram whose spike is
 * selected, with the dock at rest beside the logo.
 *
 * Its layout keeps to what Satori supports, and expects Rubik and PT Sans.
 */
export function SocialCard({ title }: { title: string }) {
  return (
    <div
      style={{
        ...CARD,
        position: "relative",
        display: "flex",
        backgroundColor: ground,
        color: ink,
      }}
    >
      <svg
        viewBox={`0 0 ${CARD.width} ${CARD.height}`}
        {...CARD}
        style={{ position: "absolute", top: 0, left: 0 }}
      >
        <Histogram />
      </svg>
      <div
        style={{
          position: "absolute",
          top: 60,
          left: SIDE - 4,
          fontFamily: "Rubik",
          fontSize: 94,
          letterSpacing: "-0.03em",
          lineHeight: 1.04,
          whiteSpace: "pre",
        }}
      >
        {title}
      </div>
      <div
        style={{
          position: "absolute",
          right: SIDE,
          bottom: 60,
          left: SIDE - 4,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <HorizontalLockup theme="dark" height={62} />
        <Dock />
      </div>
    </div>
  );
}

const BASELINE = 448;
const STEP = 30;
const BAR = 18;
const BARS = [
  26, 38, 41, 60, 84, 118, 138, 140, 128, 112, 84, 66, 54, 65, 72, 78, 82, 96, 91, 88, 76, 80, 67,
  50, 34, 33, 22, 19, 15, 62, 350, 118, 28, 45, 58, 70,
];
const SELECTED = { from: 29, to: 31 };

/** Bars of one distribution, with the bins around its spike selected. */
function Histogram() {
  const gap = STEP - BAR;
  const x = SIDE + SELECTED.from * STEP - gap / 2;
  const width = (SELECTED.to - SELECTED.from + 1) * STEP;
  const height = Math.max(...BARS) + 40;
  const y = BASELINE + 20 - height;
  return (
    <>
      {BARS.map((bar, index) => (
        <path
          key={index}
          d={`M${SIDE + index * STEP} ${BASELINE}v${4 - bar}q0-4 4-4h${BAR - 8}q4 0 4 4v${bar - 4}z`}
          fill={index >= SELECTED.from && index <= SELECTED.to ? ring : "#4a5d51"}
        />
      ))}
      <Frame x={x} y={y} width={width} height={height} />
      <path
        d="M0 0v17l4.6-4 3 7 3.2-1.4-3-6.8 6.2-.4z"
        transform={`translate(${x + width + 3} ${y + 3}) scale(2.3)`}
        fill={ink}
        stroke={ground}
        strokeWidth={1.5}
        strokeLinejoin="round"
      />
    </>
  );
}

const STROKE = 4.5;
const HANDLE = 20;

/** The frame of the mark, stretched to a selection. */
function Frame({ x, y, width, height }: Record<"x" | "y" | "width" | "height", number>) {
  return (
    <>
      <g stroke={frame} strokeWidth={STROKE} strokeLinecap="round">
        {[y, y + height].map((row) => (
          <path key={`row-${row}`} {...dashes(width)} transform={`translate(${x} ${row})`} />
        ))}
        {[x, x + width].map((column) => (
          <path
            key={`column-${column}`}
            {...dashes(height)}
            transform={`matrix(0 1 1 0 ${column} ${y})`}
          />
        ))}
      </g>
      <g fill={frame}>
        {[x, x + width].flatMap((column) =>
          [y, y + height].map((row) => (
            <rect
              key={`${column}-${row}`}
              x={column - HANDLE / 2}
              y={row - HANDLE / 2}
              width={HANDLE}
              height={HANDLE}
              rx={HANDLE / 8}
            />
          )),
        )}
      </g>
    </>
  );
}

/** Dashes along an edge that begin and end one gap away from its handles. */
function dashes(edge: number) {
  const start = HANDLE / 2 + 9;
  const length = edge - 2 * start;
  const count = Math.max(2, Math.round((length / 12 + 1) / 2));
  const dash = length / (2 * count - 1);
  return { d: `M${start} 0h${length}`, strokeDasharray: `${dash} ${dash}` };
}

const DOCK = 1.55;

/** The dock as the widget shows it in dark mode, with its Lucide icons. */
function Dock() {
  return (
    <div
      style={{
        position: "relative",
        display: "flex",
        width: 179 * DOCK,
        height: 40 * DOCK,
        boxSizing: "border-box",
        border: "2px solid #3e4541",
        borderRadius: 8 * DOCK,
        backgroundColor: "#111513",
        color: ink,
        fontFamily: "PT Sans",
        fontSize: 13 * DOCK,
        lineHeight: 1,
      }}
    >
      <Icon x={6} size={14} color={muted}>
        <path d="M9 5h.01M9 12h.01M9 19h.01M15 5h.01M15 12h.01M15 19h.01" strokeWidth={3.5} />
      </Icon>
      <Icon x={34} size={16} color={ink}>
        <path d="M4.037 4.688a.495.495 0 0 1 .651-.651l16 6.5a.5.5 0 0 1-.063.947l-6.124 1.58a2 2 0 0 0-1.438 1.435l-1.579 6.126a.5.5 0 0 1-.947.063z" />
      </Icon>
      <div style={{ position: "absolute", top: 12.5 * DOCK, left: 55 * DOCK }}>Select</div>
      <div
        style={{
          position: "absolute",
          top: 11 * DOCK,
          left: 103 * DOCK,
          width: 2,
          height: 16 * DOCK,
          backgroundColor: "#3e4541",
        }}
      />
      <Icon x={115} size={18} color={muted}>
        <path d="M3 5h.01M3 12h.01M3 19h.01M8 5h13M8 12h13M8 19h13" />
      </Icon>
      <Icon x={151} size={16} color={muted}>
        <path d="m6 9 6 6 6-6" />
      </Icon>
    </div>
  );
}

function Icon({
  x,
  size,
  color,
  children,
}: {
  x: number;
  size: number;
  color: string;
  children: ReactNode;
}) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size * DOCK}
      height={size * DOCK}
      fill="none"
      stroke={color}
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      style={{ position: "absolute", top: (20 - size / 2) * DOCK - 2, left: x * DOCK - 2 }}
    >
      {children}
    </svg>
  );
}
