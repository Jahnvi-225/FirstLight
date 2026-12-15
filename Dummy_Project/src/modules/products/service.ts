import { prisma } from "../../database/instrumented";
import { HttpError } from "../../middleware/errorHandler";

export async function createProduct(input: {
  sku: string;
  name: string;
  description?: string;
  priceCents: number;
  category: string;
  quantity: number;
}) {
  const existing = await prisma.product.findUnique({ where: { sku: input.sku } });
  if (existing) throw new HttpError(409, "SKU already exists");
  return prisma.product.create({
    data: {
      sku: input.sku,
      name: input.name,
      description: input.description,
      priceCents: input.priceCents,
      category: input.category,
      inventory: { create: { quantity: input.quantity } },
    },
    include: { inventory: true },
  });
}

export async function listProducts(query: {
  page: number;
  pageSize: number;
  category?: string;
  search?: string;
  active?: boolean;
}) {
  const where = {
    ...(query.category ? { category: query.category } : {}),
    ...(query.active !== undefined ? { active: query.active } : {}),
    ...(query.search
      ? {
          OR: [
            { name: { contains: query.search, mode: "insensitive" as const } },
            { sku: { contains: query.search, mode: "insensitive" as const } },
          ],
        }
      : {}),
  };
  const [total, products] = await Promise.all([
    prisma.product.count({ where }),
    prisma.product.findMany({
      where,
      include: { inventory: true },
      orderBy: { createdAt: "desc" },
      skip: (query.page - 1) * query.pageSize,
      take: query.pageSize,
    }),
  ]);
  return {
    data: products,
    pagination: { page: query.page, pageSize: query.pageSize, total, totalPages: Math.ceil(total / query.pageSize) },
  };
}

export async function getProduct(id: string) {
  const product = await prisma.product.findUnique({ where: { id }, include: { inventory: true } });
  if (!product) throw new HttpError(404, "Product not found");
  return product;
}

export async function updateProduct(id: string, input: {
  name?: string;
  description?: string;
  priceCents?: number;
  category?: string;
  active?: boolean;
}) {
  const product = await prisma.product.findUnique({ where: { id } });
  if (!product) throw new HttpError(404, "Product not found");
  return prisma.product.update({ where: { id }, data: input, include: { inventory: true } });
}

export async function updateInventory(productId: string, input: { quantity?: number; delta?: number }) {
  const product = await prisma.product.findUnique({ where: { id: productId }, include: { inventory: true } });
  if (!product) throw new HttpError(404, "Product not found");

  const result = await prisma.$transaction(async (tx) => {
    const current = await tx.inventory.findUnique({ where: { productId } });
    const nextQty =
      input.quantity !== undefined
        ? input.quantity
        : (current?.quantity ?? 0) + (input.delta ?? 0);
    if (nextQty < 0) throw new HttpError(400, "Inventory cannot go below zero");
    return tx.inventory.upsert({
      where: { productId },
      create: { productId, quantity: nextQty },
      update: { quantity: nextQty },
    });
  });
  return result;
}
