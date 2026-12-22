import { createApp } from "vue";
import "element-plus/dist/index.css";
import App from "./App.vue";
import "./style.css";
import { initPwa } from "./pwa";

createApp(App).mount("#app");
initPwa();
