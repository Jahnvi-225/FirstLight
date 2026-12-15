import { Router } from "express";
import {
  createProductSchema,
  updateProductSchema,
  updateInventorySchema,
  listProductsQuerySchema,
} from "./validation";
import { createProduct, listProducts, getProduct, updateProduct, updateInventory } from "./service";
import { requireAuth } from "../../middleware/auth";
import { optionalAuth } from "../../middleware/auth";

export const productsRouter = Router();

productsRouter.get("/", optionalAuth, async (req, res, next) => {
  try {
    const query = listProductsQuerySchema.parse(req.query);
    const result = await listProducts(query);
    res.json({ data: result });
  } catch (e) {
    next(e);
  }
});

productsRouter.get("/:id", optionalAuth, async (req, res, next) => {
  try {
    const product = await getProduct(req.params.id);
    res.json({ data: product });
  } catch (e) {
    next(e);
  }
});

productsRouter.post("/", requireAuth, async (req, res, next) => {
  try {
    const input = createProductSchema.parse(req.body);
    const product = await createProduct(input);
    res.status(201).json({ data: product });
  } catch (e) {
    next(e);
  }
});

productsRouter.patch("/:id", requireAuth, async (req, res, next) => {
  try {
    const input = updateProductSchema.parse(req.body);
    const product = await updateProduct(req.params.id, input);
    res.json({ data: product });
  } catch (e) {
    next(e);
  }
});

productsRouter.patch("/:id/inventory", requireAuth, async (req, res, next) => {
  try {
    const input = updateInventorySchema.parse(req.body);
    const inventory = await updateInventory(req.params.id, input);
    res.json({ data: inventory });
  } catch (e) {
    next(e);
  }
});
