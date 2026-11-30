// Runs before every test file: adds matchers like expect(el).toBeInTheDocument().
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => cleanup());
