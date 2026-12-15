import { Prisma } from "@prisma/client";
import { prisma } from "../../database/instrumented";
import { HttpError } from "../../middleware/errorHandler";
import { chargePayment, PaymentError } from "../../services/payment.service";
import { logger } from "../../utils/logger";
import { isDeploymentRegressionActive } from "../../fault-simulation/scenarios";

const ORDER_STATUSES = ["PENDING", "PAID", "FULFILLING", "SHIPPED", "DELIVERED", "CANCELLED", "FAILED"] as const;
type OrderStatus = (typeof ORDER_STATUSES)[number];

// Legal forward transitions. CANCELLED/FAILED are terminal.
const TRANSITIONS: Record<OrderStatus, OrderStatus[]> = {
  PENDING: ["PAID", "CANCELLED", "FAILED"],
  PAID: ["FULFILLING", "CANCELLED"],
  FULFILLING: ["SHIPPED", "FAILED"],
  SHIPPED: ["DELIVERED"],
  DELIVERED: [],
  CANCELLED: [],
  FAILED: [],
};

async function recordEvent(tx: Prisma.TransactionClient | typeof prisma, orderId: string, toStatus: string, actor: string, note?: string, fromStatus?: string) {
  await tx.orderEvent.create({
    data: { orderId, fromStatus: fromStatus ?? null, toStatus, actor, note },
  });
}

function generateOrderNumber(): string {
  const ts = Date.now().toString(36).toUpperCase();
  const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
  return `SP-${ts}-${rand}`;
}

export async function createOrder(input: { userId: string; items: { productId: string; quantity: number }[]; cardToken?: string }) {
  // Load products + inventory
  const productIds = input.items.map((i) => i.productId);
  const products = await prisma.product.findMany({
    where: { id: { in: productIds } },
    include: { inventory: true },
  });
  const byId = new Map(products.map((p) => [p.id, p]));

  for (const item of input.items) {
    const p = byId.get(item.productId);
    if (!p || !p.active) throw new HttpError(400, `Product ${item.productId} not available`);
    const available = (p.inventory?.quantity ?? 0) - (p.inventory?.reserved ?? 0);
    if (available < item.quantity) {
      throw new HttpError(409, `Insufficient stock for ${p.sku}: ${available} available`);
    }
  }

  const totalCents = input.items.reduce((sum, item) => {
    const p = byId.get(item.productId)!;
    return sum + p.priceCents * item.quantity;
  }, 0);

  const orderNumber = generateOrderNumber();

  // Create order + reserve inventory in a transaction
  const order = await prisma.$transaction(async (tx) => {
    const created = await tx.order.create({
      data: {
        orderNumber,
        userId: input.userId,
        status: "PENDING",
        totalCents,
        items: {
          create: input.items.map((item) => ({
            productId: item.productId,
            quantity: item.quantity,
            unitPriceCents: byId.get(item.productId)!.priceCents,
          })),
        },
      },
      include: { items: true },
    });
    for (const item of input.items) {
      await tx.inventory.update({
        where: { productId: item.productId },
        data: { reserved: { increment: item.quantity } },
      });
    }
    await recordEvent(tx, created.id, "PENDING", "user", "Order created");
    return created;
  });

  // Charge payment via mock payment service (Scenario 6 can fail here)
  try {
    const payment = await chargePayment({
      orderNumber,
      amountCents: totalCents,
      cardToken: input.cardToken,
    });
    const paid = await prisma.$transaction(async (tx) => {
      const updated = await tx.order.update({
        where: { id: order.id },
        data: { status: "PAID", paymentRef: payment.paymentRef },
        include: { items: { include: { product: true } } },
      });
      // convert reservations to real stock deductions
      for (const item of input.items) {
        await tx.inventory.update({
          where: { productId: item.productId },
          data: { quantity: { decrement: item.quantity }, reserved: { decrement: item.quantity } },
        });
      }
      await recordEvent(tx, order.id, "PAID", "payment-service", `Payment ref ${payment.paymentRef}`, "PENDING");
      await tx.payment.create({
        data: {
          paymentRef: payment.paymentRef,
          orderId: order.id,
          userId: input.userId,
          amountCents: totalCents,
          currency: "USD",
          description: `Order ${orderNumber}`,
          status: "CAPTURED",
        },
      });
      // enqueue fulfillment job
      await tx.backgroundJob.create({
        data: { type: "order_fulfillment", payload: { orderId: order.id } },
      });
      return updated;
    });
    return paid;
  } catch (err) {
    const reason = err instanceof PaymentError ? err.message : "Payment failed";
    await prisma.$transaction(async (tx) => {
      await tx.order.update({
        where: { id: order.id },
        data: { status: "FAILED", failureReason: reason },
      });
      // release reservations
      for (const item of input.items) {
        await tx.inventory.update({
          where: { productId: item.productId },
          data: { reserved: { decrement: item.quantity } },
        });
      }
      await recordEvent(tx, order.id, "FAILED", "payment-service", reason, "PENDING");
    });
    logger.warn("order payment failed", { orderId: order.id, orderNumber, reason });
    throw new HttpError(402, `Order ${orderNumber} payment failed: ${reason}`, { orderId: order.id, orderNumber });
  }
}

