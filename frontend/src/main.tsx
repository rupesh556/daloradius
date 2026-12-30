import "@fontsource/hanken-grotesk/400.css";
import "@fontsource/hanken-grotesk/500.css";
import "@fontsource/hanken-grotesk/600.css";
import "@fontsource/hanken-grotesk/700.css";
import "./styles.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { startTheme } from "./theme";

startTheme();
createRoot(document.getElementById("root")!).render(<App />);
