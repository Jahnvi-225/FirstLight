import { z } from "zod";

export const createOrderSchema = z.object({
  items: z
    .array(
      z.object({
        productId: z.string().min(1),
        quantity: z.number().int().min(1).max(1000),
      })
    )
    .min(1)
    .max(50),
  cardToken: z.string().max(100).optional(),
});

export const updateOrderStatusSchema = z.object({
  status: z.enum(["PAID", "FULFILLING", "SHIPPED", "DELIVERED", "CANCELLED", "FAILED"]),
  note: z.string().max(500).optional(),
});

export const listOrdersQuerySchema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
  status: z.string().max(30).optional(),
  userId: z.string().optional(),
});
