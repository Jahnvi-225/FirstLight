import { describe, it, expect } from "vitest";
import { createHmac } from "crypto";
import { hashPassword, verifyPassword, issueToken, verifyToken } from "../src/utils/auth";

describe("password hashing", () => {
  it("hashes and verifies", () => {
    const hash = hashPassword("super-secret");
    expect(hash.startsWith("scrypt:")).toBe(true);
    expect(verifyPassword("super-secret", hash)).toBe(true);
    expect(verifyPassword("wrong", hash)).toBe(false);
  });
});

describe("tokens", () => {
  it("issues and verifies a token", () => {
    const token = issueToken({ id: "u1", role: "customer" });
    const payload = verifyToken(token);
    expect(payload?.sub).toBe("u1");
    expect(payload?.role).toBe("customer");
  });

  it("rejects tampered tokens", () => {
    const token = issueToken({ id: "u1", role: "admin" });
    const [body] = token.split(".");
    const forged = Buffer.from(JSON.stringify({ sub: "u2", role: "admin", exp: Math.floor(Date.now() / 1000) + 100 })).toString("base64url");
    expect(verifyToken(`${forged}.${"a".repeat(43)}`)).toBeNull();
    void body;
    void createHmac;
  });
});
