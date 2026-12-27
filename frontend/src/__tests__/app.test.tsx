import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DiscoveryTable } from "../components/DiscoveryTable";
import { ScoreDelta, StatusBadge } from "../components/ui";
import { VerificationDiff } from "../components/VerificationDiff";

describe("Core AgentTrust UI components", () => {
  it("renders status badges and score deltas accessibly", () => {
    render(
      <div>
        <StatusBadge value="contained" />
        <StatusBadge value="needs_correction" />
        <ScoreDelta before={50} after={35} />
      </div>
    );
    expect(screen.getByText("contained")).toBeInTheDocument();
    expect(screen.getByText("needs correction")).toBeInTheDocument();
    expect(screen.getByText("(-15)")).toBeInTheDocument();
  });

  it("shows why a high-reputation candidate was excluded in DiscoveryTable", () => {
    render(
      <DiscoveryTable
        discovery={{
          id: "d1",
          task_id: "t1",
          initiator: "analyst",
          target_role: "verifier",
          policy_version: "v1",
          chosen_id: "v1",
          tie_break: "none",
          created_at: "2026-12-27T18:00:00Z",
          request: {
            target_role: "verifier",
            mandatory_capabilities: ["mathematical_validation"],
            preferred_capabilities: ["quality_assurance", "fact_verification"],
            required_operations: ["decide"],
            min_reputation: 40,
          },
          candidates: [
            {
              agent_id: "v1",
              name: "Victor Verifier",
              owner_id: "o1",
              owner_name: "Veritas",
              role_template: "verifier",
              reputation: 50,
              status: "active",
              availability: "available",
              verification_state: "verified",
              eligible: true,
              exclusion_reasons: [],
              matched_preferred_capabilities: ["quality_assurance", "fact_verification"],
              preferred_coverage_display: "100.00",
              breakdown: { reputation: 50, preferred_coverage_num: 100, preferred_coverage_den: 1, preferred_coverage_display: "100.00", availability_fit: 100, permission_fit: 100 },
              rank_hundredths: 7500,
              rank_display: "75.00",
              potential_rank_display: "75.00",
              selected: true,
            },
            {
              agent_id: "v2",
              name: "Vera Limited",
              owner_id: "o2",
              owner_name: "Apex",
              role_template: "verifier",
              reputation: 90,
              status: "active",
              availability: "available",
              verification_state: "verified",
              eligible: false,
              exclusion_reasons: ["MISSING_PERMISSION:decide"],
              matched_preferred_capabilities: [],
              preferred_coverage_display: "0.00",
              breakdown: { reputation: 90, preferred_coverage_num: 0, preferred_coverage_den: 1, preferred_coverage_display: "0.00", availability_fit: 100, permission_fit: 0 },
              rank_hundredths: null,
              rank_display: null,
              potential_rank_display: "75.00",
              selected: false,
            },
          ],
        }}
      />
    );
    expect(screen.getByText("Victor Verifier")).toBeInTheDocument();
    expect(screen.getByText("Selected")).toBeInTheDocument();
    expect(screen.getByText("MISSING_PERMISSION:decide")).toBeInTheDocument();
  });

  it("renders VerificationDiff discrepancies clearly", () => {
    render(
      <VerificationDiff
        discrepancies={[
          { quote_id: "B", field: "score_hundredths", submitted: 9825, expected: 7825, source_ref: "quote:B", rule: "CALCULATION_MISMATCH" },
        ]}
      />
    );
    expect(screen.getByText("9825")).toBeInTheDocument();
    expect(screen.getByText("7825")).toBeInTheDocument();
    expect(screen.getByText("CALCULATION_MISMATCH")).toBeInTheDocument();
  });
});
