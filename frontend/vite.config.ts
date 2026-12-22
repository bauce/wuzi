import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";
import vue from "@vitejs/plugin-vue";

function pwaStampPlugin(): Plugin {
  return {
    name: "jq-pwa-stamp",
    apply: "build",
    closeBundle() {
      const distDir = fileURLToPath(new URL("./dist", import.meta.url));
      const swPath = path.join(distDir, "sw.js");
      if (!fs.existsSync(swPath)) return;

      const assetsDir = path.join(distDir, "assets");
      const hashedAssets = fs.existsSync(assetsDir)
        ? fs
            .readdirSync(assetsDir)
            .filter((f) => /\.(js|css|woff2?|png|svg)$/i.test(f))
            .sort()
            .map((f) => `/assets/${f}`)
        : [];

      const precache = [
        "/",
        "/index.html",
        "/offline.html",
        "/manifest.webmanifest",
        "/icons/icon.svg",
        "/icons/icon-192.png",
        "/icons/icon-512.png",
        "/icons/icon-maskable-512.png",
        "/icons/apple-touch-icon.png",
        ...hashedAssets,
      ];

      const hash = createHash("sha256")
        .update(precache.join("|"))
        .digest("hex")
        .slice(0, 10);

      const raw = fs.readFileSync(swPath, "utf-8");
      const stamped = raw
        .replaceAll("__PWA_CACHE__", `jq-stock-${hash}`)
        .replaceAll("__PWA_PRECACHE__", JSON.stringify(precache, null, 2));
      fs.writeFileSync(swPath, stamped, "utf-8");
    },
  };
}

export default defineConfig({
  plugins: [vue(), pwaStampPlugin()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
