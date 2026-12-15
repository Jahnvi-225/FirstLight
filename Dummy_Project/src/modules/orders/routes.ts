import { Router } from "express";
import { createOrderSchema, updateOrderStatusSchema, listOrdersQuerySchema } from "./validation";
import { createOrder, getOrder, listOrders, updateOrderStatus, cancelOrder } from "./service";
import { requireAuth, optionalAuth } from "../../middleware/auth";
import { HttpError } from "../../middleware/errorHandler";

export const ordersRouter = Router();

ordersRouter.post("/", requireAuth, async (req, res, next) => {
  try {
    const input = createOrderSchema.parse(req.body);
    const order = await createOrder({ ...input, userId: req.user!.id });
    res.status(201).json({ data: order });
  } catch (e) {
    next(e);
  }
});

ordersRouter.get("/", optionalAuth, async (req, res, next) => {
  try {
    const query = listOrdersQuerySchema.parse(req.query);
    // non-admins only see their own orders
    const scoped = req.user?.role === "admin" ? query : { ...query, userId: req.user?.id };
    const result = await listOrders(scoped);
    res.json({ data: result });
  } catch (e) {
    next(e);
  }
});

ordersRouter.get("/:id", requireAuth, async (req, res, next) => {
  try {
    const order = await getOrder(req.params.id, req.user!.id, req.user!.role);
    res.json({ data: order });
  } catch (e) {
    next(e);
  }
});

ordersRouter.patch("/:id/status", requireAuth, async (req, res, next) => {
  try {
    if (req.user!.role !== "admin") throw new HttpError(403, "Admin role required");
    const input = updateOrderStatusSchema.parse(req.body);
    const order = await updateOrderStatus(req.params.id, input.status, req.user!.id, input.note);
    res.json({ data: order });
  } catch (e) {
    next(e);
  }
});

ordersRouter.post("/:id/cancel", requireAuth, async (req, res, next) => {
  try {
    const order = await cancelOrder(req.params.id, req.user!.id);
    res.json({ data: order });
  } catch (e) {
    next(e);
  }
});
