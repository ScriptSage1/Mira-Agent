import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import { Theme } from "@astryxdesign/core/theme";
import { LinkProvider } from "@astryxdesign/core/Link";
import { themes, defaultThemeSlug } from "./astryx-themes";
import { RouterAnchor } from "./components/ui";
import App from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Theme theme={themes[defaultThemeSlug]} mode="light">
      <BrowserRouter>
        <LinkProvider component={RouterAnchor as never}>
          <App />
        </LinkProvider>
      </BrowserRouter>
    </Theme>
  </StrictMode>,
);
