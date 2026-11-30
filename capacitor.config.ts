import type { CapacitorConfig } from "@capacitor/cli";

const serverUrl = process.env.CAPACITOR_SERVER_URL;
// Live-reload / remote server URLs are a dev-only convenience: only HTTPS agroai.live is allowed
// in a release, and cleartext is never enabled unless explicitly requested for local dev.
if (serverUrl && process.env.NODE_ENV === "production" && !/^https:\/\/(www\.)?agroai\.live(\/|$)/.test(serverUrl)) {
  throw new Error("CAPACITOR_SERVER_URL must be https://agroai.live in production builds");
}

const config: CapacitorConfig = {
  appId: "com.agroai.kisan",
  appName: "Agro AI",
  webDir: "agro-ai-app/dist",
  ...(serverUrl
    ? {
        server: {
          url: serverUrl,
          cleartext: process.env.CAPACITOR_ALLOW_CLEARTEXT === "true",
          androidScheme: "https",
        },
      }
    : {
        server: {
          androidScheme: "https",
        },
      }),
  android: {
    backgroundColor: "#FFF8EC",
    allowMixedContent: false,
    // webContentsDebuggingEnabled is left at Capacitor's default: on only for debuggable builds.
  },
  ios: {
    backgroundColor: "#FFF8EC",
    contentInset: "always",
  },
};

export default config;
