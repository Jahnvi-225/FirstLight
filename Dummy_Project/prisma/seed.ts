import { PrismaClient } from "@prisma/client";
import { hashPassword } from "../src/utils/auth";

const prisma = new PrismaClient();

const PRODUCTS = [
  { sku: "WID-001", name: "Wireless Mouse", description: "Ergonomic 2.4GHz wireless mouse", priceCents: 2499, category: "electronics", quantity: 120 },
  { sku: "KB-002", name: "Mechanical Keyboard", description: "TKL mechanical keyboard, hot-swappable", priceCents: 8999, category: "electronics", quantity: 45 },
  { sku: "MON-003", name: "27\" 4K Monitor", description: "IPS 4K monitor with USB-C", priceCents: 32999, category: "electronics", quantity: 18 },
  { sku: "MUG-010", name: "Ceramic Coffee Mug", description: "12oz stoneware mug", priceCents: 1299, category: "home", quantity: 200 },
  { sku: "LMP-011", name: "Desk Lamp", description: "LED desk lamp with touch dimmer", priceCents: 4599, category: "home", quantity: 60 },
  { sku: "TSH-020", name: "Logo T-Shirt", description: "Cotton crew-neck tee", priceCents: 1999, category: "apparel", quantity: 300 },
  { sku: "HDP-021", name: "Canvas Hoodie", description: "Heavyweight fleece hoodie", priceCents: 5499, category: "apparel", quantity: 80 },
  { sku: "SOX-022", name: "Merino Socks (3-pack)", description: "Breathable merino wool socks", priceCents: 2499, category: "apparel", quantity: 150 },
  { sku: "NTP-030", name: "Dot-Grid Notebook", description: "A5 dotted journal, 192 pages", priceCents: 899, category: "stationery", quantity: 400 },
  { sku: "PEN-031", name: "Fountain Pen", description: "Medium nib, brass body", priceCents: 3499, category: "stationery", quantity: 55 },
];

async function main() {
  console.log("Seeding ShopPulse demo data...");

  const admin = await prisma.user.upsert({
    where: { email: "admin@shoppulse.demo" },
    update: {},
    create: {
      email: "admin@shoppulse.demo",
      name: "Demo Admin",
      role: "admin",
      passwordHash: hashPassword("admin-password"),
    },
  });

  const customer = await prisma.user.upsert({
    where: { email: "customer@shoppulse.demo" },
    update: {},
    create: {
      email: "customer@shoppulse.demo",
      name: "Demo Customer",
      role: "customer",
      passwordHash: hashPassword("customer-password"),
    },
  });
  void customer;

  for (const p of PRODUCTS) {
    await prisma.product.upsert({
      where: { sku: p.sku },
      update: {},
      create: {
        sku: p.sku,
        name: p.name,
        description: p.description,
        priceCents: p.priceCents,
        category: p.category,
        inventory: { create: { quantity: p.quantity } },
      },
    });
  }

  console.log(`Seeded admin (${admin.email}), customer, and ${PRODUCTS.length} products.`);
  console.log("Demo credentials -> admin@shoppulse.demo / admin-password ; customer@shoppulse.demo / customer-password");
}

main()
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .finally(() => prisma.$disconnect());
