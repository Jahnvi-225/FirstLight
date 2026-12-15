import { config } from "../config";
import { logger } from "../utils/logger";
import {
  paymentRequestsTotal,
  paymentFailuresTotal,
  paymentDuration,
} from "../monitoring/metrics";
import { getPaymentFailureMode } from "../fault-simulation/scenarios";

export class PaymentError extends Error {
  constructor(message: string, public code: string) {
    super(message);
    this.name = "PaymentError";
  }
}

/**
 * Client for the standalone mock-payment-service container.
 * Scenario 6 (paymentFailure) makes calls fail in a controlled way.
 */
export async function chargePayment(params: {
  orderNumber: string;
  amountCents: number;
  currency?: string;
  cardToken?: string;
}): Promise<{ paymentRef: string }> {
  const mode = getPaymentFailureMode();
  const started = process.hrtime.bigint();

  if (mode) {
    paymentRequestsTotal.inc({ result: "failure" });
    paymentFailuresTotal.inc();
    if (mode === "timeout") {
      await new Promise((r) => setTimeout(r, 8000));
    }
    throw new PaymentError(
      `Payment service failure (simulated: ${mode})`,
      mode === "unavailable" ? "PAYMENT_UNAVAILABLE" : "PAYMENT_ERROR"
    );
  }

  try {
    const res = await fetch(`${config.paymentServiceUrl}/charge`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        orderNumber: params.orderNumber,
        amountCents: params.amountCents,
        currency: params.currency ?? "USD",
        cardToken: params.cardToken ?? "tok_visa_demo",
      }),
      signal: AbortSignal.timeout(5000),
    });
    const durationSec = Number(process.hrtime.bigint() - started) / 1e9;
    paymentDuration.observe(durationSec);

    if (!res.ok) {
      paymentRequestsTotal.inc({ result: "failure" });
      paymentFailuresTotal.inc();
      throw new PaymentError(`Payment service returned ${res.status}`, "PAYMENT_ERROR");
    }
    const body = (await res.json()) as { paymentRef: string };
    paymentRequestsTotal.inc({ result: "success" });
    return body;
  } catch (err) {
    if (err instanceof PaymentError) throw err;
    paymentRequestsTotal.inc({ result: "failure" });
    paymentFailuresTotal.inc();
    logger.warn("payment service call failed", {
      orderNumber: params.orderNumber,
      error: err instanceof Error ? err.message : "unknown",
    });
    throw new PaymentError("Payment service unreachable", "PAYMENT_UNAVAILABLE");
  }
}

export interface RemotePaymentStatus {
  paymentRef: string;
  orderNumber?: string;
  amountCents?: number;
  currency?: string;
  status: string;
  createdAt?: string;
}

/** Look up a payment's status from the mock payment service. */
export async function getPaymentStatus(paymentRef: string): Promise<RemotePaymentStatus | null> {
  try {
    const res = await fetch(`${config.paymentServiceUrl}/payments/${encodeURIComponent(paymentRef)}`, {
      signal: AbortSignal.timeout(5000),
    });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`status ${res.status}`);
    return (await res.json()) as RemotePaymentStatus;
  } catch {
    return null;
  }
}
