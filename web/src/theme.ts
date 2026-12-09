import { createTheme } from "@mantine/core";

// App-wide look and feel. Change colors, fonts, radius, etc. here.
// Reference: https://mantine.dev/theming/theme-object/
export const theme = createTheme({
  primaryColor: "indigo",
  // Checkboxes, switches, radios, and chips show the pointing hand (see also globals.css).
  cursorType: "pointer",
  defaultRadius: "md",
  fontFamily:
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
});
