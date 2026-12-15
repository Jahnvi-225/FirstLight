import { z } from "zod";

export const createProductSchema = z.object({
  sku: z.string().min(3).max(50),
  name: z.string().min(1).max(200),
  description: z.string().max(2000).optional(),
  priceCents: z.number().int().min(0).max(100_000_000),
  category: z.string().min(1).max(100),
  quantity: z.number().int().min(0).max(1_000_000).default(0),
});

export const updateInventorySchema = z.object({
  quantity: z.number().int().min(0).max(1_000_000).optional(),
  delta: z.number().int().min(-1_000_000).max(1_000_000).optional(),
}).refine((v) => v.quantity !== undefined || v.delta !== undefined, {
  message: "Provide either quantity or delta",
});

export const updateProductSchema = z.object({
  name: z.string().min(1).max(200).optional(),
  description: z.string().max(2000).optional(),
  priceCents: z.number().int().min(0).max(100_000_000).optional(),
  category: z.string().min(1).max(100).optional(),
  active: z.boolean().optional(),
});

export const listProductsQuerySchema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
  category: z.string().max(100).optional(),
  search: z.string().max(100).optional(),
  active: z
    .enum(["true", "false"])
    .optional()
    .transform((v) => (v === undefined ? undefined : v === "true")),
});
