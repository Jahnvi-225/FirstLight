import { prisma } from "../../database/instrumented";
import { HttpError } from "../../middleware/errorHandler";
import { chargePayment, getPaymentStatus, PaymentError } from "../../services/payment.service";
import { logger } from "../../utils/logger";

function generatePaymentRef(): string {
  return `SP-PAY-${Date.now().toString(36).toUpperCase()}-${Math.random().toString(36).slice(2, 6).toUpperCase()}`;
}

/** Standalone (non-order) payment: charge via mock service and record locally. */
export async function createPayment(input: {
  userId: string;
  amountCents: number;
  currency: string;
  description?: string;
  orderId?: string;
  cardToken?: string;
}) {
  if (input.orderId) {
    const order = await prisma.order.findUnique({ where: { id: input.orderId } });
    if (!order) throw new HttpError(404, "Order not found");
  }

  const reference = generatePaymentRef();

  try {
    const remote = await chargePayment({
      orderNumber: reference,
      amountCents: input.amountCents,
      currency: input.currency,
      cardToken: input.cardToken,
    });
    return prisma.payment.create({
      data: {
        paymentRef: remote.paymentRef,
        orderId: input.orderId ?? null,
        userId: input.userId,
        amountCents: input.amountCents,
        currency: input.currency,
        description: input.description,
        status: "CAPTURED",
      },
    });
  } catch (err) {
    const reason = err instanceof PaymentError ? err.message : "Payment failed";
    const payment = await prisma.payment.create({
      data: {
        paymentRef: reference,
        orderId: input.orderId ?? null,
        userId: input.userId,
        amountCents: input.amountCents,
        currency: input.currency,
        description: input.description,
        status: "FAILED",
        failureReason: reason,
      },
    });
    logger.warn("standalone payment failed", { paymentId: payment.id, reason });
    throw new HttpError(402, `Payment failed: ${reason}`, { paymentId: payment.id });
  }
}

export async function getPayment(id: string, requesterId: string, requesterRole: string) {
  const payment = await prisma.payment.findUnique({ where: { id } });
  if (!payment) throw new HttpError(404, "Payment not found");
  if (requesterRole !== "admin" && payment.userId !== requesterId) {
    throw new HttpError(403, "Not authorized to view this payment");
  }
  const remote = await getPaymentStatus(payment.paymentRef);
  return { ...payment, providerStatus: remote?.status ?? null };
}

export async function listPayments(query: { page: number; pageSize: number; status?: string; userId?: string }) {
  const where = {
    ...(query.status ? { status: query.status } : {}),
    ...(query.userId ? { userId: query.userId } : {}),
  };
  const [total, payments] = await Promise.all([
    prisma.payment.count({ where }),
    prisma.payment.findMany({
      where,
      orderBy: { createdAt: "desc" },
      skip: (query.page - 1) * query.pageSize,
      take: query.pageSize,
    }),
  ]);
  return {
    data: payments,
    pagination: { page: query.page, pageSize: query.pageSize, total, totalPages: Math.ceil(total / query.pageSize) },
  };
}
