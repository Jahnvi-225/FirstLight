import { Router } from "express";
import swaggerUi from "swagger-ui-express";
import YAML from "yaml";
import fs from "fs";
import path from "path";

export const docsRouter = Router();

const specPath = path.join(__dirname, "openapi.yaml");
const spec = YAML.parse(fs.readFileSync(specPath, "utf8"));

docsRouter.get("/openapi.yaml", (_req, res) => {
  res.type("yaml").send(fs.readFileSync(specPath, "utf8"));
});

docsRouter.use(
  "/",
  swaggerUi.serve,
  swaggerUi.setup(spec, {
    customSiteTitle: "ShopPulse API Docs",
    swaggerOptions: { url: "/api/docs/openapi.yaml" },
  })
);
