import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { ThemeProvider } from "./context/ThemeContext";
import { ToastProvider } from "./context/ToastContext";
import AppRoutes from "./routes/AppRoutes";
import "@fontsource-variable/google-sans";
import "@fontsource-variable/jetbrains-mono";
import "./styles/variables.css";
import "./styles/global.css";
import "./styles/layout.css";
import "./styles/page.css";
import "./styles/migrations.css";
import "./styles/auth.css";
import "./styles/workbench.css";
import "./styles/dashboard.css";
import "./styles/settings.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <ToastProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </ToastProvider>
    </ThemeProvider>
  </StrictMode>
);
