"use client";

import { Suspense } from "react";
import InvestigationForm from "./InvestigationForm";

export default function NewInvestigationPage() {
  return (
    <div className="max-w-2xl">
      <header className="mb-5">
        <h1 className="text-2xl font-bold accent-text">New investigation</h1>
        <p className="text-sm text-gray-500">
          Submit an incident to the deterministic investigation engine. The backend
          collects real evidence via MCP and returns a structured root-cause report.
        </p>
      </header>
      <Suspense>
        <InvestigationForm />
      </Suspense>
    </div>
  );
}
