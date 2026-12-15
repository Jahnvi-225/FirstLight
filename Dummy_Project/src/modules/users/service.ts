import { prisma } from "../../database/instrumented";
import { hashPassword, verifyPassword, issueToken } from "../../utils/auth";
import { HttpError } from "../../middleware/errorHandler";

function toPublicUser(u: {
  id: string;
  email: string;
  name: string;
  role: string;
  createdAt: Date;
}) {
  return { id: u.id, email: u.email, name: u.name, role: u.role, createdAt: u.createdAt };
}

export async function registerUser(input: { email: string; name: string; password: string }) {
  const existing = await prisma.user.findUnique({ where: { email: input.email } });
  if (existing) throw new HttpError(409, "Email already registered");
  const user = await prisma.user.create({
    data: { email: input.email, name: input.name, passwordHash: hashPassword(input.password) },
  });
  const token = issueToken(user);
  return { user: toPublicUser(user), token };
}

export async function loginUser(input: { email: string; password: string }) {
  const user = await prisma.user.findUnique({ where: { email: input.email } });
  if (!user || !verifyPassword(input.password, user.passwordHash)) {
    throw new HttpError(401, "Invalid credentials");
  }
  return { user: toPublicUser(user), token: issueToken(user) };
}

export async function getUser(id: string) {
  const user = await prisma.user.findUnique({ where: { id } });
  if (!user) throw new HttpError(404, "User not found");
  return toPublicUser(user);
}

export async function listUsers(query: { page: number; pageSize: number; search?: string }) {
  const where = query.search
    ? { OR: [{ email: { contains: query.search, mode: "insensitive" as const } }, { name: { contains: query.search, mode: "insensitive" as const } }] }
    : {};
  const [total, users] = await Promise.all([
    prisma.user.count({ where }),
    prisma.user.findMany({
      where,
      orderBy: { createdAt: "desc" },
      skip: (query.page - 1) * query.pageSize,
      take: query.pageSize,
    }),
  ]);
  return {
    data: users.map(toPublicUser),
    pagination: { page: query.page, pageSize: query.pageSize, total, totalPages: Math.ceil(total / query.pageSize) },
  };
}
