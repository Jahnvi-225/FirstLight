import { Router } from "express";
import { z } from "zod";
import { prisma } from "../../database/instrumented";
import { requireAuth } from "../../middleware/auth";
import { HttpError } from "../../middleware/errorHandler";

export const jobsRouter = Router();

const listJobsQuery = z.object({
  status: z.enum(["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "DELAYED"]).optional(),
  type: z.string().max(50).optional(),
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
});

// GET /api/jobs - background job queue status (admin only)
jobsRouter.get("/", requireAuth, async (req, res, next) => {
  try {
    if (req.user!.role !== "admin") throw new HttpError(403, "Admin role required");
    const query = listJobsQuery.parse(req.query);
    const where = {
      ...(query.status ? { status: query.status } : {}),
      ...(query.type ? { type: query.type } : {}),
    };
    const [total, jobs, byStatus] = await Promise.all([
      prisma.backgroundJob.count({ where }),
      prisma.backgroundJob.findMany({
        where,
        orderBy: { createdAt: "desc" },
        skip: (query.page - 1) * query.pageSize,
        take: query.pageSize,
      }),
      prisma.backgroundJob.groupBy({ by: ["status"], _count: true }),
    ]);
    res.json({
      data: {
        jobs,
        summary: Object.fromEntries(byStatus.map((s) => [s.status, s._count])),
        pagination: { page: query.page, pageSize: query.pageSize, total },
      },
    });
  } catch (e) {
    next(e);
  }
});
