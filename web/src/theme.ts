import { Alert, createTheme, type MantineColorsTuple, Modal } from "@mantine/core";

const amber: MantineColorsTuple = [
  "#fdf6e9",
  "#f8e9cd",
  "#f1d39a",
  "#eabc66",
  "#e5ad4e",
  "#e0a548",
  "#c98f35",
  "#a87528",
  "#865c1c",
  "#644410",
];

// Mantine's dark scheme reads: 0 text, 2 dimmed, 4 borders, 5 hover, 6 surfaces, 7 page.
const dark: MantineColorsTuple = [
  "#eceef2",
  "#c3c8d2",
  "#9aa2b1",
  "#6b7382",
  "#333844",
  "#262a33",
  "#1c1f26",
  "#14161b",
  "#0f1116",
  "#0d0f13",
];

export const theme = createTheme({
  colors: { amber, dark },
  primaryColor: "amber",
  primaryShade: 5,
  autoContrast: true,
  fontFamily: '"Segoe UI", system-ui, sans-serif',
  headings: { fontFamily: "Georgia, serif", fontWeight: "600" },
  defaultRadius: 6,
  // Mantine's close buttons have no name of their own.
  components: {
    Alert: Alert.extend({ defaultProps: { closeButtonLabel: "Close" } }),
    Modal: Modal.extend({ defaultProps: { closeButtonProps: { "aria-label": "Close" } } }),
  },
});
