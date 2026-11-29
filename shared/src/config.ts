// Build-time configuration from the root .env (names in .env.example).
export const config = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL as string,
  webBaseUrl: import.meta.env.VITE_WEB_BASE_URL as string,
  examplePostId: import.meta.env.VITE_EXAMPLE_POST_ID as string,
  // Not in .env.example: compiled in from the CI run's commit (buildCommit in shared/vite/vite-base.mjs).
  buildCommit: import.meta.env.VITE_BUILD_COMMIT as string,
  firebase: {
    apiKey: import.meta.env.VITE_FIREBASE_API_KEY as string,
    authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN as string,
    projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID as string,
    appId: import.meta.env.VITE_FIREBASE_APP_ID as string,
  },
} as const;
