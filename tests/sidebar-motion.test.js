import test from "node:test";
import assert from "node:assert/strict";
import { sidebarSpringFrames } from "../src/useSidebarHighlight.js";

test("sidebar highlight stretches while moving in either direction and settles at the next row", () => {
  const upper = { x: 2, y: 30, width: 220, height: 42 };
  const lower = { x: 2, y: 115, width: 220, height: 42 };
  const down = sidebarSpringFrames(upper, lower);
  const up = sidebarSpringFrames(lower, upper);
  assert.match(down[0].transform, /30px,0\) scale\(1,1\)/);
  assert.match(down[1].transform, /scale\(0\.976,1\.\d+\)/);
  assert.match(down[2].transform, /120px/);
  assert.match(up[2].transform, /25px/);
  assert.match(down.at(-1).transform, /115px,0\) scale\(1,1\)/);
  assert.match(up.at(-1).transform, /30px,0\) scale\(1,1\)/);
});
