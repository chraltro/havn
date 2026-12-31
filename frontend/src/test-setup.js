import "@testing-library/jest-dom";
import { configure } from "@testing-library/react";

// How long a test waits for something to appear. The library's own second is too short for a busy machine,
// and a test that passes never waits longer than it has to. The limit for a whole test is in vite.config.js.
configure({ asyncUtilTimeout: 10_000 });
