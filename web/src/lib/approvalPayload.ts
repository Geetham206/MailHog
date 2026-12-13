// Normalises config-change and runbook-action approval payloads for display (TF-9).
// config_change payloads carry key/scope/env/old_value/new_value at the top level; runbook_action payloads
// nest them under `config_change` and add runbook_title/params. Keep this module free of React and
// imports so it runs under `node --test` (npm run test).

export type Payload = Record<string, unknown>;

export interface ConfigChangeView {
  key?: string;
  scope?: string;
  env?: string;
  action?: string;
  runbook?: string;
  params: [string, string][];
  before?: unknown;
  after?: unknown;
  rationale?: string;
}

const isObj = (v: unknown): v is Payload => typeof v === "object" && v !== null && !Array.isArray(v);

export function configChangeView(p: Payload): ConfigChangeView {
  const cc: Payload = isObj(p.config_change) ? p.config_change : {};
  const pick = (...keys: string[]): unknown => {
    for (const src of [p, cc]) {
      for (const k of keys) {
        if (src[k] !== undefined && src[k] !== null) return src[k];
      }
    }
    return undefined;
  };
  const str = (...keys: string[]) => {
    const v = pick(...keys);
    return v === undefined ? undefined : String(v);
  };
  const params = isObj(p.params) ? Object.entries(p.params).map(([k, v]) => [k, String(v)] as [string, string]) : [];
  return {
    key: str("key"),
    scope: str("scope"),
    env: str("env"),
    action: str("action"),
    runbook: str("runbook_title", "runbook_id"),
    params,
    before: pick("before", "current", "old_value", "current_value"),
    after: pick("after", "value", "new_value", "proposed_value"),
    rationale: str("rationale"),
  };
}
