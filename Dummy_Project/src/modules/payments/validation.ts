import { z } from "zod";

export const createPaymentSchema = z.object({
  amountCents: z.number().int().min(1).max(100_000_000),
  currency: z.string().length(3).default("USD"),
  description: z.string().max(200).optional(),
  orderId: z.string().optional(),
  cardToken: z.string().max(100).optional(),
});

export const listPaymentsQuerySchema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
  status: z.enum(["PENDING", "CAPTURED", "FAILED"]).optional(),
});