export async function getOrder(id: string, requesterId?: string, requesterRole?: string) {
  const order = await prisma.order.findUnique({
    where: { id },
    include: { items: { include: { product: { select: { id: true, sku: true, name: true } } } }, events: { orderBy: { createdAt: "asc" } } },
  });
  if (!order) throw new HttpError(404, "Order not found");
  if (requesterRole !== "admin" && requesterId && order.userId !== requesterId) {
    throw new HttpError(403, "Not authorized to view this order");
  }
  return order;
}

export async function listOrders(query: { page: number; pageSize: number; status?: string; userId?: string }) {
  const where = {
    ...(query.status ? { status: query.status } : {}),
    ...(query.userId ? { userId: query.userId } : {}),
  };
  const [total, orders] = await Promise.all([
    prisma.order.count({ where }),
    prisma.order.findMany({
      where,
      include: { items: true, user: { select: { id: true, email: true, name: true } } },
      orderBy: { createdAt: "desc" },
      skip: (query.page - 1) * query.pageSize,
      take: query.pageSize,
    }),
  ]);
  return {
    data: orders,
    pagination: { page: query.page, pageSize: query.pageSize, total, totalPages: Math.ceil(total / query.pageSize) },
  };
}

export async function updateOrderStatus(id: string, toStatus: string, actor: string, note?: string) {
  const order = await prisma.order.findUnique({ where: { id } });
  if (!order) throw new HttpError(404, "Order not found");
  if (!(ORDER_STATUSES as readonly string[]).includes(toStatus)) {
    throw new HttpError(400, `Invalid status ${toStatus}`);
  }

  // Scenario 9: deployment regression - buggy release allows skipping fulfillment
  // (PENDING -> SHIPPED directly) which should be impossible.
  const regression = isDeploymentRegressionActive();
  const allowed = TRANSITIONS[order.status as OrderStatus] ?? [];
  const regressionAllows = regression && order.status === "PENDING" && toStatus === "SHIPPED";
  if (!allowed.includes(toStatus as OrderStatus) && !regressionAllows) {
    throw new HttpError(409, `Cannot transition order from ${order.status} to ${toStatus}`);
  }

  return prisma.$transaction(async (tx) => {
    const updated = await tx.order.update({ where: { id }, data: { status: toStatus } });
    await recordEvent(tx, id, toStatus, actor, note ?? (regressionAllows ? "(regression build) skipped fulfillment" : undefined), order.status);
    return updated;
  });
}

export async function cancelOrder(id: string, actor: string) {
  const order = await prisma.order.findUnique({ where: { id }, include: { items: true } });
  if (!order) throw new HttpError(404, "Order not found");
  if (order.status !== "PENDING" && order.status !== "PAID" && order.status !== "FULFILLING") {
    throw new HttpError(409, `Cannot cancel order in status ${order.status}`);
  }

  return prisma.$transaction(async (tx) => {
    const updated = await tx.order.update({ where: { id }, data: { status: "CANCELLED" } });
    // restock whatever was deducted (only if payment had succeeded -> status was PAID/FULFILLING)
    if (order.status !== "PENDING") {
      for (const item of order.items) {
        await tx.inventory.update({
          where: { productId: item.productId },
          data: { quantity: { increment: item.quantity } },
        });
      }
    } else {
      for (const item of order.items) {
        await tx.inventory.update({
          where: { productId: item.productId },
          data: { reserved: { decrement: item.quantity } },
        });
      }
    }
    await recordEvent(tx, id, "CANCELLED", actor, "Order cancelled", order.status);
    return updated;
  });
}
