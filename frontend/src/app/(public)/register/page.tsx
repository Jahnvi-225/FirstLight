"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Activity, Loader2 } from "lucide-react";
import { api, ApiRequestError } from "@/lib/api";
import { setSession } from "@/lib/auth";

export default function RegisterPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password !== confirm) { setError("Passwords do not match"); return; }
    setBusy(true); setError(null);
    try {
      const res = await api.register({ email, password, confirm_password: confirm });
      setSession(res.access_token, res.user);
      router.push("/projects");
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Registration failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-[80vh] flex items-center justify-center px-6">
      <div className="w-full max-w-sm">
        <div className="flex items-center gap-3 mb-6 justify-center">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center">
            <Activity className="w-5 h-5 text-slate-950" strokeWidth={2.5} />
          </div>
          <div>
            <h1 className="text-xl font-bold accent-text">FirstLight</h1>
            <p className="text-xs text-gray-500">Create your account</p>
          </div>
        </div>
        <div className="rounded-2xl border border-edge bg-panel p-6">
          <form onSubmit={submit} className="space-y-4">
            <div>
              <label className="block text-xs text-gray-500 mb-1.5">Email</label>
              <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm focus:outline-none focus:border-emerald-500/60" />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1.5">Password <span className="text-gray-600">(min 8 chars)</span></label>
              <input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)}
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm focus:outline-none focus:border-emerald-500/60" />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1.5">Confirm password</label>
              <input type="password" required minLength={8} value={confirm} onChange={(e) => setConfirm(e.target.value)}
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm focus:outline-none focus:border-emerald-500/60" />
            </div>
            {error && <p className="text-sm text-red-400">{error}</p>}
            <button type="submit" disabled={busy}
              className="w-full inline-flex items-center justify-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 disabled:opacity-50 text-white text-sm font-medium rounded-lg px-4 py-2.5 transition-all">
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy ? "Creating account…" : "Create account"}
            </button>
          </form>
        </div>
        <p className="mt-4 text-center text-sm text-gray-500">
          Already have an account? <Link href="/login" className="text-emerald-400 hover:text-emerald-300">Log in</Link>
        </p>
      </div>
    </div>
  );
}
