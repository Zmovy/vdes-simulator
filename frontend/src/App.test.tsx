import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("Workbench smoke test", () => {
  it("renders platform header and ITU standard baselines", () => {
    render(<App />);
    expect(screen.getByText(/VDES & AIS Capacity Simulation Workbench/i)).toBeInTheDocument();
    expect(screen.getByText(/ITU-R M\.2092-2/i)).toBeInTheDocument();
    expect(screen.getByText(/ITU-R M\.1371-6/i)).toBeInTheDocument();
  });
});
