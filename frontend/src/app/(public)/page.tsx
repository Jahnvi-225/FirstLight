import Link from "next/link";
import {
  Activity, ArrowRight, BarChart3, Crosshair, FileSearch, GitCommitHorizontal,
  HeartPulse, ListChecks, Radio, Search, ShieldCheck, Workflow,
} from "lucide-react";

const FEATURES = [
  { icon: BarChart3, title: "Metrics analysis", desc: "Error rates, latency percentiles, saturation signals — queried across your incident window." },
  { icon: FileSearch, title: "Log investigation", desc: "Structured log search across services, correlated with the metrics timeline." },
  { icon: HeartPulse, title: "Application health", desc: "Liveness, readiness, build identity and dependency checks for your services." },
  { icon: GitCommitHorizontal, title: "Deployment context", desc: "Recent commits and release activity around the incident window." },
  { icon: Crosshair, title: "Root-cause analysis", desc: "Deterministic hypothesis scoring names the most probable cause — no guessing." },
  { icon: ListChecks, title: "Actionable recommendations", desc: "Concrete next steps: what to check, what to reset, what to verify." },
];

const STEPS = [
  { n: "01", title: "Connect your project", desc: "Point FirstLight at your Prometheus, Loki, health endpoint and GitHub repo." },
  { n: "02", title: "Collect monitoring evidence", desc: "Metrics, logs, health checks and deployment context gathered automatically." },
  { n: "03", title: "Investigate incidents", desc: "Submit a plain-language description — the engine does the rest." },
  { n: "04", title: "Get RCA + recommendations", desc: "Probable root cause, confidence score, evidence timeline and next steps." },
];

export default function LandingPage() {
  return (
    <div className="bg-grid">
      {/* Hero */}
      <section className="max-w-6xl mx-auto px-6 pt-20 pb-16 text-center">
        <div className="inline-flex items-center gap-2 text-xs font-medium text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-full px-3 py-1 mb-6">
          <Radio className="w-3.5 h-3.5" /> AI-assisted incident investigation
        </div>
        <h1 className="text-4xl md:text-5xl font-extrabold tracking-tight accent-text leading-tight">
          Your AI-Powered DevOps<br />Investigation Partner
        </h1>
        <p className="mt-5 text-lg text-gray-400 max-w-2xl mx-auto">
          Connect your monitoring systems, investigate incidents, understand probable
          root causes, and get actionable recommendations — all from one platform.
        </p>
        <div className="mt-8 flex items-center justify-center gap-3">
          <Link href="/register"
            className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-white font-medium rounded-lg px-6 py-3 shadow-lg shadow-emerald-500/25 transition-all">
            Get Started <ArrowRight className="w-4 h-4" />
          </Link>
          <a href="#features"
            className="inline-flex items-center gap-2 border border-edge text-gray-300 hover:text-white hover:border-gray-500 rounded-lg px-6 py-3 transition-colors">
            Explore Features
          </a>
        </div>

        {/* Dashboard preview */}
        <div className="mt-14 rounded-2xl border border-edge bg-panel backdrop-blur overflow-hidden shadow-2xl shadow-black/40 text-left">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-edge bg-gray-800/40">
            <span className="w-3 h-3 rounded-full bg-red-500/70" />
            <span className="w-3 h-3 rounded-full bg-amber-400/70" />
            <span className="w-3 h-3 rounded-full bg-emerald-400/70" />
            <span className="ml-3 text-xs text-gray-500 font-mono">app.firstlight.dev/dashboard</span>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 p-4">
            {[
              { label: "Integrations", value: "4/4", tone: "text-emerald-400" },
              { label: "Open incidents", value: "2", tone: "text-amber-400" },
              { label: "Investigations", value: "18", tone: "text-cyan-300" },
              { label: "Avg confidence", value: "87%", tone: "text-emerald-400" },
            ].map((s) => (
              <div key={s.label} className="rounded-lg border border-edge bg-gray-800/60 p-3">
                <p className="text-[11px] text-gray-500">{s.label}</p>
                <p className={`text-xl font-bold ${s.tone}`}>{s.value}</p>
              </div>
            ))}
          </div>
          <div className="px-4 pb-4 space-y-2">
            <div className="h-2 rounded bg-gradient-to-r from-emerald-500/60 to-cyan-500/60 w-3/4" />
            <div className="h-2 rounded bg-gray-800 w-1/2" />
            <div className="h-2 rounded bg-gray-800 w-2/3" />
          </div>
        </div>
      </section>

      {/* Problem / Solution */}
      <section className="border-y border-edge">
        <div className="max-w-6xl mx-auto px-6 py-16 grid md:grid-cols-2 gap-10">
          <div>
            <h2 className="text-2xl font-bold accent-text">The problem</h2>
            <p className="mt-3 text-gray-400 leading-relaxed">
              When an incident hits, engineers bounce between Prometheus dashboards,
              Loki log queries, health endpoints and GitHub commits — manually
              correlating timestamps and guessing which signal matters.
            </p>
          </div>
          <div>
            <h2 className="text-2xl font-bold accent-text">The solution</h2>
            <p className="mt-3 text-gray-400 leading-relaxed">
              FirstLight collects the evidence for you — metrics, logs, health and
              deployment context — then correlates it into a timeline, scores
              hypotheses deterministically, and hands you a probable root cause
              with recommendations.
            </p>
          </div>
        </div>
      </section>

      {/* How it works */}
      <section className="max-w-6xl mx-auto px-6 py-16">
        <h2 className="text-2xl font-bold accent-text text-center">How it works</h2>
        <div className="mt-10 grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {STEPS.map((s) => (
            <div key={s.n} className="rounded-xl border border-edge bg-panel p-5">
              <span className="text-xs font-mono text-emerald-400">{s.n}</span>
              <h3 className="mt-2 font-semibold text-gray-100">{s.title}</h3>
              <p className="mt-1.5 text-sm text-gray-400 leading-relaxed">{s.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Features */}
      <section id="features" className="border-y border-edge">
        <div className="max-w-6xl mx-auto px-6 py-16">
          <h2 className="text-2xl font-bold accent-text text-center">Core capabilities</h2>
          <p className="mt-2 text-center text-sm text-gray-500">
            Investigation and recommendations — read-only integrations, no automated remediation.
          </p>
          <div className="mt-10 grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {FEATURES.map((f) => (
              <div key={f.title} className="rounded-xl border border-edge bg-panel p-5 flex gap-4">
                <div className="w-9 h-9 rounded-lg bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center shrink-0">
                  <f.icon className="w-4 h-4 text-emerald-300" />
                </div>
                <div>
                  <h3 className="font-semibold text-sm text-gray-100">{f.title}</h3>
                  <p className="mt-1 text-xs text-gray-400 leading-relaxed">{f.desc}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Final CTA */}
      <section className="max-w-6xl mx-auto px-6 py-20 text-center">
        <ShieldCheck className="w-10 h-10 text-emerald-400 mx-auto mb-4" />
        <h2 className="text-3xl font-bold accent-text">Start investigating in minutes</h2>
        <p className="mt-3 text-gray-400 max-w-xl mx-auto">
          Connect a project, submit an incident description, and get an evidence-backed
          root-cause report.
        </p>
        <Link href="/register"
          className="mt-7 inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-white font-medium rounded-lg px-6 py-3 shadow-lg shadow-emerald-500/25 transition-all">
          Get Started <ArrowRight className="w-4 h-4" />
        </Link>
      </section>
    </div>
  );
}
