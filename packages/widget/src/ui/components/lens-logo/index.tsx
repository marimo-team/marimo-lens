import { Mark } from "@marimo-lens/brand";
import { create, props as styleProps } from "@stylexjs/stylex";

import { useLensTheme } from "../../theme";

export function LensLogo() {
  return (
    <Mark {...styleProps(logoStyles.mark)} theme={useLensTheme()} width={26} aria-hidden={true} />
  );
}

const logoStyles = create({
  mark: {
    display: "block",
  },
});
