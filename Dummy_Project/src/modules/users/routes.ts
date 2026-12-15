import { Router } from "express";
import { registerSchema, loginSchema, listUsersQuerySchema } from "./validation";
import { registerUser, loginUser, getUser, listUsers } from "./service";
import { requireAuth } from "../../middleware/auth";

export const usersRouter = Router();

usersRouter.post("/register", async (req, res, next) => {
  try {
    const input = registerSchema.parse(req.body);
    const result = await registerUser(input);
    res.status(201).json({ data: result });
  } catch (e) {
    next(e);
  }
});

usersRouter.post("/login", async (req, res, next) => {
  try {
    const input = loginSchema.parse(req.body);
    const result = await loginUser(input);
    res.json({ data: result });
  } catch (e) {
    next(e);
  }
});

usersRouter.get("/", requireAuth, async (req, res, next) => {
  try {
    const query = listUsersQuerySchema.parse(req.query);
    const result = await listUsers(query);
    res.json({ data: result });
  } catch (e) {
    next(e);
  }
});

usersRouter.get("/:id", requireAuth, async (req, res, next) => {
  try {
    const user = await getUser(req.params.id);
    res.json({ data: user });
  } catch (e) {
    next(e);
  }
});
