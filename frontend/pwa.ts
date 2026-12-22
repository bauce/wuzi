import { ref } from "vue";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

export const offline = ref(
  typeof navigator !== "undefined" ? !navigator.onLine : false,
);
export const updateAvailable = ref(false);
export const canInstall = ref(false);

let deferredPrompt: BeforeInstallPromptEvent | null = null;
let waitingWorker: ServiceWorker | null = null;
let reloading = false;
let initialized = false;

function isStandalone(): boolean {
  if (typeof window === "undefined") return false;
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    (window.navigator as Navigator & { standalone?: boolean }).standalone ===
      true
  );
}

export function initPwa() {
  if (initialized || typeof window === "undefined") return;
  initialized = true;

  window.addEventListener("online", () => {
    offline.value = false;
  });
  window.addEventListener("offline", () => {
    offline.value = true;
  });

  if (!isStandalone()) {
    window.addEventListener("beforeinstallprompt", (ev) => {
      ev.preventDefault();
      deferredPrompt = ev as BeforeInstallPromptEvent;
      canInstall.value = true;
    });
  }

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    canInstall.value = false;
  });

  if (!("serviceWorker" in navigator) || !import.meta.env.PROD) return;

  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (reloading) return;
    reloading = true;
    window.location.reload();
  });

  window.addEventListener("load", async () => {
    try {
      const reg = await navigator.serviceWorker.register("/sw.js", {
        scope: "/",
      });

      if (reg.waiting && navigator.serviceWorker.controller) {
        waitingWorker = reg.waiting;
        updateAvailable.value = true;
      }

      reg.addEventListener("updatefound", () => {
        const next = reg.installing;
        if (!next) return;
        next.addEventListener("statechange", () => {
          if (
            next.state === "installed" &&
            navigator.serviceWorker.controller
          ) {
            waitingWorker = next;
            updateAvailable.value = true;
          }
        });
      });

      const checkUpdate = () => {
        reg.update().catch(() => {});
      };
      window.setInterval(checkUpdate, 30 * 60 * 1000);
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") checkUpdate();
      });
    } catch (err) {
      console.warn("[PWA] Service Worker registration failed:", err);
    }
  });
}

export function applyUpdate() {
  if (waitingWorker) {
    waitingWorker.postMessage({ type: "SKIP_WAITING" });
  } else {
    window.location.reload();
  }
}

export function dismissUpdate() {
  updateAvailable.value = false;
}

export async function promptInstall() {
  if (!deferredPrompt) return;
  const ev = deferredPrompt;
  deferredPrompt = null;
  canInstall.value = false;
  try {
    await ev.prompt();
    await ev.userChoice;
  } catch {
    // Ignore cancelled or failed prompt
  }
}
