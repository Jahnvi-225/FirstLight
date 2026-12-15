import { Router } from "express";
import { createPaymentSchema, listPaymentsQuerySchema } from "./validation";
import { createPayment, getPayment, listPayments } from "./service";
import { requireAuth, optionalAuth } from "../../middleware/auth";

export const paymentsRouter = Router();

paymentsRouter.post("/", requireAuth, async (req, res, next) => {
  try {
    const input = createPaymentSchema.parse(req.body);
    const payment = await createPayment({ ...input, userId: req.user!.id });
    res.status(201).json({ data: payment });
  } catch (e) {
    next(e);
  }
});

paymentsRouter.get("/", optionalAuth, async (req, res, next) => {
  try {
    const query = listPaymentsQuerySchema.parse(req.query);
    const scoped = req.user?.role === "admin" ? query : { ...query, userId: req.user?.id };
    const result = await listPayments(scoped);
    res.json({ data: result });
  } catch (e) {
    next(e);
  }
});

paymentsRouter.get("/:id", requireAuth, async (req, res, next) => {
  try {
    const payment = await getPayment(req.params.id, req.user!.id, req.user!.role);
    res.json({ data: payment });
  } catch (e) {
    next(e);
  }
});
