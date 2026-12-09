import { initServiceControl } from "./features/service-control.js";
import { initTheme } from "./features/theme.js";

initTheme();
initServiceControl({ standalone: true });