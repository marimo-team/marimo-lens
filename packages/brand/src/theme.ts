export type Theme = "light" | "dark";

/** The colors of the brand on a light and on a dark ground. */
export const palettes = {
  light: {
    ground: "#ffffff",
    ink: "#0f172a",
    muted: "#64748b",
    ring: "#1d7363",
    frame: "#0880ea",
  },
  dark: {
    ground: "#181c1a",
    ink: "#f7faf8",
    muted: "#aab2af",
    ring: "#cad996",
    frame: "#2a96f2",
  },
} satisfies Record<Theme, Record<string, string>>;
