/**
 * Environment configuration.
 *
 * All AWS values come from Vite env vars (`VITE_*`) and are injected at
 * build time. Nothing here contains credentials — the app uses Cognito
 * user-pool auth (public client id only) and a bearer-token API.
 *
 * When the Cognito/API values are absent the app still runs: auth pages
 * render a configuration-required notice instead of fake sign-in.
 */

export interface AppConfig {
  region: string;
  userPoolId: string;
  userPoolClientId: string;
  apiBaseUrl: string;
}

function env(name: string): string {
  // Vite exposes env vars on import.meta.env; fall back to process.env
  // for tests/non-Vite contexts.
  const meta = (import.meta as ImportMeta & {
    env?: Record<string, string | undefined>;
  }).env;
  const nodeEnv = (
    globalThis as { process?: { env?: Record<string, string | undefined> } }
  ).process?.env;
  // process.env first so test stubs (vi.stubEnv) win over .env-file
  // values loaded into import.meta.env; in the browser process.env is
  // absent and import.meta.env (Vite-injected) is used.
  return nodeEnv?.[name] ?? meta?.[name] ?? '';
}

export function getConfig(): AppConfig {
  return {
    region: env('VITE_AWS_REGION'),
    userPoolId: env('VITE_COGNITO_USER_POOL_ID'),
    userPoolClientId: env('VITE_COGNITO_CLIENT_ID'),
    apiBaseUrl: env('VITE_API_BASE_URL').replace(/\/+$/, ''),
  };
}

/** Auth + API are usable only when every value is present. */
export function isConfigured(cfg: AppConfig = getConfig()): boolean {
  return Boolean(
    cfg.region &&
      cfg.userPoolId &&
      cfg.userPoolClientId &&
      cfg.apiBaseUrl,
  );
}

/** Human-readable list of missing variables, for the config notice. */
export function missingConfigVars(cfg: AppConfig = getConfig()): string[] {
  const missing: string[] = [];
  if (!cfg.region) missing.push('VITE_AWS_REGION');
  if (!cfg.userPoolId) missing.push('VITE_COGNITO_USER_POOL_ID');
  if (!cfg.userPoolClientId) missing.push('VITE_COGNITO_CLIENT_ID');
  if (!cfg.apiBaseUrl) missing.push('VITE_API_BASE_URL');
  return missing;
}
