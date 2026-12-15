import { logger } from "../utils/logger";

export type FaultName =
  | "apiFailure"
  | "apiLatency"
  | "dbUnavailable"
  | "slowQuery"
  | "poolSaturation"
  | "paymentFailure"
  | "deploymentRegression"
  | "jobFailure";

export interface FaultConfig {
  // apiFailure / apiLatency
  routes?: string[]; // e.g. ["/api/orders", "/api/products/:id"] - supports ":param" segments
  statusCode?: number;
  // apiLatency / jobFailure
  delayMs?: number;
  // slowQuery
  delayMsPerQuery?: number;
  // poolSaturation
  maxConcurrent?: number;
  // paymentFailure
  mode?: "unavailable" | "error500" | "timeout";
  // jobFailure
  jobTypes?: string[];
  failRate?: number; // 0..1
  // general
  [key: string]: unknown;
}

interface FaultEntry {
  name: FaultName;
  config: FaultConfig;
  activatedAt: string;
  activatedBy: string;
  expiresAt: string | null; // ISO; null = until reset
}

const VALID_FAULTS: FaultName[] = [
  "apiFailure",
  "apiLatency",
  "dbUnavailable",
  "slowQuery",
  "poolSaturation",
  "paymentFailure",
  "deploymentRegression",
  "jobFailure",
];

/**
 * In-memory fault state. Single-process demo store - intentional and documented.
 * All mutations are logged for auditability by OpsPilot.
 */
class FaultStore {
  private faults = new Map<FaultName, FaultEntry>();

  activate(name: FaultName, config: FaultConfig, ttlMs: number | null, activatedBy: string): FaultEntry {
    this.sweep();
    const existing = this.faults.get(name);
    const entry: FaultEntry = {
      name,
      config,
      activatedAt: new Date().toISOString(),
      activatedBy,
      expiresAt: ttlMs ? new Date(Date.now() + ttlMs).toISOString() : null,
    };
    this.faults.set(name, entry);
    logger.warn("fault activated", {
      fault: name,
      config,
      ttlMs,
      expiresAt: entry.expiresAt,
      actor: activatedBy,
      replacedExisting: Boolean(existing),
    });
    return entry;
  }

  deactivate(name: FaultName, actor: string): boolean {
    const existed = this.faults.delete(name);
    if (existed) {
      logger.warn("fault deactivated", { fault: name, actor });
    }
    return existed;
  }

  reset(actor: string): string[] {
    const names = [...this.faults.keys()];
    this.faults.clear();
    logger.warn("all faults reset", { actor, cleared: names });
    return names;
  }

  get(name: FaultName): FaultEntry | undefined {
    this.sweep();
    return this.faults.get(name);
  }

  isActive(name: FaultName): boolean {
    return this.get(name) !== undefined;
  }

  list(): FaultEntry[] {
    this.sweep();
    return [...this.faults.values()];
  }

  private sweep(): void {
    const now = Date.now();
    for (const [name, entry] of this.faults) {
      if (entry.expiresAt && new Date(entry.expiresAt).getTime() <= now) {
        this.faults.delete(name);
        logger.warn("fault expired", { fault: name, expiresAt: entry.expiresAt });
      }
    }
  }
}

export const faultStore = new FaultStore();
export { VALID_FAULTS };

/** Match a request path against a route pattern like "/api/orders/:id". */
export function routeMatches(pattern: string, path: string): boolean {
  const p = pattern.split("/").filter(Boolean);
  const a = path.split("/").filter(Boolean);
  if (p.length !== a.length) return false;
  return p.every((seg, i) => seg.startsWith(":") || seg === a[i]);
}

export function pathMatchesAny(patterns: string[] | undefined, path: string): boolean {
  if (!patterns || patterns.length === 0) return true; // applies to all routes
  return patterns.some((pat) => routeMatches(pat, path));
}
